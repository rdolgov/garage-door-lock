"""Export the clearance branch fitted to three exterior-person opening events.

The branch reuses the MobileNet activations and the guarded decision structure
of the second keypad correction. The supplied NPZ contains the multi-event
score, scene references, feature scales and thresholds chosen during fitting.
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

if __package__:
    from .add_repeat_keypad_branch import initializers
else:
    from add_repeat_keypad_branch import initializers


SOURCE = '494ccd9fa1c881494c835da7bc3d42d9e4031173dbba85345599b0609f43447a'
SECOND = 'keypad_after_dark_'
MULTIEVENT = 'keypad_exterior_3_'
GATE = 'paired_exterior_20261130_eligible_5'


def export_graph(graph, fit):
    """Add the fitted scope while preserving both previous clearance branches and the final veto."""
    nodes = {node.name: node for node in graph.graph.node}

    def require(name, op, *inputs):
        node = nodes.get(name)
        if (node is None or node.op_type != op or list(node.input) != list(inputs)
                or list(node.output) != [name]):
            raise ValueError(f'Unsupported guard topology at {name}.')

    first = GATE + '_first_twilight'
    second = GATE + '_through_second'
    require(first, 'Or', GATE + '_original', 'keypad_twilight_accepted')
    require(GATE, 'Or', first, SECOND + 'accepted')
    require(SECOND + 'accepted', 'And', SECOND + 'matches', SECOND + 'evidence')
    require(SECOND + 'matches', 'And', SECOND + 'reviewable', SECOND + 'local')
    require(SECOND + 'reviewable', 'And', SECOND + 'raw_or_floor', 'paired_exterior_20261130_eligible_2')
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
        raise ValueError('Expected the exact deployed two-event keypad ONNX graph.')

    model = onnx.load_from_string(graph.SerializeToString())
    for suffix, value in initializers(fit).items():
        model.graph.initializer.append(numpy_helper.from_array(value, MULTIEVENT + suffix))

    def renamed(name):
        if name == first:
            return second
        if name.startswith(SECOND):
            return MULTIEVENT + name[len(SECOND):]
        return name

    site = next(i for i, node in enumerate(model.graph.node) if node.name == GATE)
    model.graph.node[site].name = model.graph.node[site].output[0] = second
    template = [node for node in graph.graph.node if node.name.startswith(SECOND) or node.name == GATE]
    for offset, node in enumerate(template, start=1):
        copied = onnx.NodeProto()
        copied.CopyFrom(node)
        copied.name = renamed(node.name)
        copied.input[:] = [renamed(name) for name in node.input]
        copied.output[:] = [renamed(name) for name in node.output]
        model.graph.node.insert(site + offset, copied)
    onnx.checker.check_model(model, full_check=True)
    return model


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--active', required=True, type=Path, help='Two-event keypad ONNX reference JSON')
    parser.add_argument('--fit', required=True, type=Path, help='Fitted multi-event branch parameters in NPZ format')
    parser.add_argument('--output', required=True, type=Path, help='New reference JSON bundle')
    args = parser.parse_args()
    bundle = json.loads(args.active.read_bytes())
    previous = base64.b64decode(bundle['onnx_base64'], validate=True)
    if sha256(previous).hexdigest() != bundle['onnx_sha256']:
        raise ValueError('The input ONNX bytes failed their checksum.')
    with np.load(args.fit, allow_pickle=False) as fitted:
        graph = export_graph(onnx.load_from_string(previous), fitted)
    raw = graph.SerializeToString()
    checksum = sha256(raw).hexdigest()
    now = datetime.now(timezone.utc)
    bundle.update(onnx_sha256=checksum, onnx_base64=base64.b64encode(raw).decode('ascii'),
                  model_id=f'garage-exterior-multievent-{now:%Y%m%dT%H%M%SZ}-{checksum[:12]}',
                  trained_at=now.isoformat())
    with args.output.open('x', encoding='utf-8') as stream:
        json.dump(bundle, stream, separators=(',', ':'), allow_nan=False)
    print(bundle['model_id'])


if __name__ == '__main__':
    main()
