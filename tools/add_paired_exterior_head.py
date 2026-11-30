"""Append a fitted exterior-clearance correction to a guarded scene model."""

import argparse
import base64
from datetime import datetime, timezone
from hashlib import sha256
import json
from pathlib import Path

import numpy as np
import onnx
from onnx import helper, numpy_helper


PREFIX = 'paired_exterior_'


def export_graph(graph, bundle, fit, feature_tensor, *, namespace=PREFIX, review_floor_veto=False):
    """Change amended logits only, and only when existing obstruction gates permit it."""
    weights = np.asarray(fit['weights'], dtype=np.float32)
    indexes = np.asarray(fit['indices'], dtype=np.int64)
    centers = np.asarray(fit['centers'], dtype=np.float32)
    metric = np.asarray(fit['metric'], dtype=np.float32)
    bias, radius, cutoff, floor = (float(fit[key]) for key in ('bias', 'radius', 'cutoff', 'floor'))
    if (weights.ndim != 1 or indexes.ndim != 1 or not len(indexes)
            or min(indexes) < 0 or max(indexes) >= len(weights) or len(np.unique(indexes)) != len(indexes)
            or metric.shape != indexes.shape or np.any(metric <= 0) or centers.ndim != 2
            or centers.shape[1] != len(indexes) or not len(centers) or radius <= 0
            or not all(np.isfinite(v).all() for v in (weights, metric, centers, [bias, radius, cutoff, floor]))):
        raise ValueError('Invalid fitted clearance parameters.')
    values = {n for node in graph.graph.node for n in node.output}
    if (not namespace or any(c not in 'abcdefghijklmnopqrstuvwxyz0123456789_' for c in namespace)
            or any(name.startswith(namespace) for name in values)
            or any('logits' in n.input for n in graph.graph.node)):
        raise ValueError('Expected an unmodified terminal amended output.')
    protected = sorted(name for name in values if 'obstacle_veto_' in name and name.endswith('_applies'))
    protected.append('head_refit_veto_applies')
    if len(protected) < 2 or not set(protected).issubset(values) or feature_tensor not in values:
        raise ValueError('Expected calibrated obstruction vetoes and the installed feature tensor.')
    if 'paired_obstruction_veto_2' in values:
        raise ValueError('Append exterior clearance before applying the paired obstruction veto.')
    if review_floor_veto and 'head_refit_veto_previous_baseline_logits' not in values:
        raise ValueError('A matched floor review requires the original pre-veto scene scores.')

    previous = namespace + 'previous'
    output, = (node for node in graph.graph.node if list(node.output) == ['logits'])
    output.name = output.output[0] = previous

    def constant(name, value, dtype=np.float32):
        key = namespace + name
        graph.graph.initializer.append(numpy_helper.from_array(np.asarray(value, dtype=dtype), key))
        return key

    def op(operation, name, *inputs, **attributes):
        key = name if name == 'logits' else namespace + name
        graph.graph.node.append(helper.make_node(operation, inputs, [key], name=key, **attributes))
        return key

    def combine(operation, name, inputs):
        result = inputs[0]
        for index, other in enumerate(inputs[1:]):
            result = op(operation, f'{name}_{index}', result, other)
        return result

    def column(logits, index, name):
        return op('Gather', name, logits, constant(name + '_index', [index], np.int64), axis=1)

    axes = constant('columns', [1], np.int64)
    rows = constant('rows', [0], np.int64)
    base = 'baseline_logits'
    closed, clear, blocked = (column(base, i, name) for i, name in enumerate(('closed', 'clear', 'blocked')))
    margin = op('Sub', 'margin', clear, blocked)
    raw_support = op('GreaterOrEqual', 'raw_support', margin, constant('floor', floor))
    base_p = op('Softmax', 'base_probabilities', base, axis=1)
    prior_p = op('Softmax', 'prior_probabilities', previous, axis=1)
    open_gate = op('Less', 'open_gate', column(base_p, 0, 'p_closed'),
                   constant('closed_limit', 1-bundle['thresholds']['open']))
    prior_limit = constant('clear_limit', bundle['thresholds']['clear'])
    base_blocked = op('Less', 'base_blocked', column(base_p, 1, 'p_clear'), prior_limit)
    prior_blocked = op('Less', 'prior_blocked', column(prior_p, 1, 'p_prior_clear'), prior_limit)
    if review_floor_veto:
        floor = protected.pop()
        pre_floor = op('Softmax', 'pre_floor_probabilities', 'head_refit_veto_previous_baseline_logits', axis=1)
        original_clear = op('GreaterOrEqual', 'pre_floor_clear', column(pre_floor, 1, 'pre_floor_clear_score'), prior_limit)
        floor_only = op('And', 'floor_only', floor, original_clear)
        protected.append(op('And', 'unreviewed_floor_veto', floor, op('Not', 'floor_has_clear_evidence', floor_only)))
        raw_support = op('Or', 'raw_or_floor_support', raw_support, floor_only)
    no_veto = op('Not', 'no_veto', combine('Or', 'veto', protected))
    score = op('Gemm', 'learned_score', feature_tensor, constant('weights', weights[None]),
               constant('bias', [bias]), transB=1)
    learned = op('GreaterOrEqual', 'learned_support', score, constant('cutoff', cutoff))
    region = op('Gather', 'scoped_features', feature_tensor, constant('indices', indexes, np.int64), axis=1)
    residual = op('Sub', 'residual', region, constant('centers', centers))
    scaled = op('Mul', 'scaled', residual, constant('metric', metric))
    squared = op('Mul', 'squared', scaled, scaled)
    distances = op('ReduceMean', 'distances', squared, axes, keepdims=1)
    nearest = op('ReduceMin', 'nearest', distances, rows, keepdims=1)
    local = op('LessOrEqual', 'local', nearest, constant('radius_squared', radius**2))
    enabled = combine('And', 'eligible', [open_gate, base_blocked, prior_blocked, no_veto, raw_support, learned, local])
    pair = op('Concat', 'open_pair', clear, blocked, axis=1)
    mass = op('ReduceLogSumExp', 'open_mass', pair, axes, keepdims=1)
    # Preserve Closed and total Open probability. A fixed high Clear log-odds
    # still passes through the unchanged runtime motion and confirmation gates.
    hi = 15.
    clear = op('Sub', 'new_clear', mass, constant('clear_offset', np.logaddexp(0., -hi)))
    blocked = op('Sub', 'new_blocked', mass, constant('blocked_offset', np.logaddexp(0., hi)))
    amendment = op('Concat', 'amendment', closed, clear, blocked, axis=1)
    op('Where', 'logits', enabled, amendment, previous)
    onnx.checker.check_model(graph, full_check=True)
    return graph


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('active', 'fit', 'output'):
        parser.add_argument(name, type=Path)
    parser.add_argument('--feature-tensor', required=True)
    parser.add_argument('--namespace', default=PREFIX, help='Unique tensor prefix for this correction')
    parser.add_argument('--review-floor-veto', action='store_true',
                        help='Allow the new learned and scoped correction to reconsider a previously direct Clear floor veto')
    args = parser.parse_args()
    bundle = json.loads(args.active.read_bytes())
    original = base64.b64decode(bundle['onnx_base64'], validate=True)
    if sha256(original).hexdigest() != bundle['onnx_sha256']:
        raise ValueError('Reference graph checksum mismatch.')
    with np.load(args.fit, allow_pickle=False) as arrays:
        graph = export_graph(onnx.load_from_string(original), bundle, arrays, args.feature_tensor, namespace=args.namespace,
                             review_floor_veto=args.review_floor_veto)
    raw = graph.SerializeToString()
    checksum = sha256(raw).hexdigest()
    stamp = datetime.now(timezone.utc)
    bundle.update(onnx_base64=base64.b64encode(raw).decode(), onnx_sha256=checksum,
                  trained_at=stamp.isoformat(), model_id=f'garage-paired-exterior-{stamp:%Y%m%dT%H%M%SZ}-{checksum[:12]}')
    with args.output.open('x', encoding='utf-8') as file:
        json.dump(bundle, file, separators=(',', ':'), allow_nan=False)
    print(bundle['model_id'])


if __name__ == '__main__':
    main()
