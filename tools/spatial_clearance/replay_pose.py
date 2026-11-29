"""Run the desktop ankle-location cue on a locally frozen image manifest."""
import argparse
from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path
import sys
from tempfile import NamedTemporaryFile

from PIL import Image

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from tools.spatial_clearance.pose import PersonLocator, REFERENCE_SHA


def replay(manifest, output, device):
    if output.exists():
        raise FileExistsError(output)
    source = manifest.read_bytes()
    rows = json.loads(source)["rows"]
    if not rows or len({r["sha256"] for r in rows}) != len(rows):
        raise ValueError("Expected one row per distinct source hash.")
    locator = PersonLocator(ROOT / "data/desktop-review/images" / (REFERENCE_SHA + ".jpg"), device)
    output.parent.mkdir(parents=True, exist_ok=True)
    scratch = None
    try:
        with NamedTemporaryFile("w", dir=output.parent, delete=False, encoding="utf-8") as destination:
            scratch = Path(destination.name)
            for row in rows:
                raw = Path(row["path"]).read_bytes()
                if sha256(raw).hexdigest() != row["sha256"]:
                    raise ValueError(f"Source changed for {row['sha256']}")
                with Image.open(BytesIO(raw)) as image:
                    result = locator(image)
                destination.write(json.dumps({"sha256": row["sha256"], **result}, allow_nan=False) + "\n")
        scratch.rename(output)
    finally:
        if scratch is not None:
            scratch.unlink(missing_ok=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("manifest", type=Path)
    parser.add_argument("output", type=Path, help="New JSONL file for per-image measurements.")
    parser.add_argument("--device", default="cuda")
    args = parser.parse_args()
    replay(args.manifest, args.output, args.device)
