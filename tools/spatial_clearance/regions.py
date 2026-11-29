"""Fit the exploratory obstruction map using visually located fitting hazards."""
import argparse
import copy
from hashlib import sha256
import json
from pathlib import Path
import random
import sys

import numpy as np
from PIL import __version__ as pillow_version
import torch
from torch.nn import functional as F

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from tools.spatial_clearance.localizer import (
    ObstructionMap, add_shape, bag_logit, evaluate, event_weights, exposure, photo, replay, tensor,
)


def region_cells(box, h, w):
    x0, y0, x1, y1 = box
    if not (0 <= x0 < x1 <= 720 and 0 <= y0 < y1 <= 1280):
        raise ValueError(f"Invalid source box {box}")
    # Full source is resized to 180 x 320 and centered on a 192 x 320 canvas.
    x = torch.arange(w, device="cuda") + .5
    y = torch.arange(h, device="cuda")[:, None] + .5
    cells = ((x >= (x0/4+6)*w/192) & (x <= (x1/4+6)*w/192) &
             (y >= y0*h/1280) & (y <= y1*h/1280))
    if not cells.any():
        raise ValueError(f"Annotated location smaller than the sampling grid: {box}")
    return cells


def fit(run, benchmark):
    seed = 1313
    torch.manual_seed(seed)
    rng = random.Random(seed)
    annotation_file = run / "region-fit.json"
    annotations = json.loads(annotation_file.read_bytes())["rows"]
    boxes = {row["sha256"]:row["box_xyxy"] for row in annotations}
    fit = [r for r in benchmark if r["split"] == "fit" and (r["sha256"] in boxes or r["expected"] == "open_clear")]
    positives = {r["sha256"] for r in fit if r["expected"] == "open_blocked"}
    if not boxes or positives != set(boxes) or len(boxes) != len(annotations):
        raise ValueError("Every region must be from one distinct fitting obstruction.")
    cal = [r for r in benchmark if r["split"] == "calibration" and r["expected"] in ("open_blocked", "open_clear")]
    images = [photo(r) for r in fit]
    x = tensor(images)
    y = torch.tensor([r["sha256"] in boxes for r in fit], device="cuda")
    xc = tensor([photo(r) for r in cal])
    yc = torch.tensor([r["expected"] == "open_blocked" for r in cal], device="cuda").float()
    weights, wc = event_weights(fit), event_weights(cal)
    model = ObstructionMap().cuda().eval()
    model.stride8.requires_grad_(False)
    model.stride16.requires_grad_(False)
    with torch.inference_mode():
        h, w = model(x[:1]).shape[-2:]
    regions = torch.stack([region_cells(boxes[r["sha256"]],h,w) if r["sha256"] in boxes else
                           torch.ones((h,w), dtype=torch.bool, device="cuda") for r in fit])
    renderings, masks, parents = [], [], []
    for i, (arr,row) in enumerate(zip(images,fit)):
        if row["expected"] == "open_clear":
            for _ in range(4):
                rendered, mask = add_shape(arr,rng)
                renderings.append(rendered)
                masks.append(mask)
                parents.append(i)
    xs = tensor(renderings)
    mask = torch.from_numpy(np.stack(masks)).float().cuda()[:,None]
    mask = F.adaptive_max_pool2d(mask,(h,w))[:,0].bool()
    origins = torch.tensor(parents,device="cuda")
    augmented_weight = weights[origins]
    optimizer = torch.optim.AdamW(model.map.parameters(), lr=.001)
    best = None
    history = []
    for epoch in range(24):
        if epoch == 5:
            model.stride16[-2:].requires_grad_(True)
            optimizer = torch.optim.AdamW([{"params":model.map.parameters(),"lr":.00055},
                                           {"params":model.stride16[-2:].parameters(),"lr":.00008}])
        for ids in torch.multinomial(weights, len(fit), replacement=True).split(24):
            scores = model(exposure(x[ids]))
            allowed = scores.masked_fill(~regions[ids], float("-inf"))
            # One localized peak suffices for a real positive inside its marked region.
            localized = allowed.flatten(1).max(dim=1).values
            real = torch.where(y[ids], localized, bag_logit(scores))
            loss = F.binary_cross_entropy_with_logits(real,y[ids].float())
            idx = torch.multinomial(augmented_weight,len(ids),replacement=True)
            # Apply identical lighting to a positive and its original negative.
            state = torch.cuda.get_rng_state()
            added = model(exposure(xs[idx]))
            torch.cuda.set_rng_state(state)
            before = model(exposure(x[origins[idx]]))
            area = mask[idx]
            loss += .45 * (F.softplus(-added[area]).mean() + F.softplus(added[~area]).mean())
            loss += .3 * F.softplus(2-(added[area]-before[area])).mean()
            optimizer.zero_grad(set_to_none=True)
            loss.backward()
            torch.nn.utils.clip_grad_norm_(model.parameters(),5)
            optimizer.step()
        scores = evaluate(model,xc)
        cost = float((F.binary_cross_entropy_with_logits(scores,yc,reduction="none")*wc).sum()/wc.sum())
        history.append(cost)
        if best is None or cost<best[0]:
            best = (cost,epoch+1,copy.deepcopy(model.state_dict()))
    model.load_state_dict(best[2])
    scores = evaluate(model,xc).sigmoid()
    threshold = min(.5,float(scores[yc.bool()].min()))
    out = run/"localizers/regions"
    out.mkdir(parents=True,exist_ok=False)
    torch.save(model.state_dict(),out/"weights.pth")
    receipt = dict(arm="regions",seed=seed,epochs=24,best_epoch=best[1],validation_loss=best[0],history=history,
                   risk_threshold=threshold, fit=len(fit), annotated_obstructions=len(positives),
                   annotated_events=len({r["event"] for r in fit if r["sha256"] in positives}),
                   calibration=len(cal), synthetic_pairs=len(renderings), device=torch.cuda.get_device_name(),
                   annotation_sha256=sha256(annotation_file.read_bytes()).hexdigest(),
                   weight_sha256=sha256((out/"weights.pth").read_bytes()).hexdigest())
    (out/"fit.json").write_text(json.dumps(receipt,indent=2),encoding="utf-8")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run",type=Path)
    args = parser.parse_args()
    source = (args.run/"benchmark.json").read_bytes()
    expected = json.loads((args.run/"experiment-plan.json").read_bytes())["benchmark_sha256"]
    if sha256(source).hexdigest()!=expected or pillow_version!="10.2.0":
        raise ValueError("Frozen benchmark or preprocessing mismatch.")
    rows = json.loads(source)["rows"]
    fit(args.run,rows)
    out = args.run/"localizers/regions"
    scores = replay(rows,out)
    (out/"scores.json").write_text(json.dumps(scores,allow_nan=False),encoding="utf-8")


if __name__ == "__main__":
    main()
