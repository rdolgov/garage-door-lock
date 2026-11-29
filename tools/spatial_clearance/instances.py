"""Extract separate person silhouettes for offline spatial clearance replay."""
import argparse
from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path
from time import perf_counter

import torch
from PIL import Image
from torchvision.models.detection import MaskRCNN_ResNet50_FPN_V2_Weights, maskrcnn_resnet50_fpn_v2


WEIGHTS_SHA = "73cbd0190fcbe3ba339921fbce2c3a0b6bb9126c9a133c85e43a2a8e060a109e"


def save_json(path, document):
    temp = path.with_suffix(".tmp")
    temp.write_text(json.dumps(document, indent=2, allow_nan=False), encoding="utf-8")
    temp.replace(path)


def extract(rows, directory, device):
    directory.mkdir(parents=True, exist_ok=True)
    weights = MaskRCNN_ResNet50_FPN_V2_Weights.COCO_V1
    model = maskrcnn_resnet50_fpn_v2(weights=weights, progress=False).eval().to(device)
    weights_path = Path(torch.hub.get_dir()) / "checkpoints" / weights.url.rsplit("/",1)[1]
    if sha256(weights_path.read_bytes()).hexdigest() != WEIGHTS_SHA:
        raise ValueError("Instance segmentation checkpoint differs from the studied model.")
    transform = weights.transforms()
    index_path = directory / "evidence.json"
    index = json.loads(index_path.read_bytes()) if index_path.exists() else {}
    for ordinal, row in enumerate(rows):
        key = row["sha256"]
        raw = Path(row["path"]).read_bytes()
        if sha256(raw).hexdigest() != key:
            raise ValueError(f"Image hash mismatch for {row['id']}")
        if key in index and all(Path(m["path"]).is_file() and
                                sha256(Path(m["path"]).read_bytes()).hexdigest() == m["mask_sha256"]
                                for m in index[key]):
            continue
        with Image.open(BytesIO(raw)) as im:
            source = im.convert("RGB")
        people = []
        if source.size == (720, 1280):
            with torch.inference_mode():
                pred = model([transform(source).to(device)])[0]
            keep = (pred["labels"] == 1) & (pred["scores"] >= 0.8)
            for box, score, mask in zip(pred["boxes"][keep].tolist(), pred["scores"][keep].tolist(), pred["masks"][keep]):
                path = directory / f"{key}-{len(people)}.png"
                binary = ((mask[0] >= 0.5).byte().cpu().numpy() * 255)
                Image.fromarray(binary).save(path)
                people.append({"box": box, "score": score, "path": str(path.resolve()), "mask_sha256": sha256(path.read_bytes()).hexdigest()})
        index[key] = people
        if ordinal % 24 == 0:
            save_json(index_path, index)
    save_json(index_path, index)
    return index


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("manifest", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--device", default="cuda")
    args = parser.parse_args()
    started = perf_counter()
    rows = json.loads(args.manifest.read_bytes())["rows"]
    evidence = extract(rows, args.output, args.device)
    print(f"{len(evidence)} images indexed in {perf_counter()-started:.1f}s")
