"""Compare frozen per-image shadow decisions with the deployed detector."""
import argparse
from collections import Counter, defaultdict
from hashlib import sha256
import json
from pathlib import Path
import sys


def index_results(document):
    rows = document["rows"] if isinstance(document, dict) else document
    results = {}
    for row in rows:
        key = row["sha256"]
        if key in results or row["state"] not in ("open_clear", "open_blocked", "closed", "unknown"):
            raise ValueError(f"Duplicate or invalid shadow prediction for {key}")
        if "fallback" in row and type(row["fallback"]) is not bool:
            raise ValueError(f"fallback must be a boolean if supplied for {key}")
        results[key] = row
    return results


def summarize(rows, predictions):
    counts = Counter()
    events, obstacle_events, failed_events = set(), set(), set()
    gates = []
    for row in rows:
        key = row["sha256"]
        old, new, truth = row["baseline"], predictions[key]["state"], row["expected"]
        counts["images"] += 1
        counts["changes"] += old != new
        if "fallback" in predictions[key]:
            counts["fallback_reported"] += 1
            counts["fallback"] += predictions[key]["fallback"]
        if not row["synthetic"] and row.get("source_kind") == "reviewed_original":
            events.add(row["event"])
            if truth == "open_blocked":
                obstacle_events.add(row["event"])
                if new in ("open_clear", "closed"):
                    failed_events.add(row["event"])
        if truth in ("open_clear", "open_blocked", "closed", "unknown"):
            counts["labeled"] += 1
            counts["baseline_correct"] += old == truth
            counts["candidate_correct"] += new == truth
        counts["truth_clear"] += truth == "open_clear"
        counts["truth_blocked"] += truth == "open_blocked"
        if truth == "open_clear":
            counts["baseline_warned_on_clear"] += old == "open_blocked"
            counts["candidate_warned_on_clear"] += new == "open_blocked"
            counts["clear_fixed"] += old != "open_clear" and new == "open_clear"
        if truth == "open_blocked":
            for label in ("open_clear", "closed", "unknown"):
                counts[f"baseline_blocked_as_{label}"] += old == label
                counts[f"candidate_blocked_as_{label}"] += new == label
        lost_warning = truth == "open_blocked" and old == "open_blocked" and new != old
        new_miss = truth == "open_blocked" and new in ("open_clear", "closed") and old not in ("open_clear", "closed")
        lost_clear = truth == "open_clear" and old == "open_clear" and new != old
        unverifiable_clear = truth in ("uncertain", "unknown", None) and old != "open_clear" and new == "open_clear"
        counts["previously_correct_warnings_lost"] += lost_warning
        counts["new_obstacle_misses"] += new_miss
        counts["previously_correct_clear_lost"] += lost_clear
        counts["new_ambiguous_or_unreviewed_clear"] += unverifiable_clear
        if lost_warning or new_miss or lost_clear or unverifiable_clear:
            gates.append({"sha256": key, "expected": truth, "baseline": old, "candidate": new,
                          "event": row["event"], "group":row["group"], "synthetic":row["synthetic"]})
    return {**counts, "reviewed_original_events": len(events),
            "reviewed_original_obstacle_events":len(obstacle_events),
            "reviewed_original_events_with_obstacle_miss":len(failed_events)}, gates


def compare(benchmark, predictions):
    rows = benchmark["rows"]
    ids = {r["sha256"] for r in rows}
    if len(rows) != len(ids) or ids != predictions.keys():
        raise ValueError("Predictions must cover every unique frozen image exactly once.")
    subsets = defaultdict(list)
    for row in rows:
        subsets["all"].append(row)
        keys = {"split/" + row["split"], "cohort/" + row["group"]}
        keys.update("suite/" + name for name in row["groups"])
        if row["split"] == "test" and row.get("source_kind") == "reviewed_original":
            keys.add("reviewed_held_originals")
        for key in keys:
            subsets[key].append(row)
    metrics = {name:summarize(subset, predictions)[0] for name, subset in sorted(subsets.items())}
    _, regressions = summarize(rows, predictions)
    return {"metrics":metrics, "regressions":regressions}


def ordered(benchmark, predictions, frozen_path, reference_path):
    root = Path(__file__).resolve().parents[2]
    sys.path[:0] = [str(root), str(root / "capture_service")]
    from classifier import LinearSceneClassifier
    from tools.doorway_mask_study.audit import PairedClassifier, temporal_replay
    sources = benchmark["source_hashes"]
    if sha256(frozen_path.read_bytes()).hexdigest() not in sources.values():
        raise ValueError("Ordered replay input differs from the frozen comparison.")
    release = json.loads(frozen_path.read_bytes())
    if json.loads(reference_path.read_bytes())["onnx_sha256"] != release["reference_onnx"]:
        raise ValueError("Reference model digest does not match the ordered comparison.")
    active = LinearSceneClassifier.load(reference_path)
    outcomes = {k:v["state"] for k,v in predictions.items()}
    shadow = PairedClassifier(active, release["baseline"], outcomes)
    answer = {}
    for name, group, stride, offset in [("closing", "closing", 1, 0), ("closing_half", "closing", 2, 1),
                                         ("raised_hatch", "raised_hatch", 1, 0)]:
        frames = release["sequences"][group]
        before, after = [temporal_replay(model, frames, stride, offset) for model in (active, shadow)]
        answer[name] = {"same_decisions":before["decisions"] == after["decisions"], "baseline":before, "candidate":after}
    return answer


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("benchmark", type=Path)
    cli.add_argument("predictions", type=Path, help="JSON rows with sha256, final state and optional fallback boolean.")
    cli.add_argument("output", type=Path)
    cli.add_argument("--sequences", type=Path)
    cli.add_argument("--reference", type=Path)
    args = cli.parse_args()
    if bool(args.sequences) != bool(args.reference):
        cli.error("Specify both --sequences and --reference to run ordered replays.")
    frozen = args.benchmark.read_bytes()
    raw = args.predictions.read_bytes()
    benchmark = json.loads(frozen)
    predictions = index_results(json.loads(raw))
    report = compare(benchmark, predictions)
    report["benchmark_sha256"] = sha256(frozen).hexdigest()
    report["prediction_sha256"] = sha256(raw).hexdigest()
    if args.sequences:
        report["sequences"] = ordered(benchmark, predictions, args.sequences, args.reference)
    with args.output.open("x", encoding="utf-8") as f:
        json.dump(report, f, indent=2, allow_nan=False)


if __name__ == "__main__":
    main()
