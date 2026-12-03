"""Export an additional matching scope for the existing floor-only correction."""
import argparse
import base64
from datetime import datetime, timezone
from hashlib import sha256
import json
from pathlib import Path

import numpy as np
import onnx
from onnx import helper, numpy_helper


ACTIVE = '2f0caa90ef1e76a4346827b3eddbcf78bbe1df1b8b73cdb7efac34fd91416b04'
OLD = 'paired_exterior_20261130_'
PREFIX = 'rear_lamp_floor_'
FEATURES = '/Reshape_output_0'


def stabilize_driveway_loss(graph):
    # The LiteRT conversion of Softplus can emit log(1 + exp(x)). A large
    # driveway score then overflows even when that correction is inactive.
    # Use the same function in a form whose exponential is always bounded.
    name = 'nov28_driveway_blocked_loss'
    index, = (i for i, node in enumerate(graph.graph.node) if name in node.output)
    node = graph.graph.node[index]
    if node.op_type != 'Softplus' or list(node.input) != ['nov28_driveway_boosted']:
        raise ValueError('Unexpected driveway probability calculation.')
    zero, one = name + '_zero', name + '_one'
    for key, value in ((zero, 0), (one, 1)):
        graph.graph.initializer.append(numpy_helper.from_array(np.float32(value), key))
    source = node.input[0]
    nodes = []

    def op(kind, suffix, *inputs):
        key = name + suffix
        nodes.append(helper.make_node(kind, inputs, [key], name=key))
        return key

    cap = op('Max', '_cap', source, zero)
    absolute = op('Abs', '_abs', source)
    exponent = op('Exp', '_safe_exp', op('Neg', '_negative', absolute))
    tail = op('Log', '_tail', op('Add', '_sum', exponent, one))
    op('Add', '', cap, tail)
    del graph.graph.node[index]
    for offset, entry in enumerate(nodes):
        graph.graph.node.insert(index + offset, entry)


def export_graph(source, fit):
    raw = source.SerializeToString()
    if sha256(raw).hexdigest() != ACTIVE:
        raise ValueError('Expected the verified active reference graph.')
    indices, centers, scales = (np.asarray(fit[key]) for key in ('indices', 'centers', 'scales'))
    radius = float(np.asarray(fit['radius']).item())
    if (indices.ndim != 1 or not indices.size or indices.dtype.kind not in 'iu'
            or indices.min() < 0 or indices.max() >= 23040 or len(np.unique(indices)) != len(indices)
            or centers.ndim != 2 or not len(centers) or centers.shape[1:] != indices.shape
            or scales.shape != indices.shape or not np.isfinite(centers).all()
            or not np.isfinite(scales).all() or np.any(scales <= 0) or not 0 < radius < 100):
        raise ValueError('Invalid learned floor scope.')
    graph = onnx.load_from_string(raw)
    stabilize_driveway_loss(graph)
    existing = {node.name: node for node in graph.graph.node}
    gate = existing[OLD + 'eligible_5_original']
    if (list(gate.input) != [OLD + 'eligible_4', OLD + 'local']
            or list(existing[OLD + 'floor_only'].input) != ['head_refit_veto_applies', OLD + 'pre_floor_clear']
            or any(list(existing[name].input) != ['paired_obstruction_veto_2', 'paired_obstruction_warning',
                                                  'paired_obstruction_previous_' + name]
                   for name in ('logits', 'baseline_logits'))):
        raise ValueError('Expected existing floor eligibility and the final independent veto.')
    additions = []

    def constant(name, values, dtype=np.float32):
        key = PREFIX + name
        graph.graph.initializer.append(numpy_helper.from_array(np.asarray(values, dtype=dtype), key))
        return key

    def op(kind, name, *inputs, **attributes):
        key = PREFIX + name
        additions.append(helper.make_node(kind, inputs, [key], name=key, **attributes))
        return key

    coords = op('Gather', 'features', FEATURES, constant('indices', indices, np.int64), axis=1)
    difference = op('Sub', 'difference', coords, constant('anchors', centers))
    scaled = op('Mul', 'scaled', difference, constant('scale', scales))
    squared = op('Mul', 'squared', scaled, scaled)
    distances = op('ReduceMean', 'distances', squared, constant('columns', [1], np.int64), keepdims=1)
    nearest = op('ReduceMin', 'nearest', distances, constant('rows', [0], np.int64), keepdims=1)
    local = op('LessOrEqual', 'local', nearest, constant('radius_squared', radius**2))
    scope = op('And', 'floor_match', OLD + 'floor_only', local)
    gate.input[1] = op('Or', 'permitted_scope', OLD + 'local', scope)
    site = next(i for i, node in enumerate(graph.graph.node) if node.name == gate.name)
    for offset, node in enumerate(additions):
        graph.graph.node.insert(site + offset, node)
    onnx.checker.check_model(graph, full_check=True)
    return graph


def package(bundle, graph, fit, trained_at=None):
    raw = export_graph(graph, fit).SerializeToString()
    checksum = sha256(raw).hexdigest()
    stamp = trained_at or datetime.now(timezone.utc)
    return dict(bundle, onnx_base64=base64.b64encode(raw).decode(), onnx_sha256=checksum,
                trained_at=stamp.isoformat(), model_id=f'garage-lamp-floor-{stamp:%Y%m%dT%H%M%SZ}-{checksum[:12]}')


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument('--active', required=True, type=Path)
    cli.add_argument('--fit', required=True, type=Path)
    cli.add_argument('--output', required=True, type=Path)
    args = cli.parse_args()
    bundle = json.loads(args.active.read_bytes())
    raw = base64.b64decode(bundle['onnx_base64'], validate=True)
    if sha256(raw).hexdigest() != bundle['onnx_sha256']:
        raise ValueError('Reference checksum differs from the bundle.')
    with np.load(args.fit, allow_pickle=False) as fit:
        output = package(bundle, onnx.load_from_string(raw), fit)
    with args.output.open('x', encoding='utf-8') as stream:
        json.dump(output, stream, indent=2, allow_nan=False)


if __name__ == '__main__':
    main()
