"""Append the fitted two-event keypad evidence to the verified first keypad release.

The input NPZ holds learned MobileNet feature weights, reference centers, scales
and decision thresholds. Both keypad branches share the original opening and
obstruction preconditions. The final obstruction veto still consumes their result.
"""

import argparse
import base64
from datetime import datetime, timezone
from hashlib import sha256
import json
from pathlib import Path

import numpy as np
import onnx
from onnx import numpy_helper


SOURCE = '4d30c4b3c0dfaba8f5d2042bf9a04c7bd581baea51a3f3a6364d0a094e98dd21'
FIRST = 'keypad_twilight_'
REPEAT = 'keypad_after_dark_'
GATE = 'paired_exterior_20261130_eligible_5'


def initializers(fit):
    def finite(key):
        item = np.asarray(fit[key])
        if item.dtype.kind not in 'iuf':
            raise ValueError(f'Expected a real number or array in {key}.')
        converted = item.astype(np.float32, copy=False)
        if not np.isfinite(converted).all():
            raise ValueError(f'{key} must be finite and representable in FP32.')
        return converted

    indices = np.asarray(fit['idx'])
    if (indices.ndim != 1 or not indices.size or indices.dtype.kind not in 'iu'
            or indices.min() < 0 or indices.max() >= 23040 or np.unique(indices).size != indices.size):
        raise ValueError('Expected unique integer indices into the 23,040 image features.')
    weights, centers, scales = (finite(key) for key in ('weight', 'centers', 'scale'))
    if (weights.shape != (23040,) or centers.ndim != 2 or not len(centers)
            or centers.shape[1] != indices.size or scales.shape != indices.shape or np.any(scales <= 0)):
        raise ValueError('Incompatible keypad score, appearance centers or scales.')
    for key in ('bias', 'cutoff', 'floor', 'radius'):
        if finite(key).shape != ():
            raise ValueError(f'Expected a scalar in {key}.')
    radius = float(fit['radius'])
    if not 0 < radius < float(np.sqrt(np.finfo(np.float32).max)) or np.float32(radius**2) == 0:
        raise ValueError('Squared appearance radius must be positive and representable in FP32.')
    return {
        'weights': weights[None], 'b': finite('bias').reshape(1), 'limit': finite('cutoff'),
        'indices': indices.astype(np.int64), 'anchors': centers, 'scale': scales,
        'cols': np.asarray([1], dtype=np.int64), 'rows': np.asarray([0], dtype=np.int64),
        'radius2': np.asarray(radius**2, dtype=np.float32), 'raw_floor': finite('floor'),
    }


def export_graph(graph, fit):
    """Duplicate the verified branch layout with independent frozen parameters."""
    nodes = {node.name: node for node in graph.graph.node}

    def require(name, op, *inputs):
        n = nodes.get(name)
        if n is None or n.op_type != op or list(n.input) != list(inputs) or list(n.output) != [name]:
            raise ValueError(f'Unsupported guard topology at {name}.')

    require(GATE, 'Or', GATE + '_original', FIRST + 'accepted')
    require(FIRST + 'accepted', 'And', FIRST + 'matches', FIRST + 'evidence')
    require(FIRST + 'matches', 'And', FIRST + 'reviewable', FIRST + 'local')
    require(FIRST + 'reviewable', 'And', FIRST + 'raw_or_floor', 'paired_exterior_20261130_eligible_2')
    require('paired_obstruction_previous_logits', 'Where', GATE, 'paired_exterior_20261130_amendment',
            'paired_exterior_20261130_previous')
    require('paired_obstruction_veto_2', 'And', 'paired_obstruction_veto_1', 'paired_obstruction_local')
    for output in ('logits', 'baseline_logits'):
        require(output, 'Where', 'paired_obstruction_veto_2', 'paired_obstruction_warning',
                'paired_obstruction_previous_' + output)
    if sha256(graph.SerializeToString()).hexdigest() != SOURCE:
        raise ValueError('Expected the exact deployed first-keypad ONNX graph.')

    model = onnx.load_from_string(graph.SerializeToString())
    parameters = initializers(fit)
    for suffix, value in parameters.items():
        model.graph.initializer.append(numpy_helper.from_array(value, REPEAT + suffix))

    def rename(name):
        if name == GATE + '_original':
            return GATE + '_first_twilight'
        if name.startswith(FIRST):
            return REPEAT + name[len(FIRST):]
        return name

    site = next(i for i, node in enumerate(model.graph.node) if node.name == GATE)
    model.graph.node[site].name = model.graph.node[site].output[0] = rename(GATE + '_original')
    template = [node for node in graph.graph.node if node.name.startswith(FIRST) or node.name == GATE]
    for offset, node in enumerate(template, start=1):
        copied = onnx.NodeProto()
        copied.CopyFrom(node)
        copied.name = rename(node.name)
        copied.input[:] = [rename(name) for name in node.input]
        copied.output[:] = [rename(name) for name in node.output]
        model.graph.node.insert(site + offset, copied)
    onnx.checker.check_model(model, full_check=True)
    return model


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--active', required=True, type=Path, help='First keypad ONNX reference JSON')
    parser.add_argument('--fit', required=True, type=Path, help='Two-event fitted NPZ')
    parser.add_argument('--output', required=True, type=Path, help='New reference JSON bundle')
    args = parser.parse_args()
    bundle = json.loads(args.active.read_bytes())
    old = base64.b64decode(bundle['onnx_base64'], validate=True)
    if sha256(old).hexdigest() != bundle['onnx_sha256']:
        raise ValueError('The input ONNX bytes failed their checksum.')
    with np.load(args.fit, allow_pickle=False) as fitted:
        graph = export_graph(onnx.load_from_string(old), fitted)
    raw = graph.SerializeToString()
    checksum = sha256(raw).hexdigest()
    now = datetime.now(timezone.utc)
    bundle.update(onnx_sha256=checksum, onnx_base64=base64.b64encode(raw).decode('ascii'),
                  model_id=f'garage-keypad-repeat-{now:%Y%m%dT%H%M%SZ}-{checksum[:12]}',
                  trained_at=now.isoformat())
    with args.output.open('x', encoding='utf-8') as stream:
        json.dump(bundle, stream, separators=(',', ':'), allow_nan=False)
    print(bundle['model_id'])


if __name__ == '__main__':
    main()
