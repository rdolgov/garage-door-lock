"""Replay the desktop change comparator against explicitly verified, preceding references."""
import argparse
from datetime import datetime
from hashlib import sha256
from io import BytesIO
import json
import os
from pathlib import Path
import sys
from tempfile import NamedTemporaryFile

from PIL import Image

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from tools.spatial_clearance.path_evidence import EmptyFrame, EmptyReference, assess_path


def verified_bytes(directory, source, digest):
    path = directory / source
    data = path.read_bytes()
    if sha256(data).hexdigest() != digest:
        raise ValueError(f"Source checksum mismatch: {path}")
    return data


def timestamp(value):
    instant = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if instant.utcoffset() is None:
        raise ValueError("Capture times must have an explicit time zone.")
    return instant


def load_pairs(path):
    """Each pair contains two source records with their own provenance."""
    pairs = {}
    for row in json.loads(path.read_bytes())["pairs"]:
        frames = [EmptyFrame(verified_bytes(path.parent, f["path"], f["sha256"]),
                             f["sha256"], f["captured_at"], f["opening"], f["registration"],
                             f["visually_verified_empty"]) for f in row["frames"]]
        ref = EmptyReference(frames)
        pairs.setdefault((ref.opening, frames[0].registration), []).append(ref)
    for key, group in pairs.items():
        group.sort(key=lambda r: r.times[-1])
        if len({r.times[-1] for r in group}) != len(group):
            raise ValueError(f"Ambiguous reference pairs ending at the same time for {key}")
    return pairs


def load_poses(path):
    # replay_pose writes JSONL; archived runs also use a JSON object keyed by hash.
    raw = path.read_text(encoding="utf-8-sig")
    try:
        result = json.loads(raw)
    except json.JSONDecodeError:
        result = [json.loads(line) for line in raw.splitlines() if line.strip()]
    if isinstance(result, dict) and "sha256" not in result:
        return result
    rows = result if isinstance(result, list) else [result]
    by_hash = {r["sha256"]: r for r in rows}
    if len(rows) != len(by_hash):
        raise ValueError("Pose results contain duplicate source hashes.")
    return by_hash


def matching_silhouette(pose, instances, mask_directory):
    if (pose.get("status") != "outside" or len(pose.get("people", [])) != 1
            or len(instances) != 1 or not instances[0]["score"] >= .8):
        return None
    a, b = pose["people"][0]["box"], instances[0]["box"]
    overlap = max(0, min(a[2], b[2]) - max(a[0], b[0])) * max(0, min(a[3], b[3]) - max(a[1], b[1]))
    area_a, area_b = (a[2]-a[0])*(a[3]-a[1]), (b[2]-b[0])*(b[3]-b[1])
    union = area_a + area_b - overlap
    if not (union > 0 and overlap / union >= .7):
        return None
    data = verified_bytes(mask_directory, instances[0]["path"], instances[0]["mask_sha256"])
    with Image.open(BytesIO(data)) as image:
        return image.convert("L")


def replay(manifest, reference_manifest, pose_results, instance_results, output):
    if output.exists():
        raise FileExistsError(output)
    pairs = load_pairs(reference_manifest)
    poses = load_poses(pose_results)
    instances = json.loads(instance_results.read_bytes())
    rows = json.loads(manifest.read_bytes())["rows"]
    if not rows or len({r["sha256"] for r in rows}) != len(rows):
        raise ValueError("Expected distinct hash-addressed target images.")
    results = {}
    for row in rows:
        key = row["sha256"]
        raw = verified_bytes(manifest.parent, row["path"], key)
        opening, registration = row["opening"], row["registration"]
        at = timestamp(row["captured_at"])
        candidates = pairs.get((opening, registration), [])
        reference = next((ref for ref in reversed(candidates) if ref.times[-1] < at), None)
        assigned = None
        if reference is not None:
            assigned = matching_silhouette(poses.get(key, {}), instances.get(key, []), instance_results.parent)
        with Image.open(BytesIO(raw)) as image:
            assessment = assess_path(image, reference, opening=opening, captured_at=row["captured_at"],
                                     registration=registration, exterior_person_mask=assigned)
        results[key] = dict(assessment, person_attribution_available=assigned is not None)
    output.parent.mkdir(parents=True, exist_ok=True)
    scratch = None
    try:
        with NamedTemporaryFile("w", dir=output.parent, delete=False, encoding="utf-8") as destination:
            scratch = Path(destination.name)
            json.dump(results, destination, allow_nan=False)
        # Exclusive publication prevents replacing a frozen run, including between simultaneous calls.
        os.link(scratch, output)
    finally:
        if scratch is not None:
            scratch.unlink(missing_ok=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("manifest", type=Path, help="JSON rows with path, sha256, opening, registration, captured_at.")
    parser.add_argument("output", type=Path, help="New local JSON object keyed by source SHA-256.")
    parser.add_argument("--references", required=True, type=Path, help="JSON pairs of two reviewed frames; each frame has target fields and visually_verified_empty=true.")
    parser.add_argument("--poses", required=True, type=Path, help="Per-hash pose JSON or replay_pose JSONL.")
    parser.add_argument("--instances", required=True, type=Path, help="Per-hash instance JSON from instances.py.")
    args = parser.parse_args()
    replay(args.manifest, args.references, args.poses, args.instances, args.output)
