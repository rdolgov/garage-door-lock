"""Export a fitted exterior clearance score on a verified active scene graph.

The additional branch requires both the learned clearance score and a match
to the fitted appearance range. It retains the existing eligibility checks,
requires the floor veto to be inactive, and leaves the final obstruction
decision in place. The diagonal and projected fits share this exporter.
"""

import argparse
import base64
from datetime import datetime, timezone
from hashlib import sha256
import json
from pathlib import Path

import numpy as np
import onnx
from onnx import helper, numpy_helper

from add_headlight_clearance_branch import initializers


ACTIVE = "7dad0b87eaf57fb258cc6494eeb4ed4875df56dde97fac7a9175af0ce2a576a5"
COMPATIBILITY_SOURCE = "b11d27796862aeec9e7484da5f9143f076ba41a44304e3e60f7a2fe35e152867"
BRANCH = "exterior_event_invariant_"
COMPATIBILITY_BRANCH = "exterior_20261202_recent_"
EXTERIOR = "paired_exterior_20261130_"
GATE = EXTERIOR + "eligible_5"
FEATURES = "/Reshape_output_0"


def export_graph(graph, fit):
    """Add the fitted score before the exact existing final obstruction check."""
    raw = graph.SerializeToString()
    identity = sha256(raw).hexdigest()
    if identity == ACTIVE:
        parents = (GATE + "_through_farther_pose", "daylight_empty_bay_accepted")
        prefix, previous = BRANCH, GATE + "_through_empty_bay"
    elif identity == COMPATIBILITY_SOURCE:
        parents = (GATE + "_through_empty_bay", BRANCH + "accepted")
        prefix, previous = COMPATIBILITY_BRANCH, GATE + "_through_exterior_events"
    else:
        raise ValueError("Expected a verified reference graph for this exporter.")
    model = onnx.load_from_string(raw)
    nodes = model.graph.node
    by_name = {node.name: node for node in nodes}
    gate = by_name[GATE]
    if gate.op_type != "Or" or tuple(gate.input) != parents:
        raise ValueError("The existing exterior acceptance sequence changed.")
    for output in ("logits", "baseline_logits"):
        node = by_name[output]
        if (node.op_type != "Where" or list(node.input) != [
            "paired_obstruction_veto_2", "paired_obstruction_warning", "paired_obstruction_previous_" + output
        ]):
            raise ValueError("The independent obstruction check must remain last.")

    values = initializers(fit)
    for name, value in values.items():
        model.graph.initializer.append(numpy_helper.from_array(value, prefix + name))
    site = next(i for i, node in enumerate(nodes) if node.name == GATE)
    nodes[site].name = nodes[site].output[0] = previous
    extra = []

    def op(kind, suffix, *inputs, output=None, **attrs):
        name = output or prefix + suffix
        extra.append(helper.make_node(kind, inputs, [name], name=name, **attrs))
        return name

    score = op("Gemm", "score", FEATURES, prefix + "weights", prefix + "b", transB=1)
    evidence = op("GreaterOrEqual", "evidence", score, prefix + "limit")
    features = op("Gather", "features", FEATURES, prefix + "indices", axis=1)
    if "projection" in values:
        features = op("MatMul", "projected", features, prefix + "projection")
    difference = op("Sub", "difference", features, prefix + "anchors")
    scaled = op("Mul", "scaled", difference, prefix + "scale")
    squared = op("Mul", "squared", scaled, scaled)
    distances = op("ReduceMean", "distances", squared, prefix + "cols", keepdims=1)
    nearest = op("ReduceMin", "nearest", distances, prefix + "rows", keepdims=1)
    local = op("LessOrEqual", "local", nearest, prefix + "radius2")
    floor_passes = op("Not", "passes_floor", "head_refit_veto_applies")
    reviewable = op("And", "reviewable", EXTERIOR + "eligible_2", floor_passes)
    raw_margin = op("GreaterOrEqual", "raw_margin", EXTERIOR + "margin", prefix + "raw_floor")
    prior = op("And", "prior", reviewable, raw_margin)
    # The two validated graphs use different input order for this commutative node.
    bounds = (evidence, local) if identity == COMPATIBILITY_SOURCE else (local, evidence)
    bounded = op("And", "bounded", *bounds)
    accepted = op("And", "accepted", prior, bounded)
    op("Or", "joined", previous, accepted, output=GATE)
    for offset, node in enumerate(extra, start=1):
        nodes.insert(site + offset, node)
    onnx.checker.check_model(model, full_check=True)
    return model


def write_reference(source, fit, output, trained_at=None):
    bundle = json.loads(source.read_bytes())
    active_bytes = base64.b64decode(bundle["onnx_base64"], validate=True)
    if sha256(active_bytes).hexdigest() != bundle["onnx_sha256"]:
        raise ValueError("The active ONNX bytes differ from their stored checksum.")
    graph = export_graph(onnx.load_from_string(active_bytes), fit)
    raw = graph.SerializeToString()
    checksum = sha256(raw).hexdigest()
    stamp = trained_at or datetime.now(timezone.utc)
    family = "garage-exterior-compat" if bundle["onnx_sha256"] == COMPATIBILITY_SOURCE else "garage-exterior-events"
    bundle.update(onnx_base64=base64.b64encode(raw).decode("ascii"), onnx_sha256=checksum,
                  trained_at=stamp.isoformat(),
                  model_id=f"{family}-{stamp:%Y%m%dT%H%M%SZ}-{checksum[:12]}")
    with output.open("x", encoding="utf-8") as stream:
        json.dump(bundle, stream, indent=2, allow_nan=False)
    return bundle["model_id"]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--active", required=True, type=Path, help="Supported active ONNX reference bundle")
    parser.add_argument("--fit", required=True, type=Path, help="Frozen fitted NPZ")
    parser.add_argument("--output", required=True, type=Path, help="New reference bundle")
    args = parser.parse_args()
    with np.load(args.fit, allow_pickle=False) as fit:
        print(write_reference(args.active, fit, args.output))


if __name__ == "__main__":
    main()
