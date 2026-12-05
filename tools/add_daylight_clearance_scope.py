"""Export a bounded correction using features from visually matched daylight scenes."""
import argparse
import base64
from datetime import datetime, timezone
from hashlib import sha256
import json
from pathlib import Path

import numpy as np
import onnx
from onnx import helper, numpy_helper


SOURCE = 'd6839c1d87a77c4fa8da1072beb5a199cc1d86cf2935dd4393d86fb2908f2160'
FEATURES = '/Reshape_output_0'
GATE = 'paired_exterior_20261130_eligible_5'
PREFIX = 'daylight_20261205_'


def export_graph(raw, fit):
    if sha256(raw).hexdigest() != SOURCE:
        raise ValueError('Expected the verified spatial-clearance model.')
    model = onnx.load_from_string(raw)
    nodes = model.graph.node
    by_name = {node.name: node for node in nodes}
    gate = by_name[GATE]
    if gate.op_type != 'Or' or tuple(gate.input) != (GATE + '_before_spatial_heads', 'spatial_clearance_accepted'):
        raise ValueError('The clearance gate changed.')
    for output in ('logits', 'baseline_logits'):
        if by_name[output].input[0] != 'spatial_clearance_borderline_combined_veto':
            raise ValueError('The final obstruction veto must remain last.')

    indices = np.asarray(fit['indices'])
    if (indices.ndim != 1 or not 0 < len(indices) <= 256 or indices.dtype.kind not in 'iu'
            or indices.min() < 0 or indices.max() >= 23040 or len(np.unique(indices)) != len(indices)):
        raise ValueError('Expected unique encoder feature indices.')
    dimension = len(indices)
    anchors = np.asarray(fit['anchors'])
    if anchors.ndim != 2 or anchors.shape[1] != dimension or not 1 <= len(anchors) <= 32:
        raise ValueError('Expected a bounded number of appearance anchors.')
    if not 0 < float(fit['radius']) < 6 or np.any(np.asarray(fit['scale']) <= 0):
        raise ValueError('Invalid appearance radius or scale.')
    additions = []

    def const(suffix, value, dtype, shape):
        array = np.asarray(value, dtype=dtype)
        if array.shape != shape or not np.isfinite(array).all():
            raise ValueError(f'Invalid fitted values for {suffix}.')
        key = PREFIX + suffix
        model.graph.initializer.append(numpy_helper.from_array(array, key))
        return key

    def op(kind, suffix, *inputs, **attrs):
        key = PREFIX + suffix
        additions.append(helper.make_node(kind, inputs, [key], name=key, **attrs))
        return key

    features = op('Gather', 'features', FEATURES, const('indices', indices, np.int64, indices.shape), axis=1)
    score = op('Gemm', 'score', features, const('weights', fit['weight'], np.float32, (1, dimension)),
               const('bias', fit['bias'], np.float32, (1,)), transB=1)
    evidence = op('GreaterOrEqual', 'clear_evidence', score, const('minimum_score', fit['limit'], np.float32, ()))
    delta = op('Sub', 'difference', features, const('anchors', anchors, np.float32, anchors.shape))
    scaled = op('Mul', 'scales', delta, const('scale', fit['scale'], np.float32, (dimension,)))
    squares = op('Mul', 'square', scaled, scaled)
    by_anchor = op('ReduceMean', 'by_anchor', squares, const('columns', [1], np.int64, (1,)), keepdims=1)
    nearest = op('ReduceMin', 'nearest', by_anchor, const('rows', [0], np.int64, (1,)), keepdims=1)
    matches = op('LessOrEqual', 'local', nearest, const('radius2', float(fit['radius'])**2, np.float32, ()))
    learned = op('And', 'scored_match', matches, evidence)
    reviewable = op('And', 'reviewable', 'paired_exterior_20261130_eligible_2',
                    op('Not', 'no_floor_veto', 'head_refit_veto_applies'))
    accepted = op('And', 'accepted', reviewable, learned)
    site = next(i for i, node in enumerate(nodes) if node.name == GATE)
    original = GATE + '_before_daylight'
    gate.name = gate.output[0] = original
    for index, node in enumerate(additions, start=site + 1):
        nodes.insert(index, node)
    nodes.insert(site + 1 + len(additions), helper.make_node('Or', [original, accepted], [GATE], name=GATE))
    onnx.checker.check_model(model, full_check=True)
    return model


def write_reference(source, fit, output):
    bundle = json.loads(source.read_bytes())
    raw = base64.b64decode(bundle['onnx_base64'], validate=True)
    if sha256(raw).hexdigest() != bundle['onnx_sha256']:
        raise ValueError('Source bundle fingerprint differs.')
    compiled = export_graph(raw, fit).SerializeToString()
    fingerprint = sha256(compiled).hexdigest()
    stamp = datetime.now(timezone.utc)
    model_id = f'garage-daylight-clearance-{stamp:%Y%m%dT%H%M%SZ}-{fingerprint[:12]}'
    bundle.update(onnx_base64=base64.b64encode(compiled).decode(), onnx_sha256=fingerprint,
                  model_id=model_id, trained_at=stamp.isoformat())
    with output.open('x', encoding='utf-8') as file:
        json.dump(bundle, file, indent=2, allow_nan=False)
    return model_id


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument('reference', type=Path)
    cli.add_argument('parameters', type=Path)
    cli.add_argument('output', type=Path)
    args = cli.parse_args()
    with np.load(args.parameters, allow_pickle=False) as parameters:
        print(write_reference(args.reference, parameters, args.output))


if __name__ == '__main__':
    main()
