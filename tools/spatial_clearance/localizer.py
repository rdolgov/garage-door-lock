"""Fit and replay a desktop-only, full-frame spatial obstruction head."""
import argparse
import copy
from collections import Counter
from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path
import random
import sys

import numpy as np
from PIL import Image, ImageDraw, __version__ as pillow_version
import torch
from torch import nn
from torch.nn import functional as F
from torchvision.models import MobileNet_V3_Small_Weights, mobilenet_v3_small

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT), str(ROOT / "capture_service")]
from tools.train_doorway_mask import prepared


class ObstructionMap(nn.Module):
    def __init__(self):
        super().__init__()
        network = mobilenet_v3_small(weights=MobileNet_V3_Small_Weights.IMAGENET1K_V1)
        self.stride8 = network.features[:4]
        self.stride16 = network.features[4:9]
        self.map = nn.Sequential(nn.Conv2d(24 + 48 + 2, 48, 3, padding=1), nn.ReLU(), nn.Conv2d(48, 1, 1))
        self.register_buffer("mean", torch.tensor([.485, .456, .406])[None, :, None, None])
        self.register_buffer("std", torch.tensor([.229, .224, .225])[None, :, None, None])

    def forward(self, rgb):
        lo = self.stride8((rgb - self.mean) / self.std)
        hi = F.interpolate(self.stride16(lo), size=lo.shape[-2:], mode="bilinear", align_corners=False)
        h, w = lo.shape[-2:]
        y, x = torch.meshgrid(torch.linspace(-1, 1, h, device=rgb.device),
                              torch.linspace(-1, 1, w, device=rgb.device), indexing="ij")
        xy = torch.stack((x, y))[None].expand(len(rgb), -1, -1, -1)
        return self.map(torch.cat((lo, hi, xy), dim=1))[:, 0]


def bag_logit(maps):
    return maps.flatten(1).topk(3, dim=1).values.mean(dim=1)


def photo(row):
    raw = Path(row["path"]).read_bytes()
    if sha256(raw).hexdigest() != row["sha256"]:
        raise ValueError(f"Photo checksum mismatch for {row['id']}")
    with Image.open(BytesIO(raw)) as im:
        if im.size != (720, 1280):
            return None
    return prepared(raw, None)


def tensor(images):
    return torch.from_numpy(np.stack(images)).permute(0, 3, 1, 2).to("cuda", dtype=torch.float32) / 255


def exposure(x):
    scale = torch.rand((len(x), 3, 1, 1), device=x.device)
    gain = .70 + .64 * scale[:, 0:1]
    gamma = .80 + .48 * scale[:, 1:2]
    ramp = torch.linspace(-1, 1, x.shape[-1], device=x.device)
    return (x.pow(gamma) * gain * (1 + (scale[:, 2:3] - .5) * .48 * ramp)).clamp(0, 1)


def add_shape(image, rng):
    """Training-only shapes and target masks on a known Clear fitting photo."""
    frame = Image.fromarray(image).copy()
    mask = Image.new("L", frame.size)
    center, bottom = rng.randint(66, 120), rng.randint(215, 305)
    color = tuple(rng.randint(38, 197) for _ in range(3))
    kind = rng.choice(("package", "upright", "diagonal"))
    if kind == "diagonal":
        y = rng.randint(148, 274)
        points = [(center-rng.randint(12, 40), y), (center+rng.randint(12, 48), y-rng.randint(2, 36))]
        width = rng.randint(2, 6)
        for target, fill in ((frame, color), (mask, 255)):
            ImageDraw.Draw(target).line(points, fill=fill, width=width)
    else:
        half = rng.randint(4, 17) if kind == "package" else rng.randint(2, 5)
        height = rng.randint(9, 40) if kind == "package" else rng.randint(24, 87)
        rise = rng.randint(1, 4)
        corners = [(center-half,bottom-height+rise),(center+half-2,bottom-height),
                   (center+half,bottom-rise),(center-half+1,bottom)]
        for target, fill in ((frame, color), (mask, 255)):
            ImageDraw.Draw(target).polygon(corners, fill=fill)
        ImageDraw.Draw(frame).line(corners[:3], fill=tuple(max(0,c-25) for c in color), width=1)
    return np.array(frame), np.array(mask) > 0


def event_weights(rows):
    counts = Counter((r["expected"], r["event"]) for r in rows)
    n_events = Counter(label for label, _ in counts)
    return torch.tensor([1 / (n_events[r["expected"]] * counts[r["expected"], r["event"]])
                         for r in rows], dtype=torch.float32, device="cuda")


@torch.inference_mode()
def evaluate(model, x):
    return torch.cat([bag_logit(model(b)) for b in x.split(24)])


def train(rows, arm, out):
    rng = random.Random(912)
    torch.manual_seed(912)
    model = ObstructionMap().cuda().eval()
    model.stride8.requires_grad_(False)
    model.stride16.requires_grad_(False)
    fit = [r for r in rows if r["split"] == "fit" and r["expected"] in ("open_clear", "open_blocked")]
    cal = [r for r in rows if r["split"] == "calibration" and r["expected"] in ("open_clear", "open_blocked")]
    images = [photo(r) for r in fit]
    x = tensor(images)
    y = torch.tensor([r["expected"] == "open_blocked" for r in fit], device="cuda").float()
    xc = tensor([photo(r) for r in cal])
    yc = torch.tensor([r["expected"] == "open_blocked" for r in cal], device="cuda").float()
    wc, weights = event_weights(cal), event_weights(fit)
    shapes, masks = [], []
    if arm == "bag_and_shapes":
        for arr, row in zip(images, fit):
            if row["expected"] == "open_clear":
                for _ in range(3):
                    rendered, m = add_shape(arr, rng)
                    shapes.append(rendered)
                    masks.append(m)
        xs = tensor(shapes)
        ms = torch.from_numpy(np.stack(masks)).float().cuda().unsqueeze(1)
    optimizer = torch.optim.AdamW(model.map.parameters(), lr=.001, weight_decay=.01)
    trace = []
    best = None
    for epoch in range(20):
        if epoch == 5:
            model.stride16[-2:].requires_grad_(True)
            optimizer = torch.optim.AdamW([{"params":model.map.parameters(),"lr":.00055},
                                           {"params":model.stride16[-2:].parameters(),"lr":.00008}])
        picks = torch.multinomial(weights, len(fit), replacement=True)
        for ids in picks.split(24):
            maps = model(exposure(x[ids]))
            loss = F.binary_cross_entropy_with_logits(bag_logit(maps), y[ids])
            if arm == "bag_and_shapes":
                idx = torch.randint(len(xs), (len(ids),), device="cuda")
                pred = model(exposure(xs[idx]))
                mask = F.adaptive_max_pool2d(ms[idx], pred.shape[-2:])[:, 0].bool()
                loss += .5 * (F.softplus(-pred[mask]).mean() + F.softplus(pred[~mask]).mean())
            optimizer.zero_grad(set_to_none=True)
            loss.backward()
            nn.utils.clip_grad_norm_(model.parameters(), 5)
            optimizer.step()
        logits = evaluate(model, xc)
        cost = float((F.binary_cross_entropy_with_logits(logits,yc,reduction="none") * wc).sum() / wc.sum())
        trace.append(cost)
        if best is None or cost < best[0]:
            best = (cost, epoch+1, copy.deepcopy(model.state_dict()))
    model.load_state_dict(best[2])
    cal_scores = evaluate(model, xc).sigmoid()
    threshold = min(.5, float(cal_scores[yc.bool()].min()))
    torch.save(model.state_dict(), out / "weights.pth")
    return dict(arm=arm, seed=912, epochs=20, best_epoch=best[1], validation_loss=best[0], history=trace,
                risk_threshold=threshold, fit=len(fit), fit_events=len({r["event"] for r in fit}),
                calibration=len(cal), synthetic_fitting_count=len(shapes), device=torch.cuda.get_device_name(),
                weight_sha256=sha256((out/"weights.pth").read_bytes()).hexdigest(),
                calibration_risk=[{"sha256":r["sha256"],"score":float(s)} for r,s in zip(cal,cal_scores)])


@torch.inference_mode()
def replay(rows, out):
    model = ObstructionMap().cuda().eval()
    receipt = json.loads((out/"fit.json").read_bytes())
    if sha256((out/"weights.pth").read_bytes()).hexdigest() != receipt["weight_sha256"]:
        raise ValueError("Weight checksum mismatch")
    model.load_state_dict(torch.load(out/"weights.pth",weights_only=True))
    scores = {}
    for start in range(0, len(rows), 24):
        batch = []
        ids = []
        for row in rows[start:start+24]:
            image = photo(row)
            if image is None:
                scores[row["sha256"]] = None
            else:
                batch.append(image)
                ids.append(row["sha256"])
        if batch:
            maps = model(tensor(batch))
            probs = bag_logit(maps).sigmoid().tolist()
            cells = maps.flatten(1).argmax(dim=1).tolist()
            for key, p, cell in zip(ids, probs, cells):
                y, x = divmod(cell, maps.shape[-1])
                scores[key] = dict(score=p, risk=p>=receipt["risk_threshold"], strongest_cell_xy=[x,y])
    return scores


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("fit","replay"))
    parser.add_argument("run", type=Path)
    parser.add_argument("arm", choices=("bag","bag_and_shapes"))
    args = parser.parse_args()
    if pillow_version != "10.2.0" or not torch.cuda.is_available():
        raise RuntimeError("Requires the project CUDA environment and Pi-compatible Pillow 10.2.0.")
    plan = json.loads((args.run/"experiment-plan.json").read_bytes())
    manifest = (args.run/"benchmark.json").read_bytes()
    if sha256(manifest).hexdigest() != plan["benchmark_sha256"]:
        raise ValueError("Benchmark checksum mismatch")
    rows = json.loads(manifest)["rows"]
    out = args.run/"localizers"/args.arm
    if args.action == "fit":
        out.mkdir(parents=True,exist_ok=False)
        result, name = train(rows,args.arm,out), "fit.json"
    else:
        result, name = replay(rows,out), "scores.json"
    with (out/name).open("x",encoding="utf-8") as file:
        json.dump(result,file,allow_nan=False)
    print(args.arm, args.action, name)


if __name__ == "__main__":
    main()
