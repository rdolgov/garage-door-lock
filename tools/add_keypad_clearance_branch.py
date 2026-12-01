"""Export the fitted exterior-keypad correction on the stationary-floor scene model.

The fitted NPZ contains the linear score, feature indices and scales, reference
centers, appearance radius, score cutoff and minimum underlying clearance
margin. The additional evidence feeds the existing clearance amendment before
the final paired obstruction veto. The encoder and both logit outputs are reused.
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


FEATURES = '/Reshape_output_0'
FEATURE_COUNT = 23040
EXTERIOR = 'paired_exterior_20261130_'
KEYPAD = 'keypad_twilight_'
OUTPUTS = ('logits', 'baseline_logits')


def export_graph(graph, fit):
    """Add the fitted evidence to an unmodified, guarded stationary-floor graph."""
    def floats(key):
        value = np.asarray(fit[key])
        if value.dtype.kind not in 'iuf':
            raise ValueError(f'{key} must contain real numbers.')
        value = value.astype(np.float32, copy=False)
        if not np.isfinite(value).all():
            raise ValueError(f'{key} contains non-finite or out-of-range values.')
        return value

    indices = np.asarray(fit['idx'])
    if (indices.ndim != 1 or not indices.size or indices.dtype.kind not in 'iu'
            or indices.min() < 0 or indices.max() >= FEATURE_COUNT
            or np.unique(indices).size != indices.size):
        raise ValueError('Expected unique integer indices into the encoder feature vector.')
    weights = floats('weight')
    scales = floats('scale')
    centers = floats('centers')
    if (weights.shape != (FEATURE_COUNT,) or scales.shape != indices.shape
            or np.any(scales <= 0) or centers.ndim != 2 or not len(centers)
            or centers.shape[1] != indices.size):
        raise ValueError('Expected a full score vector and one scale per reference feature.')
    for key in ('bias', 'cutoff', 'radius', 'floor'):
        if floats(key).shape != ():
            raise ValueError(f'{key} must be a finite scalar.')
    # Square at the fitted precision and round once when exporting the initializer.
    radius = float(fit['radius'])
    if not 0 < radius < float(np.sqrt(np.finfo(np.float32).max)) or np.float32(radius**2) == 0:
        raise ValueError('The squared radius must be positive and representable in FP32.')

    model = onnx.load_from_string(graph.SerializeToString())
    nodes = model.graph.node
    outputs = {name: node for node in nodes for name in node.output}
    names = set(outputs) | {value.name for value in model.graph.initializer}
    gate = EXTERIOR + 'eligible_5'
    original = gate + '_original'
    if (FEATURES not in outputs or original in names or any(name.startswith(KEYPAD) for name in names)
            or tuple(value.name for value in model.graph.output) != OUTPUTS):
        raise ValueError('Expected a guarded scene graph without an existing keypad branch.')

    def require(name, kind, *inputs):
        node = outputs.get(name)
        if node is None or node.op_type != kind or list(node.output) != [name] or list(node.input) != list(inputs):
            raise ValueError(f'Unsupported guard topology at {name}.')

    require(EXTERIOR + 'eligible_0', 'And', EXTERIOR + 'open_gate', EXTERIOR + 'base_blocked')
    require(EXTERIOR + 'eligible_1', 'And', EXTERIOR + 'eligible_0', EXTERIOR + 'prior_blocked')
    require(EXTERIOR + 'no_veto', 'Not', EXTERIOR + 'veto_15')
    require(EXTERIOR + 'eligible_2', 'And', EXTERIOR + 'eligible_1', EXTERIOR + 'no_veto')
    require(EXTERIOR + 'margin', 'Sub', EXTERIOR + 'clear', EXTERIOR + 'blocked')
    require(EXTERIOR + 'floor_only', 'And', 'head_refit_veto_applies', EXTERIOR + 'pre_floor_clear')
    require(EXTERIOR + 'local', 'Or', 'daylight_empty_floor_eligible', EXTERIOR + 'local_original')
    require(gate, 'And', EXTERIOR + 'eligible_4', EXTERIOR + 'local')
    require('paired_obstruction_previous_logits', 'Where', gate, EXTERIOR + 'amendment', EXTERIOR + 'previous')
    if sum(gate in node.input for node in nodes) != 1:
        raise ValueError('Another branch consumes the exterior clearance gate.')
    require('paired_obstruction_veto_2', 'And', 'paired_obstruction_veto_1', 'paired_obstruction_local')
    for output in OUTPUTS:
        require(output, 'Where', 'paired_obstruction_veto_2', 'paired_obstruction_warning',
                'paired_obstruction_previous_' + output)

    position = next(index for index, node in enumerate(nodes) if gate in node.output)
    nodes[position].name = nodes[position].output[0] = original
    extra = []

    def constant(name, value, dtype=np.float32):
        name = KEYPAD + name
        model.graph.initializer.append(numpy_helper.from_array(np.asarray(value, dtype=dtype), name))
        return name

    def op(kind, name, *inputs, output=None, **attributes):
        name = output or KEYPAD + name
        extra.append(helper.make_node(kind, list(inputs), [name], name=name, **attributes))
        return name

    score = op('Gemm', 'score', FEATURES, constant('weights', weights[None]),
               constant('b', [float(fit['bias'])]), transB=1)
    evidence = op('GreaterOrEqual', 'evidence', score, constant('limit', fit['cutoff']))
    selected = op('Gather', 'features', FEATURES, constant('indices', indices, np.int64), axis=1)
    residual = op('Sub', 'delta', selected, constant('anchors', centers))
    scaled = op('Mul', 'scaled', residual, constant('scale', scales))
    squared = op('Mul', 'sq', scaled, scaled)
    distances = op('ReduceMean', 'distances', squared, constant('cols', [1], np.int64), keepdims=1)
    nearest = op('ReduceMin', 'nearest', distances, constant('rows', [0], np.int64), keepdims=1)
    nearby = op('LessOrEqual', 'local', nearest, constant('radius2', radius**2))
    enough_margin = op('GreaterOrEqual', 'raw', EXTERIOR + 'margin', constant('raw_floor', fit['floor']))
    raw_or_floor = op('Or', 'raw_or_floor', enough_margin, EXTERIOR + 'floor_only')
    reviewable = op('And', 'reviewable', raw_or_floor, EXTERIOR + 'eligible_2')
    matched = op('And', 'matches', reviewable, nearby)
    accepted = op('And', 'accepted', matched, evidence)
    op('Or', 'result', original, accepted, output=gate)
    for offset, node in enumerate(extra, start=1):
        nodes.insert(position + offset, node)
    onnx.checker.check_model(model, full_check=True)
    return model


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--active', required=True, type=Path, help='Active stationary-floor ONNX reference bundle')
    parser.add_argument('--fit', required=True, type=Path, help='Frozen keypad-head parameters, in NPZ format')
    parser.add_argument('--output', required=True, type=Path, help='New reference JSON bundle')
    args = parser.parse_args()
    bundle = json.loads(args.active.read_bytes())
    previous = base64.b64decode(bundle['onnx_base64'], validate=True)
    if sha256(previous).hexdigest() != bundle['onnx_sha256']:
        raise ValueError('Reference scene graph checksum differs from its recorded value.')
    with np.load(args.fit, allow_pickle=False) as fitted:
        graph = export_graph(onnx.load_from_string(previous), fitted)
    raw = graph.SerializeToString()
    digest = sha256(raw).hexdigest()
    now = datetime.now(timezone.utc)
    bundle.update(onnx_sha256=digest, onnx_base64=base64.b64encode(raw).decode('ascii'),
                  trained_at=now.isoformat(), model_id=f'garage-keypad-{now:%Y%m%dT%H%M%SZ}-{digest[:12]}')
    with args.output.open('x', encoding='utf-8') as stream:
        json.dump(bundle, stream, separators=(',', ':'), allow_nan=False)
    print(bundle['model_id'])


if __name__ == '__main__':
    main()
