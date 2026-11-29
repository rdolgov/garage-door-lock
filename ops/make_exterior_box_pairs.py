"""Make local paired JPEGs for testing clearance when someone is outside."""
import argparse
from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from PIL import Image

from audit_obstacle_model import encode, obstacle_variants


def build_pairs(originals, destination, seam_x):
    # Source geometry of the twelve existing development boxes. Only their
    # horizontal position changes with the location of the floor seam.
    width, height = 720, 1280
    shapes = []
    for name, img, (x, y, right, bottom), kind in obstacle_variants(Image.new("RGB", (width, height))):
        if kind == "box":
            left = seam_x - (right - x) // 2
            if left < 0 or left + right - x >= width:
                raise ValueError("The registered seam puts a box outside the image.")
            shapes.append((name, img.crop((x, y, right + 1, bottom + 1)), (left, y)))
    if not originals or len({r["sha256"] for r in originals}) != len(originals):
        raise ValueError("Supply at least one distinct reviewed original.")
    if destination.exists():
        raise FileExistsError(destination)
    destination.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=destination.parent) as temp:
        staging = Path(temp) / "pairs"
        staging.mkdir()
        write_pairs(originals, staging, destination, shapes, seam_x)
        staging.rename(destination)


def write_pairs(originals, staging, destination, shapes, seam_x):
    rows = []
    for item in originals:
        path = Path(item["path"]).resolve()
        raw = path.read_bytes()
        key = sha256(raw).hexdigest()
        if key != item["sha256"]:
            raise ValueError(f"Source checksum mismatch for {path.name}")
        with Image.open(BytesIO(raw)) as decoded:
            if decoded.size != (720, 1280):
                raise ValueError(f"Expected a registered 720 x 1280 view for {path.name}")
            frame = decoded.convert("RGB")
        rows.append(dict(id=key, path=str(path), image_sha256=key, expected="open_clear", synthetic=False))
        for name, box, origin in shapes:
            image = frame.copy()
            image.paste(box, origin)
            jpeg = encode(image, quality=95)
            case_id = f"{key}-{name}"
            output = destination / (case_id + ".jpg")
            (staging / output.name).write_bytes(jpeg)
            rows.append(dict(id=case_id, path=str(output.resolve()), image_sha256=sha256(jpeg).hexdigest(),
                             expected="open_blocked", synthetic=True, source_sha256=key,
                             box_xyxy=[*origin, origin[0]+box.width-1, origin[1]+box.height-1]))
    report = {"floor_seam_xy": [seam_x,1090], "cases":rows,
              "interpretation":"2-D synthetic objects with bases straddling the registered floor seam. Physical depth is assumed. All derivatives belong to their source event."}
    (staging / "manifest.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("sources", type=Path, help='Local JSON list of reviewed exterior Clear originals with path and sha256.')
    parser.add_argument("destination", type=Path, help="New directory for this specific event.")
    parser.add_argument("--seam-x", required=True, type=int, help="Floor-seam x coordinate at y=1090 in this camera view.")
    args = parser.parse_args()
    build_pairs(json.loads(args.sources.read_bytes()), args.destination, args.seam_x)
