"""Fit a keyed exterior appearance on frozen MobileNet features and export a guarded ONNX head.

The private fit NPZ contains float32 arrays: originals[N,D], clear_views[P,D],
blocked_views[B,D] and original_margins[N]. D is 23,040. clear_views and
blocked_views include originals and fitting-only lighting derivatives. Margins
are uncorrected Clear minus Blocked logits for the originals. Keep the frozen
source order for bit-reproducible reductions. Run the separate regression,
serialized runtime and device audits before promoting an exported graph.
The lighting-exemplars recipe also takes light_margins[P] in clear_views order.
"""
import argparse
import base64
from hashlib import sha256
import json
from pathlib import Path
import sys

import numpy as np
import onnx
from onnx import helper, numpy_helper

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from tools.train_scene_obstacle_veto import DIMENSIONS, FEATURES


def weighted_distances(vectors, centers, weights):
    nearest = np.full(len(vectors), np.inf, dtype=np.float32)
    for center in centers:
        squared = (vectors - center)**2
        nearest = np.minimum(nearest, np.mean(squared * weights, axis=1))
    return np.sqrt(nearest)


def fit_weighted_scope(originals, clear_views, blocked_views, original_margins, *, recipe='mean-pose',
                       light_margins=None):
    """Fit a local correction from the frozen poses, lighting views and obstruction examples."""
    originals, clear_views, blocked_views = (
        np.asarray(data, dtype=np.float32) for data in (originals, clear_views, blocked_views)
    )
    for vectors in (originals, clear_views, blocked_views):
        if vectors.ndim != 2 or not len(vectors) or vectors.shape[1] != DIMENSIONS or not np.isfinite(vectors).all():
            raise ValueError(f'Expected finite, nonempty arrays with {DIMENSIONS} features per view')
    margins = np.asarray(original_margins, dtype=np.float32)
    if margins.shape != (len(originals),) or not np.isfinite(margins).all():
        raise ValueError('Supply one finite raw Clear-minus-Blocked margin per original')

    clear_mean = clear_views.mean(axis=0)
    between = np.mean((blocked_views - clear_mean)**2, axis=0)
    within = np.mean((clear_views - clear_mean)**2, axis=0)
    separation = np.clip(np.sqrt((between + .75) / (within + .75)), .5, 3.)
    weights = separation / separation.mean()
    weakest_margin = float(margins.min())
    if recipe == 'mean-pose':
        centers = originals.mean(axis=0, keepdims=True)
    elif recipe == 'doorway-exemplars':
        # Four spatial cells per camera crop, in the frozen encoder's output order.
        cells = np.array([.20, .35, 1.25, 1.65, .20, .20, 1.20, 1.35, .45, .55, 1.45, 1.55],
                         dtype=np.float32)
        weights = weights * np.repeat(cells / cells.mean(), DIMENSIONS // len(cells))
        centers = originals
    elif recipe == 'lighting-exemplars':
        lighting = np.asarray(light_margins, dtype=np.float32)
        if lighting.shape != (len(clear_views),) or not np.isfinite(lighting).all():
            raise ValueError('Supply one finite light_margins logit difference per Clear fitting view')
        weakest_margin = float(np.clip(np.percentile(lighting, 5), weakest_margin - 12, weakest_margin))
        centers = originals
    else:
        raise ValueError(f'Unknown appearance fitting recipe {recipe!r}')
    # Match the float32 fit sweep's upper endpoint before serializing radius².
    largest_view = weighted_distances(clear_views, centers, weights).max()
    largest_original = float(weighted_distances(originals, centers, weights).max())
    nearest_obstacle = float(weighted_distances(blocked_views, centers, weights).min())
    radius = float(min(max(largest_view * np.float32(1.045), largest_original + .032), nearest_obstacle * .92))
    if radius <= largest_original + 1e-4:
        raise ValueError('The fit originals cannot be separated at the requested obstacle clearance')
    floor = weakest_margin - 8.
    return {'centers': centers, 'weights': weights, 'radius': radius, 'floor': floor,
            'shift': float(np.ceil(10.5 - floor)), 'negative_clearance': nearest_obstacle}


def export_guarded_graph(bundle, arm, *, namespace, expected_veto_count):
    """Append a local Clear correction, preserving every prior obstacle veto and the Open probability mass."""
    raw = base64.b64decode(bundle['onnx_base64'], validate=True)
    if sha256(raw).hexdigest() != bundle['onnx_sha256']:
        raise ValueError('Reference graph checksum mismatch')
    graph = onnx.load_from_string(raw)
    names = {v.name for v in graph.graph.initializer} | {v for n in graph.graph.node for v in n.output}
    if not namespace or any(c not in 'abcdefghijklmnopqrstuvwxyz0123456789_' for c in namespace) or any(
            n.startswith(namespace) for n in names):
        raise ValueError('Choose an unused lowercase tensor namespace')
    masks = sorted(name for name in names if 'obstacle_veto_' in name and name.endswith('_applies'))
    if expected_veto_count < 1 or len(masks) != expected_veto_count:
        raise ValueError(f'Expected {expected_veto_count} protected obstacle masks, found {len(masks)}')
    centers = np.asarray(arm['centers'], dtype=np.float32)
    weights = np.asarray(arm['weights'], dtype=np.float32)
    if centers.ndim != 2 or not len(centers) or centers.shape[1] != DIMENSIONS or not np.isfinite(centers).all():
        raise ValueError('Invalid scope centers')
    if weights.shape != (DIMENSIONS,) or not np.isfinite(weights).all() or not (weights > 0).all():
        raise ValueError('Invalid per-feature weights')
    if not np.isfinite([arm['radius'], arm['floor'], arm['shift']]).all() or arm['radius'] <= 0 or (
            arm['shift'] < bundle['clearance_minimum_log_odds_shift']):
        raise ValueError('Invalid scope radius or correction strength')
    if any('logits' in n.input for n in graph.graph.node):
        raise ValueError('The input graph must expose final logits as a terminal output')

    previous = namespace + 'previous'
    producer, = [node for node in graph.graph.node if list(node.output) == ['logits']]
    producer.output[0] = previous
    producer.name = previous
    gates = bundle['thresholds']

    def constant(name, value):
        name = namespace + name
        graph.graph.initializer.append(numpy_helper.from_array(np.asarray(value), name))
        return name

    def node(op, inputs, name, **attrs):
        name = name if name == 'logits' else namespace + name
        graph.graph.node.append(helper.make_node(op, inputs, [name], name=name, **attrs))
        return name

    def scalar(name, value):
        return constant(name, np.float32(value))

    def chain(op, values, name):
        first = values[0]
        for i, other in enumerate(values[1:]):
            first = node(op, [first, other], f'{name}_{i}')
        return first

    def column(value, index, name):
        idx = constant(name + '_i', np.array([index], np.int64))
        return node('Gather', [value, idx], name, axis=1)

    axis = constant('axis', np.array([1], np.int64))
    metric = constant('metric_weights', weights[None])
    nearby = []
    for i, center in enumerate(centers):
        residual = node('Sub', [FEATURES, constant(f'center_{i}', center[None])], f'residual_{i}')
        square = node('Mul', [residual, residual], f'square_{i}')
        weighted = node('Mul', [square, metric], f'weighted_{i}')
        mse = node('ReduceMean', [weighted, axis], f'mse_{i}', keepdims=1)
        nearby.append(node('LessOrEqual', [mse, scalar(f'radius_{i}', arm['radius']**2)], f'near_{i}'))
    nearest = chain('Or', nearby, 'near_union')
    no_veto = node('Not', [chain('Or', masks, 'veto')], 'no_veto')
    base = 'baseline_logits'
    closed, clear, blocked = [column(base, i, name) for i, name in enumerate(('closed', 'clear', 'blocked'))]
    margin = node('Sub', [clear, blocked], 'margin')
    allowed_margin = node('GreaterOrEqual', [margin, scalar('floor', arm['floor'])], 'allowed_margin')
    probs = node('Softmax', [base], 'base_probs', axis=1)
    is_open = node('LessOrEqual', [column(probs, 0, 'p_closed'), scalar('open_gate', 1-gates['open'])], 'open')
    needs_clear = node('Less', [column(probs, 1, 'p_clear'), scalar('clear_gate', gates['clear'])], 'not_already_clear')
    prior_probs = node('Softmax', [previous], 'previous_probs', axis=1)
    prior_clear = column(prior_probs, 1, 'previous_clear')
    skip_previous = node('Less', [prior_clear, scalar('previous_gate', gates['clear'])], 'not_previous_clear')
    apply = chain('And', [nearest, no_veto, allowed_margin, is_open, needs_clear, skip_previous], 'apply')

    pair = node('Concat', [clear, blocked], 'pair', axis=1)
    mass = node('ReduceLogSumExp', [pair, axis], 'mass', keepdims=1)
    boosted = node('Add', [margin, scalar('bounded_shift', arm['shift'])], 'boosted')
    clear_loss = node('Softplus', [node('Neg', [boosted], 'negative')], 'clear_loss')
    blocked_loss = node('Softplus', [boosted], 'blocked_loss')
    correction = node('Concat', [closed, node('Sub', [mass, clear_loss], 'new_clear'),
                                 node('Sub', [mass, blocked_loss], 'new_blocked')], 'corrected', axis=1)
    node('Where', [apply, correction, previous], 'logits')
    onnx.checker.check_model(graph, full_check=True)
    return graph.SerializeToString()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--reference', type=Path, required=True, help='Frozen ONNX JSON model bundle')
    parser.add_argument('--reference-sha256', required=True, help='Checksum of the reference bundle file')
    parser.add_argument('--features', type=Path, required=True, help='Frozen fitting-only NPZ, as described above')
    parser.add_argument('--namespace', required=True)
    parser.add_argument('--recipe', choices=('mean-pose', 'doorway-exemplars', 'lighting-exemplars'),
                        default='mean-pose', help='Select the verified fitting recipe for this release')
    parser.add_argument('--expected-veto-count', type=int, required=True)
    parser.add_argument('--output', type=Path, required=True, help='Path for the candidate ONNX graph')
    args = parser.parse_args()
    reference = args.reference.read_bytes()
    if sha256(reference).hexdigest() != args.reference_sha256:
        parser.error('Reference bundle does not match the frozen checksum')
    with np.load(args.features, allow_pickle=False) as fit:
        arm = fit_weighted_scope(fit['originals'], fit['clear_views'], fit['blocked_views'], fit['original_margins'],
                                 recipe=args.recipe, light_margins=fit.get('light_margins'))
    result = export_guarded_graph(json.loads(reference), arm, namespace=args.namespace,
                                  expected_veto_count=args.expected_veto_count)
    with args.output.open('xb') as dest:
        dest.write(result)
    print(json.dumps({'graph_sha256': sha256(result).hexdigest(), 'radius': arm['radius'],
                      'nearest_fit_obstacle': arm['negative_clearance'], 'margin_floor': arm['floor']}))


if __name__ == '__main__':
    main()
