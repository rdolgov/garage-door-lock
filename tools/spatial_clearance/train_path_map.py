"""Train a stride-four obstruction heatmap from event-split camera photographs."""

import argparse
from collections import Counter, defaultdict
from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, __version__ as pillow_version
import torch
from torch import nn
from torch.nn import functional as F
from torchvision.models import MobileNet_V3_Small_Weights, mobilenet_v3_small

SOURCE_SIZE = (720, 1280)
INPUT_SIZE = (360, 640)
MAP_SIZE = (160, 90)
SEED = 292349
SAMPLES_PER_ANCHOR = 5


def write(path, document):
    with path.open("x", encoding="utf-8") as output:
        json.dump(document, output, indent=2, allow_nan=False)


def load_rows(manifest):
    document = json.loads(manifest.read_bytes())
    seen = set()
    event_splits = defaultdict(set)
    for row in document["rows"]:
        identity = row["sha256"]
        if identity in seen or row["expected"] not in ("open_clear", "open_blocked"):
            raise ValueError(f"Invalid example: {identity}.")
        if row["split"] not in ("fit", "calibration", "test", "evening", "morning", "morning_pairs", "regression"):
            raise ValueError("Unknown partition.")
        seen.add(identity)
        if row["split"] not in ("regression", "morning_pairs"):
            event_splits[row["event"]].add(row["split"])
        if row.get("box"):
            x0, y0, x1, y1 = row["box"]
            if not (0 <= x0 < x1 <= 720 and 0 <= y0 < y1 <= 1280):
                raise ValueError(f"Invalid obstruction box on {identity}.")
        if row.get("seam") and (row["split"] != "fit" or row["expected"] != "open_clear"):
            raise ValueError("Only fit Clear photos may be synthesis parents.")
    if any(len(splits) != 1 for splits in event_splits.values()):
        raise ValueError("Original recording event crosses a split.")
    original = {row["sha256"]: row for row in document["rows"]}
    for row in document["rows"]:
        if row["split"] == "morning_pairs":
            parent = original[row["source_sha256"]]
            if parent["split"] != "morning" or parent["event"] != row["event"]:
                raise ValueError("The paired audit has a fitting background.")
    return document


def photo(row):
    raw = Path(row["path"]).read_bytes()
    if sha256(raw).hexdigest() != row["sha256"]:
        raise ValueError(f"Changed JPEG {row['sha256']}.")
    with Image.open(BytesIO(raw)) as image:
        if image.size != SOURCE_SIZE:
            raise ValueError(f"Unsupported geometry {image.size}.")
        return image.convert("RGB")


def pack(image):
    return np.asarray(image.resize(INPUT_SIZE, Image.Resampling.BILINEAR))


class Features(nn.Module):
    """Keep shallow textures and high-level features at their original locations."""

    def __init__(self):
        super().__init__()
        weights = MobileNet_V3_Small_Weights.IMAGENET1K_V1
        network = mobilenet_v3_small(weights=weights).features
        self.stride4 = network[:2]
        self.stride8 = network[2:4]
        self.stride16 = network[4:9]
        stats = weights.transforms()
        self.register_buffer("mean", torch.tensor(stats.mean).reshape(1, 3, 1, 1))
        self.register_buffer("std", torch.tensor(stats.std).reshape(1, 3, 1, 1))
        y, x = torch.meshgrid(torch.linspace(-1, 1, MAP_SIZE[0]), torch.linspace(-1, 1, MAP_SIZE[1]), indexing="ij")
        self.register_buffer("coordinates", torch.stack((x, y))[None])

    def forward(self, x):
        shallow = self.stride4((x - self.mean) / self.std)
        medium = self.stride8(shallow)
        deep = self.stride16(medium)
        aligned = [F.interpolate(v, size=MAP_SIZE, mode="bilinear", align_corners=False) for v in (medium, deep)]
        local_rgb = F.avg_pool2d(x, 4)
        return torch.cat((shallow, *aligned, local_rgb, self.coordinates.expand(len(x), -1, -1, -1)), dim=1)


def heatmap_head(channels):
    return nn.Sequential(
        nn.Conv2d(channels, 36, 1), nn.SiLU(),
        nn.Conv2d(36, 36, 3, padding=1, groups=36), nn.SiLU(),
        nn.Conv2d(36, 24, 1), nn.SiLU(), nn.Conv2d(24, 1, 1),
    )


def relight(x, variant):
    if variant == 0:
        return x
    gain, gamma, direction = {1:(.78, 1.16, .16), 2:(1.21, .90, -.16)}[variant]
    ramp = torch.linspace(-1, 1, x.shape[-1], device=x.device)
    return (gain * x.pow(gamma) * (1 + direction * ramp)).clamp(0, 1)


@torch.inference_mode()
def encode(encoder, images, variations):
    results = []
    for start in range(0, len(images), 8):
        batch = torch.as_tensor(np.stack(images[start:start + 8]), device="cuda")
        batch = batch.permute(0, 3, 1, 2).float() / 255
        with torch.autocast("cuda", dtype=torch.float16):
            result = torch.stack([encoder(relight(batch, i)).half() for i in range(variations)], dim=1)
        results.append(result)
    return torch.cat(results)


def render_box(image, center, bottom, width, height, side, depth, color):
    frame = image.copy()
    draw = ImageDraw.Draw(frame)
    left = center - width // 2
    right = center + width // 2
    top = bottom - height
    front = [(left, top + depth), (right - side, top + depth),
             (right - side, bottom), (left, bottom)]
    roof = [(left, top + depth), (left + side, top), (right, top), (right - side, top + depth)]
    wall = [front[1], roof[2], (right, bottom - depth), front[2]]
    tint = lambda amount: tuple(max(0, min(255, c + amount)) for c in color)
    draw.polygon(roof, fill=tint(18))
    draw.polygon(wall, fill=tint(-21))
    draw.polygon(front, fill=color)
    draw.line([front[0], front[1]], fill=tint(-10), width=1)
    return frame, [left, top, right + 1, bottom + 1]


def paired_overlays(rows, images):
    rng = np.random.default_rng(SEED)
    variants, sources, boxes, details = [], [], [], []
    for index, row in enumerate(rows):
        if not row.get("seam"):
            continue
        (x0,y0),(x1,y1) = row["seam"]
        for _ in range(SAMPLES_PER_ANCHOR):
            width = int(rng.choice([24,35,48,68,95,122]))
            height = int(rng.uniform(.4,1.15)*width)
            y = int(rng.integers(1005,1221))
            x = round(x0 + (x1-x0)*(y-y0)/(y1-y0)) + int(rng.integers(-5,6))
            side = max(3, width // 5)
            depth = max(2, height // 6)
            color = tuple(int(v) for v in rng.integers(66,213,size=3))
            # The identically colored object is moved wholly outside the assumed floor line.
            exterior_x = x - int(width * .75) - int(rng.integers(53,87))
            positive, box = render_box(images[index],x,y,width,height,side,depth,color)
            negative, outside = render_box(images[index],exterior_x,y,width,height,side,depth,color)
            variants.extend((pack(positive), pack(negative)))
            sources.append(index)
            boxes.append(box)
            details.append({"parent":row["sha256"], "path_box":box, "outside_box":outside,
                            "color":color, "floor_anchor":[x,y]})
    if not sources:
        raise ValueError("No visually registered clear fitting backgrounds.")
    return variants, sources, boxes, details


def grid_box(box):
    if box is None:
        return torch.ones(MAP_SIZE, dtype=torch.bool, device="cuda")
    x0,y0,x1,y1 = box
    y = (torch.arange(MAP_SIZE[0], device="cuda") + .5) * (1280 / MAP_SIZE[0])
    x = (torch.arange(MAP_SIZE[1], device="cuda") + .5) * (720 / MAP_SIZE[1])
    cells = (x[None] >= x0) & (x[None] < x1) & (y[:, None] >= y0) & (y[:, None] < y1)
    if not cells.any():
        raise ValueError(f"Obstruction box spans no cells: {box}.")
    return cells


def risk(maps):
    return maps.flatten(1).topk(3, dim=-1).values.mean(dim=-1)


def event_weights(rows):
    counts = Counter((r["event"],r["expected"]) for r in rows)
    events = Counter(expected for _,expected in counts)
    return torch.tensor([1 / (events[r["expected"]] * counts[r["event"],r["expected"]]) for r in rows],
                        device="cuda")


@torch.inference_mode()
def predict(model, features):
    model.eval()
    maps = []
    for batch in features.split(12):
        with torch.autocast("cuda", dtype=torch.float16):
            maps.append(model(batch)[:,0].float())
    fields = torch.cat(maps)
    return risk(fields).sigmoid(), fields.flatten(1).argmax(dim=1), fields


def fit(name, fit_rows, x, eval_rows, val_x, pair, pair_source, pair_masks, epochs, folder):
    torch.manual_seed(SEED)
    model = heatmap_head(x.shape[2]).cuda()
    optimizer = torch.optim.AdamW(model.parameters(), lr=.0014, weight_decay=.02)
    schedule = torch.optim.lr_scheduler.CosineAnnealingLR(optimizer, epochs, eta_min=.00015)
    weights = event_weights(fit_rows)
    vweights = event_weights(eval_rows)
    gold = torch.tensor([row["expected"] == "open_blocked" for row in fit_rows], device="cuda").float()
    val_gold = torch.tensor([row["expected"] == "open_blocked" for row in eval_rows], device="cuda").float()
    masks = torch.stack([grid_box(r.get("box")) for r in fit_rows])
    val_regions = torch.stack([grid_box(r.get("box")) for r in eval_rows])
    val_annotated = torch.tensor([bool(r.get("box")) for r in eval_rows], device="cuda")
    pair_weights = weights[pair_source]
    best, history = None, []
    for epoch in range(1, epochs + 1):
        model.train()
        choices = torch.multinomial(weights, len(fit_rows), replacement=True)
        losses = []
        for indexes in choices.split(12):
            views = torch.randint(3, (len(indexes),), device="cuda")
            render = torch.multinomial(pair_weights, min(len(indexes),8), replacement=True)
            relit = torch.randint(3, (len(render),), device="cuda")
            with torch.autocast("cuda", dtype=torch.float16):
                input_batch = torch.cat((x[indexes,views], pair[render,0,relit], pair[render,1,relit],
                                         x[pair_source[render],relit]))
                real, inside, outside, before = model(input_batch)[:,0].float().split(
                    (len(indexes),len(render),len(render),len(render)))
            real_loss = F.binary_cross_entropy_with_logits(
                risk(real.masked_fill(~masks[indexes], -30)),gold[indexes])
            region = pair_masks[render]
            added = risk(inside.masked_fill(~region,-30))
            clean_at_box = risk(before.masked_fill(~region,-30))
            pair_class = F.softplus(-added) + F.softplus(risk(outside)) + F.softplus(risk(before))
            pair_location = F.softplus(1.25 - (added - clean_at_box))
            away = risk(inside.masked_fill(region,-30))
            loss = real_loss + .32 * pair_class.mean() + .22 * pair_location.mean() + .13 * F.softplus(away).mean()
            optimizer.zero_grad(set_to_none=True)
            loss.backward()
            nn.utils.clip_grad_norm_(model.parameters(),4.)
            optimizer.step()
            losses.append(loss.detach())
        schedule.step()
        vp, peak, _ = predict(model,val_x)
        losses_val = F.binary_cross_entropy(vp.clamp(1e-6,1-1e-6),val_gold,reduction="none")
        balanced = float((losses_val * vweights).sum() / vweights.sum())
        hits = val_regions.flatten(1).gather(1,peak[:,None]).squeeze(1)
        location_cost = float((~hits[val_annotated]).float().mean()) if val_annotated.any() else 0.
        r = {"epoch":epoch,"fit_loss":float(torch.stack(losses).mean()),
             "calibration_loss":balanced,"annotated_calibration_peak_error":location_cost}
        history.append(r)
        objective = balanced + .15 * location_cost
        if best is None or objective < best[0]:
            state = {k:v.detach().cpu().clone() for k,v in model.state_dict().items()}
            best = (objective, r, state)
        if epoch % 6 == 0:
            print(name, "epoch", epoch, r, flush=True)
    _, chosen, state = best
    model.load_state_dict(state)
    scores, _, _ = predict(model,val_x)
    # Calibrate both explicitly different uses on unseen calibration events only.
    all_obstacles = min(.5, float(scores[val_gold.bool()].min()))
    negatives = scores[~val_gold.bool()].sort().values
    index = max(0, len(negatives) - 3)
    conservative_add_on = max(.5, float(negatives[index]) + 1e-6)
    output = folder / (name + ".pt")
    torch.save(state, output)
    result = {**chosen,"history":history,"weights_sha256":sha256(output.read_bytes()).hexdigest(),
              "fit":len(fit_rows),"located_fit_obstacles":sum(bool(r.get("box")) for r in fit_rows),
              "thresholds":{"standalone":all_obstacles,"one_way_warning":conservative_add_on},
              "selection":"Minimum event-balanced real calibration BCE plus 0.15 times annotated localization error."}
    write(folder / (name + "-selection.json"),result)
    print(name, "selected", {k:v for k,v in result.items() if k!="history"}, flush=True)
    return model, result


def summarise(rows, states):
    positives = [r for r in rows if r["expected"]=="open_blocked"]
    negatives = [r for r in rows if r["expected"]=="open_clear"]
    return {"obstacles":len(positives), "clear":len(negatives),
            "obstacles_warned":sum(states[r["sha256"]]=="open_blocked" for r in positives),
            "clear_accepted":sum(states[r["sha256"]]=="open_clear" for r in negatives),
            "false_clear_ids":[r["sha256"] for r in positives if states[r["sha256"]]=="open_clear"],
            "false_warning_ids":[r["sha256"] for r in negatives if states[r["sha256"]]=="open_blocked"]}


def replay(model, result, rows, input_features, output, name):
    scores, peaks, fields = predict(model,input_features)
    table = {}
    new_direct, additive, baseline = {},{},{}
    for r, p, cell in zip(rows,scores.tolist(),peaks.tolist(),strict=True):
        key, previous = r["sha256"], r.get("baseline")
        loc_y,loc_x = divmod(cell,MAP_SIZE[1])
        point = [(loc_x+.5)*8,(loc_y+.5)*8]
        box = r.get("box")
        located = bool(box and box[0] <= point[0] < box[2] and box[1] <= point[1] < box[3])
        table[key] = {"score":p,"peak_xy":point,"inside_annotation":located if box else None}
        new_direct[key] = "open_blocked" if p >= result["thresholds"]["standalone"] else "open_clear"
        additive[key] = ("open_blocked" if previous=="open_clear" and p >= result["thresholds"]["one_way_warning"]
                         else previous)
        baseline[key] = previous
    cases = {part:[r for r in rows if r["split"]==part] for part in sorted({r["split"] for r in rows})}
    metrics = {part:{**{label:summarise(group,pred) for label,pred in
                        (("baseline",baseline),("standalone",new_direct),("warning_only",additive))},
                     "located_peaks":sum(table[r["sha256"]]["inside_annotation"] is True for r in group),
                     "located_and_warned":sum(table[r["sha256"]]["inside_annotation"] is True
                                              and new_direct[r["sha256"]]=="open_blocked" for r in group),
                     "boxed_count":sum(bool(r.get("box")) for r in group),
                     "baseline_unknown_count":sum(not baseline[r["sha256"]] or baseline[r["sha256"]]
                                                not in ("open_clear","open_blocked") for r in group)}
               for part, group in cases.items()}
    write(output / (name + "-replay.json"),{"metrics":metrics,"scores":table})
    for part,m in metrics.items():
        print(name, part, [(k,v["obstacles_warned"],v["clear_accepted"]) for k,v in m.items() if isinstance(v,dict)],
              "located",m["located_peaks"],"/",m["boxed_count"], flush=True)
    # Archive only a compact, local set of heatmaps, aligned with original annotations.
    examples = []
    for idx,r in enumerate(rows):
        if r["split"]=="evening" or (r["split"]=="morning_pairs" and len([a for a in examples if a[1]["split"]=="morning_pairs"])<6):
            examples.append((idx,r))
    if examples:
        contact = Image.new("RGB",(6*180,((len(examples)+5)//6)*345),"#17242c")
        draw = ImageDraw.Draw(contact)
        for j,(idx,r) in enumerate(examples):
            frame = photo(r).resize((180,320))
            layer = Image.new("RGBA",frame.size,(255,70,25,0))
            alpha = (fields[idx].sigmoid().cpu().numpy() * 155).astype(np.uint8)
            layer.putalpha(Image.fromarray(alpha).resize(frame.size,Image.Resampling.BILINEAR))
            blended = Image.alpha_composite(frame.convert("RGBA"),layer).convert("RGB")
            overlay = ImageDraw.Draw(blended)
            if r.get("box"):
                overlay.rectangle(tuple(v/4 for v in r["box"]),outline="#93ffd4",width=2)
            x,y = [v/4 for v in table[r["sha256"]]["peak_xy"]]
            overlay.ellipse((x-3,y-3,x+3,y+3),fill="#ffce53")
            dx,dy = j%6*180,j//6*345
            contact.paste(blended,(dx,dy))
            draw.text((dx+4,dy+322),f'{r.get("pi_id",r["sha256"][:7])} {table[r["sha256"]]["score"]:.3f}',fill="white")
        contact.save(output / (name + "-heatmaps.jpg"),quality=93)


def run(manifest, output, epochs):
    if pillow_version != "10.2.0" or not torch.cuda.is_available():
        raise RuntimeError("Requires desktop CUDA and Pillow 10.2.0.")
    doc = load_rows(manifest)
    rows = doc["rows"]
    raw_fit = [r for r in rows if r["split"] in ("fit","evening")]
    fitting_images = [photo(r) for r in raw_fit]
    views, anchor_ids, target_boxes, rendered = paired_overlays(raw_fit,fitting_images)
    cal = [r for r in rows if r["split"]=="calibration"]
    replay_rows = [r for r in rows if r["split"]!="fit"]
    output.mkdir(parents=True,exist_ok=False)
    write(output / "plan.json",{"manifest_sha256":sha256(manifest.read_bytes()).hexdigest(),
                                "seed":SEED,"epochs":epochs,"device":torch.cuda.get_device_name(),
                                "shape":MAP_SIZE,"input":INPUT_SIZE,"renderings":rendered,
                                "arms":["held-evening","included-evening"],"photometric_variants":3})
    encoder = Features().cuda().eval().requires_grad_(False)
    torch.save(encoder.state_dict(),output / "frozen-encoder.pt")
    print("Extracting",len(raw_fit),"originals and",len(rendered),"matched training pairs.",flush=True)
    fit_x = encode(encoder,[pack(im) for im in fitting_images],3)
    pair_x = encode(encoder,views,3).reshape(len(rendered),2,3,*fit_x.shape[2:])
    val_x = encode(encoder,[pack(photo(r)) for r in cal],1)[:,0]
    fit_models = []
    for arm in ("held-evening","included-evening"):
        ids = [i for i,r in enumerate(raw_fit) if r["split"]=="fit" or arm=="included-evening"]
        new_index = {old:new for new,old in enumerate(ids)}
        source = torch.tensor([new_index[i] for i in anchor_ids],device="cuda")
        learned, result = fit(arm,[raw_fit[i] for i in ids],fit_x[ids],cal,val_x,pair_x,source,
                              torch.stack([grid_box(box) for box in target_boxes]),epochs,output)
        fit_models.append((arm,learned,result))
    del fit_x,pair_x,val_x
    test_x = encode(encoder,[pack(photo(r)) for r in replay_rows],1)[:,0]
    for arm,model,result in fit_models:
        replay(model,result,replay_rows,test_x,output,arm)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("manifest",type=Path)
    parser.add_argument("output",type=Path)
    parser.add_argument("--epochs",type=int,default=24)
    args = parser.parse_args()
    if args.epochs < 1:
        parser.error("epochs must be positive")
    run(args.manifest,args.output,args.epochs)


if __name__ == "__main__":
    main()
