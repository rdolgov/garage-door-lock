"""Export the fitted daylight empty-bay correction on the protected scene graph.

The additional pattern match uses the same frozen image features. Only a
reviewable opening can use the fitted score and appearance range. Both the
legacy floor veto and the final independent obstruction check retain their
decisions. Either the diagonal or projected fit can be exported.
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


ACTIVE = "4b5da537783cb0a861008dfec387b7c273000a694e17577fcec0abcc2a7d2cab"
BRANCH = "daylight_empty_bay_"
EXTERIOR = "paired_exterior_20261130_"
GATE = EXTERIOR + "eligible_5"
FEATURES = "/Reshape_output_0"


def export_graph(graph, parameters):
    """Place the new empty-bay evidence before the exact active final veto."""
    raw = graph.SerializeToString()
    if sha256(raw).hexdigest() != ACTIVE:
        raise ValueError("Expected the exact protected farther-outside reference graph.")
    model = onnx.load_from_string(raw)
    nodes = model.graph.node
    by_name = {node.name: node for node in nodes}
    if (by_name[GATE].op_type != "Or"
            or list(by_name[GATE].input) != [GATE + "_through_headlights", "keypad_far_pose_accepted"]):
        raise ValueError("The active exterior acceptance sequence changed.")
    for name in ("logits", "baseline_logits"):
        node = by_name[name]
        if (node.op_type != "Where" or list(node.input) != [
            "paired_obstruction_veto_2", "paired_obstruction_warning", "paired_obstruction_previous_" + name
        ]):
            raise ValueError("The independent obstruction check must remain last.")
    values = initializers(parameters)
    for name, value in values.items():
        model.graph.initializer.append(numpy_helper.from_array(value, BRANCH + name))

    site = next(i for i, node in enumerate(nodes) if node.name == GATE)
    previous = GATE + "_through_farther_pose"
    nodes[site].name = nodes[site].output[0] = previous
    extra = []

    def op(kind, suffix, *inputs, output=None, **attrs):
        name = output or BRANCH + suffix
        extra.append(helper.make_node(kind, inputs, [name], name=name, **attrs))
        return name

    score = op("Gemm", "score", FEATURES, BRANCH + "weights", BRANCH + "b", transB=1)
    evidence = op("GreaterOrEqual", "evidence", score, BRANCH + "limit")
    features = op("Gather", "features", FEATURES, BRANCH + "indices", axis=1)
    if "projection" in values:
        features = op("MatMul", "projected", features, BRANCH + "projection")
    residual = op("Sub", "residual", features, BRANCH + "anchors")
    scaled = op("Mul", "scaled", residual, BRANCH + "scale")
    square = op("Mul", "square", scaled, scaled)
    distances = op("ReduceMean", "d", square, BRANCH + "cols", keepdims=1)
    nearest = op("ReduceMin", "nearest", distances, BRANCH + "rows", keepdims=1)
    local = op("LessOrEqual", "local", nearest, BRANCH + "radius2")
    floor = op("Not", "no_floor_veto", "head_refit_veto_applies")
    reviewable = op("And", "reviewable", EXTERIOR + "eligible_2", floor)
    raw_margin = op("GreaterOrEqual", "raw", EXTERIOR + "margin", BRANCH + "raw_floor")
    supported = op("And", "supported", raw_margin, evidence)
    within = op("And", "within", reviewable, local)
    accepted = op("And", "accepted", supported, within)
    op("Or", "joined", previous, accepted, output=GATE)
    for offset, node in enumerate(extra, start=1):
        nodes.insert(site + offset, node)
    onnx.checker.check_model(model, full_check=True)
    return model


def write_reference(source, fit, output, trained_at=None):
    bundle = json.loads(source.read_bytes())
    active_bytes = base64.b64decode(bundle["onnx_base64"], validate=True)
    if sha256(active_bytes).hexdigest() != bundle["onnx_sha256"]:
        raise ValueError("The active reference bytes differ from their stored checksum.")
    graph = export_graph(onnx.load_from_string(active_bytes), fit)
    raw = graph.SerializeToString()
    checksum = sha256(raw).hexdigest()
    stamp = trained_at or datetime.now(timezone.utc)
    bundle.update(onnx_sha256=checksum, onnx_base64=base64.b64encode(raw).decode("ascii"),
                  trained_at=stamp.isoformat(),
                  model_id=f"garage-daylight-empty-bay-{stamp:%Y%m%dT%H%M%SZ}-{checksum[:12]}")
    with output.open("x", encoding="utf-8") as stream:
        json.dump(bundle, stream, indent=2, allow_nan=False)
    return bundle["model_id"]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--active", required=True, type=Path, help="Protected farther-outside reference bundle")
    parser.add_argument("--fit", required=True, type=Path, help="Frozen fitted NPZ")
    parser.add_argument("--output", required=True, type=Path, help="New reference bundle")
    args = parser.parse_args()
    with np.load(args.fit, allow_pickle=False) as fit:
        print(write_reference(args.active, fit, args.output))


if __name__ == "__main__":
    main()
