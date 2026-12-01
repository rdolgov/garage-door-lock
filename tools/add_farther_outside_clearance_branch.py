"""Export fitted exterior-pose evidence while preserving the active obstruction guards."""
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


SOURCE = '9a1c68de05d923edcdcb20986ee86b9d573fb470df7f1b49d040f272f4fa3585'
PREFIX = 'keypad_far_pose_'
EXTERIOR = 'paired_exterior_20261130_'
GATE = EXTERIOR + 'eligible_5'
FEATURES = '/Reshape_output_0'


def export_graph(graph, fit):
    """Keep the previous acceptance and require the original vetoes for new decisions."""
    if sha256(graph.SerializeToString()).hexdigest() != SOURCE:
        raise ValueError('Expected the exact deployed headlight model reference.')
    model = onnx.load_from_string(graph.SerializeToString())
    nodes = model.graph.node
    site, = [i for i, n in enumerate(nodes) if GATE in n.output]
    if (nodes[site].op_type != 'Or'
            or list(nodes[site].input) != [GATE + '_through_third', 'keypad_headlights_accepted']):
        raise ValueError('The preceding exterior decisions must remain intact.')
    final = {n.name: n for n in nodes}
    for name in ('logits', 'baseline_logits'):
        if list(final[name].input) != [
            'paired_obstruction_veto_2', 'paired_obstruction_warning', 'paired_obstruction_previous_' + name
        ]:
            raise ValueError('The paired obstruction check must remain last.')
    parameters = initializers(fit)
    for key, value in parameters.items():
        model.graph.initializer.append(numpy_helper.from_array(value, PREFIX + key))
    previous = GATE + '_through_headlights'
    nodes[site].name = nodes[site].output[0] = previous
    extra = []

    def add(operation, key, *inputs, output=None, **attributes):
        name = output or PREFIX + key
        extra.append(helper.make_node(operation, list(inputs), [name], name=name, **attributes))
        return name

    score = add('Gemm', 'score', FEATURES, PREFIX + 'weights', PREFIX + 'b', transB=1)
    evidence = add('GreaterOrEqual', 'evidence', score, PREFIX + 'limit')
    features = add('Gather', 'features', FEATURES, PREFIX + 'indices', axis=1)
    if 'projection' in parameters:
        features = add('MatMul', 'projected', features, PREFIX + 'projection')
    delta = add('Sub', 'delta', features, PREFIX + 'anchors')
    scaled = add('Mul', 'scaled', delta, PREFIX + 'scale')
    squared = add('Mul', 'squared', scaled, scaled)
    distances = add('ReduceMean', 'distance_squared', squared, PREFIX + 'cols', keepdims=1)
    nearest = add('ReduceMin', 'nearest', distances, PREFIX + 'rows', keepdims=1)
    local = add('LessOrEqual', 'local', nearest, PREFIX + 'radius2')
    raw = add('GreaterOrEqual', 'raw', EXTERIOR + 'margin', PREFIX + 'raw_floor')
    passes_floor = add('Not', 'passes_floor', 'head_refit_veto_applies')
    reviewable = add('And', 'reviewable', EXTERIOR + 'eligible_2', passes_floor)
    strong = add('And', 'strong', raw, evidence)
    bounded = add('And', 'bounded', local, reviewable)
    accepted = add('And', 'accepted', strong, bounded)
    add('Or', 'result', previous, accepted, output=GATE)
    for offset, node in enumerate(extra, start=1):
        nodes.insert(site + offset, node)
    onnx.checker.check_model(model, full_check=True)
    return model


def reference(source, fit, output, stamp=None):
    bundle = json.loads(source.read_bytes())
    raw = base64.b64decode(bundle['onnx_base64'], validate=True)
    if sha256(raw).hexdigest() != bundle['onnx_sha256']:
        raise ValueError('Source graph does not match its bundle checksum.')
    graph = export_graph(onnx.load_from_string(raw), fit)
    raw = graph.SerializeToString()
    checksum = sha256(raw).hexdigest()
    stamp = stamp or datetime.now(timezone.utc)
    bundle.update(onnx_sha256=checksum, onnx_base64=base64.b64encode(raw).decode('ascii'),
                  model_id=f'garage-farther-outside-{stamp:%Y%m%dT%H%M%SZ}-{checksum[:12]}',
                  trained_at=stamp.isoformat())
    with output.open('x', encoding='utf-8') as stream:
        json.dump(bundle, stream, separators=(',', ':'), allow_nan=False)
    return bundle['model_id']


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--active', required=True, type=Path)
    parser.add_argument('--fit', required=True, type=Path)
    parser.add_argument('--output', required=True, type=Path)
    args = parser.parse_args()
    with np.load(args.fit, allow_pickle=False) as fit:
        print(reference(args.active, fit, args.output))


if __name__ == '__main__':
    main()
