"""Package the validated offset mount locally; never generates or runs CAD.

Run only after the root review has completed validation and snapshots:
    .venv/Scripts/python.exe cad/camera_mount/prepare_offset_delivery.py
"""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import zipfile


HERE = Path(__file__).resolve().parent
WORKSPACE = HERE.parent.parent
DESTINATION = WORKSPACE / "garage-camera-offset-mount-v5.zip"
OFFSET_PARTS = ("offset_arm", "offset_carrier")
REUSED_PARTS = ("clip53_52_6", "pod_base", "pod_lid", "housing_adapter")
FIT_SAMPLES = ("fit53_53_0", "fit53_52_6", "fit53_52_2")


def model_files(stem: str, *, mesh: bool) -> list[Path]:
    suffixes = (".step.py", ".step", ".stl") if mesh else (".step.py", ".step")
    return [HERE / (stem + suffix) for suffix in suffixes]


def validation_file(stem: str) -> Path:
    path = HERE / "reports" / (stem + "-validate.json")
    if not path.is_file():
        raise FileNotFoundError(f"Required validation report is missing: {path}")
    data = json.loads(path.read_text(encoding="utf-8"))
    if data.get("ok") is not True or data.get("failureCount", 0) != 0:
        raise ValueError(f"Validation has not passed: {path}")
    return path


def collect_files() -> tuple[list[Path], list[str]]:
    required: list[Path] = []
    for stem in OFFSET_PARTS + REUSED_PARTS:
        required.extend(model_files(stem, mesh=True))
    required.extend(model_files("offset_assembly", mesh=False))
    required.extend(
        HERE / name
        for name in (
            "offset_parts.py",
            "pod_parts.py",
            "modular_parts.py",
            "pushon_parts.py",
            "OFFSET.md",
            "prepare_offset_delivery.py",
            "verify_offset_exports.py",
            "verify_offset_geometry.py",
        )
    )
    required.append(WORKSPACE / "requirements-cad.txt")
    for stem in OFFSET_PARTS + ("offset_assembly",):
        required.append(validation_file(stem))
    missing = [str(path) for path in required if not path.is_file()]
    if missing:
        raise FileNotFoundError("Missing required delivery files:\n" + "\n".join(missing))

    snapshots = sorted((HERE / "review").glob("offset*.png"))
    if not snapshots:
        raise FileNotFoundError("No reviewed offset snapshots found in review/offset*.png")
    assembly_snapshots = [path for path in snapshots if path.name.startswith("offset_assembly")]
    if not assembly_snapshots:
        raise FileNotFoundError("No offset_assembly snapshot found")
    reports = sorted(path for path in (HERE / "reports").glob("offset*") if path.is_file())
    vendor = sorted(path for path in (HERE / "vendor").rglob("*") if path.is_file())
    if not vendor:
        raise FileNotFoundError("Vendor reference files are missing")
    optional = [HERE / name for name in ("FIT53.md", "MODULAR.md", "BRIEF.md", "review_models.py", "check_exports.py")]
    included_samples: list[str] = []
    for stem in FIT_SAMPLES:
        sample_files = model_files(stem, mesh=True)
        if all(path.is_file() for path in sample_files):
            optional.extend(sample_files)
            included_samples.append(stem)
    for stem in REUSED_PARTS + tuple(included_samples):
        optional.extend(path for path in (HERE / "reports").glob(stem + "-*.json") if path.is_file())

    files = sorted(set(required + reports + snapshots + vendor + [path for path in optional if path.is_file()]))
    for path in files:
        path.resolve().relative_to(WORKSPACE.resolve())
    return files, included_samples


def main() -> None:
    files, included_samples = collect_files()
    entries: dict[str, bytes] = {}
    for path in files:
        archive_name = (
            "requirements-cad.txt"
            if path == WORKSPACE / "requirements-cad.txt"
            else (Path("camera_mount") / path.relative_to(HERE)).as_posix()
        )
        entries[archive_name] = path.read_bytes()
    entries["camera_mount/README.md"] = (HERE / "OFFSET.md").read_bytes()
    manifest = {name: hashlib.sha256(data).hexdigest() for name, data in sorted(entries.items())}
    entries["delivery-sha256.json"] = (json.dumps(manifest, indent=2) + "\n").encode("utf-8")

    temporary = DESTINATION.with_suffix(".zip.tmp")
    with zipfile.ZipFile(temporary, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for name, data in sorted(entries.items()):
            archive.writestr(name, data)
    with zipfile.ZipFile(temporary) as archive:
        invalid = archive.testzip()
        if invalid is not None:
            raise ValueError(f"ZIP integrity check failed for {invalid}")
        if set(archive.namelist()) != set(entries):
            raise ValueError("ZIP member list does not match the collected delivery files")
        for name, digest in manifest.items():
            if hashlib.sha256(archive.read(name)).hexdigest() != digest:
                raise ValueError(f"ZIP checksum mismatch: {name}")
    os.replace(temporary, DESTINATION)
    print(json.dumps({
        "archive": str(DESTINATION),
        "bytes": DESTINATION.stat().st_size,
        "entry_count": len(entries),
        "fit_samples": included_samples,
        "sha256": hashlib.sha256(DESTINATION.read_bytes()).hexdigest(),
        "generated_cad": False,
    }, indent=2))


if __name__ == "__main__":
    main()
