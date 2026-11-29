"""Replay spatial evidence without writing any live state."""
import argparse
import json
from pathlib import Path
import sys


def decision(previous, veto, pose, path, local, *, require_reference=True):
    def result(state, fallback, reason):
        return dict(state=state, fallback=fallback, reason=reason)

    if previous not in ("open_clear", "open_blocked"):
        return result(previous, True, "door_not_confirmed_open")
    if veto:
        return result(previous, True, "protected_obstruction_check")
    if pose == "near_or_crossing":
        return result("open_blocked", False, "person_near_threshold")
    if require_reference and path["state"] == "path_risk":
        return result("open_blocked", False, "independent_swept_area_change")
    if pose != "outside" or local is None:
        return result(previous, True, "outside_location_unconfirmed")
    if require_reference and path["state"] != "path_clear_evidence":
        return result(previous, True, path["reason"])
    if local["risk"]:
        return result("open_blocked", False, "trained_obstruction_map")
    return result("open_clear", False, "exterior_pose_with_low_obstruction_score")


def main():
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
    from tools.spatial_clearance.replay_path import load_poses

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--arm", choices=("bag", "bag_and_shapes", "regions"))
    parser.add_argument("--poses", type=Path, help="Override the archived pose results with pose JSON or JSONL.")
    parser.add_argument("--without-reference", action="store_true", help="Diagnostic comparison")
    args = parser.parse_args()
    read = lambda rel: json.loads((args.run / rel).read_bytes())
    arm = args.arm or read("localizer-selection.json")["winner"]
    poses = load_poses(args.poses or args.run / "pose/results.json")
    paths = read("path/results.json")
    maps = read(f"localizers/{arm}/scores.json")
    vetoes = read("protected-veto.json")["protected_veto"]
    rows = []
    for item in read("benchmark.json")["rows"]:
        key = item["sha256"]
        assessment = decision(item["baseline"], vetoes[key], poses[key]["status"], paths[key],
                              maps[key], require_reference=not args.without_reference)
        rows.append({"sha256":key, **assessment})
    with args.output.open("x", encoding="utf-8") as file:
        json.dump({"head":arm, "require_reference":not args.without_reference, "rows":rows}, file)


if __name__ == "__main__":
    main()
