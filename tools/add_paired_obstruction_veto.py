"""Export learned obstruction evidence as a one-way veto of the current Clear decision."""

import argparse
import base64
from datetime import datetime, timezone
from hashlib import sha256
import json
from pathlib import Path

import numpy as np
import onnx
from onnx import helper, numpy_helper


GUARDED = ('logits', 'baseline_logits')
PREFIX = 'paired_obstruction_'


def export_graph(graph, bundle, fit, feature_tensor):
    """Keep both original logit vectors unless local evidence withdraws Clear."""
    weights = np.asarray(fit['weights'], dtype=np.float32)
    indices = np.asarray(fit['indices'], dtype=np.int64)
    metric = np.asarray(fit['metric'], dtype=np.float32)
    centers = np.asarray(fit['centers'], dtype=np.float32)
    bias, radius, cutoff = (float(fit[key]) for key in ('bias', 'radius', 'cutoff'))
    if (weights.ndim != 1 or indices.ndim != 1 or not len(indices)
            or min(indices) < 0 or max(indices) >= len(weights) or len(np.unique(indices)) != len(indices)
            or metric.shape != indices.shape or np.any(metric <= 0) or centers.ndim != 2
            or centers.shape[1] != len(indices) or not len(centers) or radius <= 0
            or not all(np.isfinite(v).all() for v in (weights, metric, centers, [bias, radius, cutoff]))):
        raise ValueError('Invalid learned score or obstruction feature scope.')
    names = {name for node in graph.graph.node for name in node.output}
    if (not {feature_tensor, *GUARDED}.issubset(names)
            or any(name.startswith(PREFIX) for name in names)
            or tuple(output.name for output in graph.graph.output) != GUARDED):
        raise ValueError('Expected an installed scene graph with both guarded outputs.')
    renamed = {name: PREFIX + 'previous_' + name for name in GUARDED}
    for node in graph.graph.node:
        node.name = renamed.get(node.name, node.name)
        for entries in (node.input, node.output):
            entries[:] = [renamed.get(name, name) for name in entries]
    for info in graph.graph.value_info:
        if info.name in renamed:
            info.name = renamed[info.name]

    def constant(name, value, dtype=np.float32):
        key = PREFIX + name
        graph.graph.initializer.append(numpy_helper.from_array(np.asarray(value, dtype=dtype), key))
        return key

    def op(operation, name, *inputs, **attrs):
        key = name if name in GUARDED else PREFIX + name
        graph.graph.node.append(helper.make_node(operation, inputs, [key], name=key, **attrs))
        return key

    def column(logits, index, name):
        return op('Gather', name, logits, constant(name + '_index', [index], np.int64), axis=1)

    def gate_group(operation, name, values):
        result = values[0]
        for index, item in enumerate(values[1:]):
            result = op(operation, f'{name}_{index}', result, item)
        return result

    base = renamed['baseline_logits']
    amended = renamed['logits']
    base_probs = op('Softmax', 'base_probs', base, axis=1)
    amended_probs = op('Softmax', 'amended_probs', amended, axis=1)
    clear_cutoff = constant('clear_cutoff', bundle['thresholds']['clear'])
    direct = op('GreaterOrEqual', 'direct_clear', column(base_probs, 1, 'base_clear'), clear_cutoff)
    corrected = op('GreaterOrEqual', 'amended_clear', column(amended_probs, 1, 'amended_clear_score'), clear_cutoff)
    closed_cutoff = constant('open_cutoff', 1 - bundle['thresholds']['open'])
    opened = op('LessOrEqual', 'base_open', column(base_probs, 0, 'base_closed'), closed_cutoff)
    amended_opened = op('LessOrEqual', 'amended_open', column(amended_probs, 0, 'amended_closed'), closed_cutoff)
    closed, clear, blocked = (column(base, index, name) for index, name in enumerate(('closed', 'clear', 'blocked')))
    base_odds = op('Sub', 'base_odds', clear, blocked)
    amended_odds = op('Sub', 'amended_odds', column(amended, 1, 'adjusted_clear'), column(amended, 2, 'adjusted_blocked'))
    gain = op('Sub', 'gain', amended_odds, base_odds)
    enough_gain = op('GreaterOrEqual', 'enough_gain', gain, constant('minimum_gain', bundle['clearance_minimum_log_odds_shift']))
    prior_clear = op('Or', 'prior_clear', direct, gate_group('And', 'correction_applied', [corrected, amended_opened, enough_gain]))

    score = op('Gemm', 'score', feature_tensor, constant('weights', weights[None]), constant('bias', [bias]), transB=1)
    evidence = op('LessOrEqual', 'evidence', score, constant('cutoff', cutoff))
    subset = op('Gather', 'scene_features', feature_tensor, constant('indices', indices, np.int64), axis=1)
    residual = op('Sub', 'residual', subset, constant('centers', centers))
    scaled = op('Mul', 'scaled', residual, constant('metric', metric))
    squared = op('Mul', 'squared', scaled, scaled)
    axis = constant('columns', [1], np.int64)
    distances = op('ReduceMean', 'distances', squared, axis, keepdims=1)
    nearest = op('ReduceMin', 'nearest', distances, constant('rows', [0], np.int64), keepdims=1)
    local = op('LessOrEqual', 'local', nearest, constant('radius_squared', radius**2))
    veto = gate_group('And', 'veto', [opened, prior_clear, evidence, local])

    open_pair = op('Concat', 'open_pair', clear, blocked, axis=1)
    open_mass = op('ReduceLogSumExp', 'open_mass', open_pair, axis, keepdims=1)
    # Keep the total Open mass and the original Closed logit. Returning the
    # same vectors from both outputs prevents an earlier amendment restoring Clear.
    weak_clear = op('Sub', 'weak_clear', open_mass, constant('clear_offset', 16.))
    blocked_mass = op('Sub', 'strong_blocked', open_mass, constant('blocked_offset', -np.log1p(-np.exp(-16.))))
    warning = op('Concat', 'warning', closed, weak_clear, blocked_mass, axis=1)
    for output in GUARDED:
        op('Where', output, veto, warning, renamed[output])
    onnx.checker.check_model(graph, full_check=True)
    return graph


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for item in ('active', 'fit', 'output'):
        parser.add_argument(item, type=Path)
    parser.add_argument('--feature-tensor', required=True)
    args = parser.parse_args()
    bundle = json.loads(args.active.read_bytes())
    original = base64.b64decode(bundle['onnx_base64'], validate=True)
    if sha256(original).hexdigest() != bundle['onnx_sha256']:
        raise ValueError('Reference scene graph checksum mismatch.')
    with np.load(args.fit, allow_pickle=False) as fitted:
        graph = export_graph(onnx.load_from_string(original), bundle, fitted, args.feature_tensor)
    raw = graph.SerializeToString()
    checksum = sha256(raw).hexdigest()
    stamp = datetime.now(timezone.utc)
    bundle.update(onnx_base64=base64.b64encode(raw).decode(), onnx_sha256=checksum, trained_at=stamp.isoformat(),
                  model_id=f'garage-paired-obstruction-{stamp:%Y%m%dT%H%M%SZ}-{checksum[:12]}')
    with args.output.open('x', encoding='utf-8') as out:
        json.dump(bundle, out, separators=(',', ':'), allow_nan=False)
    print(bundle['model_id'])


if __name__ == '__main__':
    main()
