"""Add fitted stationary references to the exterior head's review of the floor veto.

Takes an active reference ONNX bundle, a fitted NPZ with indices, centers,
scales and radius, and a new output bundle. With --inner-floor-score, the
exterior head can accept a score one logit lower inside 80% of the fitted
radius, only for a floor veto on an otherwise clear scene. The encoder and
downstream obstruction veto retain their weights.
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
SCOPE = 'daylight_empty_floor_'


def export_graph(graph, fit, *, exterior=EXTERIOR, inner_floor_score=False):
    """Return an ONNX graph with the additional scope limited to floor-only reviews."""
    indices = np.asarray(fit['indices'])
    if (indices.ndim != 1 or not indices.size or indices.dtype.kind not in 'iu'
            or indices.min() < 0 or indices.max() >= FEATURE_COUNT
            or np.unique(indices).size != indices.size):
        raise ValueError('Expected unique integer indices into the 23,040 image features.')
    centers = np.asarray(fit['centers'])
    scales = np.asarray(fit['scales'])
    if centers.dtype.kind not in 'fiu' or scales.dtype.kind not in 'fiu':
        raise ValueError('Reference centers and feature scales must contain real numbers.')
    centers = centers.astype(np.float32, copy=False)
    scales = scales.astype(np.float32, copy=False)
    radius = np.asarray(fit['radius'])
    if (centers.ndim != 2 or not len(centers) or centers.shape[1] != indices.size
            or scales.shape != indices.shape or not np.isfinite(centers).all()
            or not np.isfinite(scales).all() or np.any(scales <= 0)
            or radius.shape != () or radius.dtype.kind not in 'fiu'):
        raise ValueError('Invalid reference centers, feature scales or radius.')
    radius = float(radius)
    if not 0 < radius <= np.sqrt(np.finfo(np.float32).max):
        raise ValueError('Expected a positive, finite radius with a representable square.')
    radius2 = np.float32(radius**2)
    if radius2 <= 0 or not np.isfinite(radius2):
        raise ValueError('Squared radius cannot be represented in the exported graph.')

    graph = onnx.load_from_string(graph.SerializeToString())
    nodes = graph.graph.node
    outputs = {name: node for node in nodes for name in node.output}
    names = set(outputs) | {item.name for item in graph.graph.initializer}
    local = exterior + 'local'
    original = local + '_original'
    floor = exterior + 'floor_only'
    if (original in names or any(name.startswith(SCOPE) for name in names)
            or FEATURES not in outputs
            or [item.name for item in graph.graph.output] != ['logits', 'baseline_logits']):
        raise ValueError('Expected an unmodified, guarded joint-scene graph.')

    def require_node(name, op, inputs):
        node = outputs.get(name)
        if node is None or node.op_type != op or list(node.output) != [name] or list(node.input) != inputs:
            raise ValueError(f'Unsupported guard layout at {name}.')
        return node

    require_node(floor, 'And', ['head_refit_veto_applies', exterior + 'pre_floor_clear'])
    scope = require_node(local, 'LessOrEqual', [exterior + 'nearest', exterior + 'radius_squared'])
    require_node(exterior + 'eligible_4', 'And', [exterior + 'eligible_3', exterior + 'learned_support'])
    require_node(exterior + 'eligible_5', 'And', [exterior + 'eligible_4', local])
    require_node('paired_obstruction_veto_2', 'And', ['paired_obstruction_veto_1', 'paired_obstruction_local'])
    require_node('logits', 'Where', ['paired_obstruction_veto_2', 'paired_obstruction_warning',
                                     'paired_obstruction_previous_logits'])
    if sum(local in node.input for node in nodes) != 1:
        raise ValueError('Another branch consumes the exterior scope.')

    index = next(i for i, node in enumerate(nodes) if local in node.output)
    scope.output[0] = original
    scope.name = original
    extra = []

    def constant(name, value, dtype=np.float32):
        name = SCOPE + name
        graph.graph.initializer.append(numpy_helper.from_array(np.asarray(value, dtype=dtype), name))
        return name

    def op(kind, name, inputs, *, output=None, **attributes):
        name = output or SCOPE + name
        extra.append(helper.make_node(kind, inputs, [name], name=name, **attributes))
        return name

    columns = constant('indices', indices, np.int64)
    axis = constant('axis', [1], np.int64)
    features = op('Gather', 'features', [FEATURES, columns], axis=1)
    delta = op('Sub', 'deviation', [features, constant('anchors', centers)])
    normalized = op('Mul', 'normalized', [delta, constant('scales', scales)])
    squared = op('Mul', 'squared', [normalized, normalized])
    distance = op('ReduceMean', 'rms2', [squared, axis], keepdims=1)
    nearest = op('ReduceMin', 'nearest', [distance, constant('rows', [0], np.int64)], keepdims=1)
    nearby = op('LessOrEqual', 'local', [nearest, constant('radius2', radius2)])
    eligible = op('And', 'eligible', [floor, nearby])
    op('Or', 'enlarged_floor_support', [eligible, original], output=local)
    for offset, node in enumerate(extra, start=1):
        nodes.insert(index + offset, node)

    if inner_floor_score:
        require_node(exterior + 'learned_score', 'Gemm', [FEATURES, exterior + 'weights', exterior + 'bias'])
        support = exterior + 'learned_support'
        cutoff = exterior + 'cutoff'
        require_node(support, 'GreaterOrEqual', [exterior + 'learned_score', cutoff])
        cutoffs = [numpy_helper.to_array(item) for item in graph.graph.initializer if item.name == cutoff]
        if (len(cutoffs) != 1 or cutoffs[0].shape != () or cutoffs[0].dtype != np.float32
                or not np.isfinite(cutoffs[0].item())):
            raise ValueError('Expected a finite scalar FP32 exterior score cutoff.')
        inner_radius2 = np.float32((0.8 * radius)**2)
        if not 0 < inner_radius2 < radius2:
            raise ValueError('The inner radius must be representable and smaller than the outer radius.')
        extra.clear()
        near_inner = op('LessOrEqual', 'inner_local', [nearest, constant('inner_radius2', inner_radius2)])
        floor_inner = op('And', 'inner_floor', [floor, near_inner])
        threshold = constant('inner_threshold', cutoffs[0].item() - 1.0)
        score = op('GreaterOrEqual', 'inner_support', [exterior + 'learned_score', threshold])
        eligible_inner = op('And', 'inner_eligible', [floor_inner, score])
        evidence = op('Or', 'inner_evidence', [eligible_inner, support])
        gate = exterior + 'eligible_4'
        index = next(i for i, node in enumerate(nodes) if gate in node.output)
        nodes[index].input[1] = evidence
        for offset, node in enumerate(extra):
            nodes.insert(index + offset, node)
    onnx.checker.check_model(graph, full_check=True)
    return graph


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--active', required=True, type=Path, help='Active reference bundle containing its ONNX graph')
    parser.add_argument('--fit', required=True, type=Path, help='NPZ with fitted indices, centers, scales and radius')
    parser.add_argument('--output', required=True, type=Path, help='New reference JSON bundle')
    parser.add_argument('--exterior-namespace', default=EXTERIOR, help='Existing exterior correction tensor prefix')
    parser.add_argument('--inner-floor-score', action='store_true', help='Reduce the exterior score cutoff by one '
                        'logit for floor-only matches within 80%% of the reference radius')
    args = parser.parse_args()
    bundle = json.loads(args.active.read_bytes())
    raw = base64.b64decode(bundle['onnx_base64'], validate=True)
    if sha256(raw).hexdigest() != bundle['onnx_sha256']:
        raise ValueError('Reference graph checksum differs from the bundle.')
    with np.load(args.fit, allow_pickle=False) as fit:
        graph = export_graph(onnx.load_from_string(raw), fit, exterior=args.exterior_namespace,
                             inner_floor_score=args.inner_floor_score)
        new = graph.SerializeToString()
    digest = sha256(new).hexdigest()
    stamp = datetime.now(timezone.utc)
    bundle.update(onnx_base64=base64.b64encode(new).decode(), onnx_sha256=digest,
                  trained_at=stamp.isoformat(), model_id=f'garage-empty-floor-{stamp:%Y%m%dT%H%M%SZ}-{digest[:12]}')
    with args.output.open('x', encoding='utf8') as out:
        json.dump(bundle, out, separators=(',', ':'), allow_nan=False)
    print(bundle['model_id'])


if __name__ == '__main__':
    main()
