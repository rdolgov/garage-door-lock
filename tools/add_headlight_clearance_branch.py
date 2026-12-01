"""Export the fitted exterior-clearance branch for the headlight recording.

Both fitted variants reuse the deployed encoder and obstruction vetoes. The
diagonal variant compares selected features directly. When the NPZ includes
a projection, the appearance distance is evaluated in its learned coordinates.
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


SOURCE = 'a5edf29a25d72550a29112c6ad6cd2c9d4cdc87ddaacc40370e3132da1e959be'
EXISTING = 'keypad_exterior_3_'
HEADLIGHTS = 'keypad_headlights_'
GATE = 'paired_exterior_20261130_eligible_5'


def initializers(fit):
    def finite(key):
        raw = np.asarray(fit[key])
        if raw.dtype.kind not in 'iuf':
            raise ValueError(f'Expected real values in {key}.')
        value = raw.astype(np.float32, copy=False)
        if not np.isfinite(value).all():
            raise ValueError(f'{key} contains non-finite or out-of-range values.')
        return value

    indices = np.asarray(fit['idx'])
    if (indices.ndim != 1 or not indices.size or indices.dtype.kind not in 'iu'
            or indices.min() < 0 or indices.max() >= 23040 or np.unique(indices).size != indices.size):
        raise ValueError('Expected unique integer indices into the 23,040 encoder features.')
    for key in ('bias', 'cutoff', 'radius', 'floor'):
        if finite(key).shape != ():
            raise ValueError(f'Expected a finite scalar in {key}.')
    weights = finite('weight')
    if weights.shape != (23040,):
        raise ValueError('The clearance score requires 23,040 weights.')
    radius = float(fit['radius'])
    if not 0 < radius < float(np.sqrt(np.finfo(np.float32).max)) or np.float32(radius**2) == 0:
        raise ValueError('Squared appearance radius must be positive and representable in FP32.')
    values = dict(weights=weights[None], b=finite('bias').reshape(1), limit=finite('cutoff'),
                  indices=indices.astype(np.int64))
    dimension = len(indices)
    if 'projection' in fit:
        projection = finite('projection')
        if (projection.ndim != 2 or projection.shape[0] != dimension
                or not 0 < projection.shape[1] <= dimension or not np.any(projection, axis=0).all()):
            raise ValueError('Expected one nonempty projection from the selected encoder features.')
        dimension = projection.shape[1]
        values['projection'] = projection
    centers, scale = finite('centers'), finite('scale')
    if (centers.ndim != 2 or not len(centers) or centers.shape[1] != dimension
            or scale.shape != (dimension,) or np.any(scale <= 0)):
        raise ValueError('Appearance centers and positive scales must match the distance coordinates.')
    values.update(anchors=centers, scale=scale, cols=np.array([1], dtype=np.int64),
                  rows=np.array([0], dtype=np.int64), radius2=np.asarray(radius**2, dtype=np.float32),
                  raw_floor=finite('floor'))
    return values


def export_graph(graph, fit):
    """Add fitted evidence before the exact deployed obstruction decision."""
    nodes = {node.name: node for node in graph.graph.node}

    def require(name, kind, *inputs):
        node = nodes.get(name)
        if (node is None or node.op_type != kind or list(node.input) != list(inputs)
                or list(node.output) != [name]):
            raise ValueError(f'Unsupported guard topology at {name}.')

    before, earlier = GATE + '_through_third', GATE + '_through_second'
    require(earlier, 'Or', GATE + '_first_twilight', 'keypad_after_dark_accepted')
    require(GATE, 'Or', earlier, EXISTING + 'accepted')
    require(EXISTING + 'accepted', 'And', EXISTING + 'matches', EXISTING + 'evidence')
    require(EXISTING + 'reviewable', 'And', EXISTING + 'raw_or_floor', 'paired_exterior_20261130_eligible_2')
    require('paired_exterior_20261130_eligible_2', 'And', 'paired_exterior_20261130_eligible_1',
            'paired_exterior_20261130_no_veto')
    require('paired_exterior_20261130_floor_only', 'And', 'head_refit_veto_applies',
            'paired_exterior_20261130_pre_floor_clear')
    require('paired_obstruction_previous_logits', 'Where', GATE, 'paired_exterior_20261130_amendment',
            'paired_exterior_20261130_previous')
    require('paired_obstruction_veto_2', 'And', 'paired_obstruction_veto_1', 'paired_obstruction_local')
    for output in ('logits', 'baseline_logits'):
        require(output, 'Where', 'paired_obstruction_veto_2', 'paired_obstruction_warning',
                'paired_obstruction_previous_' + output)
    if sha256(graph.SerializeToString()).hexdigest() != SOURCE:
        raise ValueError('Expected the exact three-event exterior model.')

    def rename(name):
        if name == earlier:
            return before
        return HEADLIGHTS + name[len(EXISTING):] if name.startswith(EXISTING) else name

    model = onnx.load_from_string(graph.SerializeToString())
    parameters = initializers(fit)
    for suffix, value in parameters.items():
        model.graph.initializer.append(numpy_helper.from_array(value, HEADLIGHTS + suffix))
    site = next(i for i, n in enumerate(model.graph.node) if n.name == GATE)
    model.graph.node[site].name = model.graph.node[site].output[0] = before
    extra = []
    for node in graph.graph.node:
        if not node.name.startswith(EXISTING) and node.name != GATE:
            continue
        copy = onnx.NodeProto()
        copy.CopyFrom(node)
        copy.name = rename(node.name)
        copy.input[:] = [rename(name) for name in node.input]
        copy.output[:] = [rename(name) for name in node.output]
        if node.name == EXISTING + 'delta' and 'projection' in parameters:
            projected = HEADLIGHTS + 'projected'
            extra.append(helper.make_node('MatMul', [HEADLIGHTS + 'features', HEADLIGHTS + 'projection'],
                                          [projected], name=projected))
            copy.input[0] = projected
        extra.append(copy)
    for offset, node in enumerate(extra, start=1):
        model.graph.node.insert(site + offset, node)
    onnx.checker.check_model(model, full_check=True)
    return model


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--active', required=True, type=Path, help='Previous active ONNX reference bundle')
    parser.add_argument('--fit', required=True, type=Path, help='Frozen projected or diagonal fitting NPZ')
    parser.add_argument('--output', required=True, type=Path, help='New reference JSON bundle')
    args = parser.parse_args()
    bundle = json.loads(args.active.read_bytes())
    previous = base64.b64decode(bundle['onnx_base64'], validate=True)
    if sha256(previous).hexdigest() != bundle['onnx_sha256']:
        raise ValueError('The input ONNX bytes failed their checksum.')
    with np.load(args.fit, allow_pickle=False) as fit:
        graph = export_graph(onnx.load_from_string(previous), fit)
    raw = graph.SerializeToString()
    checksum = sha256(raw).hexdigest()
    now = datetime.now(timezone.utc)
    bundle.update(onnx_sha256=checksum, onnx_base64=base64.b64encode(raw).decode('ascii'),
                  model_id=f'garage-exterior-headlights-{now:%Y%m%dT%H%M%SZ}-{checksum[:12]}',
                  trained_at=now.isoformat())
    with args.output.open('x', encoding='utf-8') as stream:
        json.dump(bundle, stream, separators=(',', ':'), allow_nan=False)
    print(bundle['model_id'])


if __name__ == '__main__':
    main()
