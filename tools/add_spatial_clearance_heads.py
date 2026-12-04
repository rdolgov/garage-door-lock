"""Add independently fitted person-position and other-obstruction scores."""
import argparse
import base64
from datetime import datetime, timezone
from hashlib import sha256
import json
from pathlib import Path

import numpy as np
import onnx
from onnx import helper, numpy_helper


ACTIVE = '5c93b5e60305ad563a3d39c2c9e4747a431ebb3406dca4fa2c80588ec46985fa'
KEYPAD_CANDIDATE = '25e04a2199c44ee8cb34f0a9432505099419e6120288a9c0fdf67c592636c5b4'
FEATURES = '/Reshape_output_0'
GATE = 'paired_exterior_20261130_eligible_5'
PREFIX = 'spatial_clearance_'
DIMENSION = 23040


def export_graph(raw, fit):
    identity = sha256(raw).hexdigest()
    parents = {
        ACTIVE: (GATE + '_through_exterior_events', 'exterior_20261202_recent_accepted'),
        KEYPAD_CANDIDATE: (GATE + '_through_recent_exterior', 'exterior_20261204_keypad_accepted'),
    }
    if identity not in parents:
        raise ValueError('Expected a reviewed baseline or its checked keypad correction.')
    model = onnx.load_from_string(raw)
    nodes = model.graph.node
    by_name = {node.name: node for node in nodes}
    gate = by_name[GATE]
    if gate.op_type != 'Or' or tuple(gate.input) != parents[identity]:
        raise ValueError('The existing clearance decision changed.')
    for key in ('logits', 'baseline_logits'):
        if list(by_name[key].input) != ['paired_obstruction_veto_2', 'paired_obstruction_warning', 'paired_obstruction_previous_' + key]:
            raise ValueError('The existing final obstruction veto must remain last.')

    additions = []

    def tensor(suffix, value, shape):
        array = np.asarray(value, dtype=np.float32)
        if array.shape != shape or not np.isfinite(array).all():
            raise ValueError(f'Invalid fitted values for {suffix}.')
        name = PREFIX + suffix
        model.graph.initializer.append(numpy_helper.from_array(array, name))
        return name

    def op(kind, suffix, *inputs, output=None, **attributes):
        name = output or PREFIX + suffix
        additions.append(helper.make_node(kind, inputs, [name], name=name, **attributes))
        return name

    def score(key):
        weight = np.asarray(fit[key + '_input'])
        width = weight.shape[0]
        if width not in (1, 16, 32, 64):
            raise ValueError('Unexpected hidden size.')
        dimension = DIMENSION
        features = FEATURES
        if key + '_indices' in fit:
            indices = np.asarray(fit[key + '_indices'])
            if (indices.ndim != 1 or not len(indices) or indices.dtype.kind not in 'iu'
                    or indices.min() < 0 or indices.max() >= DIMENSION or len(np.unique(indices)) != len(indices)):
                raise ValueError(f'Invalid feature indices for {key}.')
            name = PREFIX + key + '_indices'
            model.graph.initializer.append(numpy_helper.from_array(indices.astype(np.int64), name))
            features = op('Gather', key + '_features', FEATURES, name, axis=1)
            dimension = len(indices)
        first = op('Gemm', key + '_first', features, tensor(key + '_input', weight, (width, dimension)),
                   tensor(key + '_bias', fit[key + '_bias'], (width,)), transB=1)
        if width == 1:
            return first
        hidden = op('Relu', key + '_relu', first)
        return op('Gemm', key + '_score', hidden, tensor(key + '_output', fit[key + '_output'], (1, width)),
                  tensor(key + '_output_bias', fit[key + '_output_bias'], (1,)), transB=1)

    exterior = op('GreaterOrEqual', 'exterior', score('exterior'), tensor('exterior_limit', fit['exterior_limit'], ()))
    no_crossing = op('LessOrEqual', 'no_crossing', score('crossing'), tensor('crossing_limit', fit['crossing_limit'], ()))
    no_other = op('LessOrEqual', 'no_other', score('obstruction'), tensor('obstruction_limit', fit['obstruction_limit'], ()))
    inside_view = op('And', 'locates_outside', exterior, no_crossing)
    pathway_clear = op('And', 'path_clear', inside_view, no_other)
    floor_passes = op('Not', 'floor_passes', 'head_refit_veto_applies')
    reviewable = op('And', 'reviewable', 'paired_exterior_20261130_eligible_2', floor_passes)
    accepted = op('And', 'accepted', reviewable, pathway_clear)
    previous = GATE + '_before_spatial_heads'
    gate.name = gate.output[0] = previous
    op('Or', 'combined', previous, accepted, output=GATE)
    index = next(i for i, node in enumerate(nodes) if node.name == previous)
    for i, node in enumerate(additions, start=index + 1):
        nodes.insert(i, node)
    if 'borderline_warning' in fit:
        def output(key):
            return PREFIX + key + ('_first' if len(fit[key + '_input']) == 1 else '_score')

        add_borderline_warning(model, np.asarray(fit['borderline_warning']), output('crossing'), output('obstruction'))
    onnx.checker.check_model(model, full_check=True)
    return model


def add_borderline_warning(model, limits, crossing, obstruction):
    if limits.shape != (4,) or not np.isfinite(limits).all() or not 0 < limits[0] < limits[1] <= 10:
        raise ValueError('Invalid limits for the borderline obstruction warning.')
    prefix = PREFIX + 'borderline_'
    nodes = model.graph.node
    end = [node for node in nodes if node.name in ('baseline_logits', 'logits')]
    additions = []

    def node(kind, suffix, *inputs):
        name = prefix + suffix
        additions.append(helper.make_node(kind, inputs, [name], name=name))
        return name

    def parameter(key, value):
        name = prefix + key
        model.graph.initializer.append(numpy_helper.from_array(np.asarray(value, dtype=np.float32), name))
        return name

    margin = 'paired_exterior_20261130_margin'
    above = node('GreaterOrEqual', 'above', margin, parameter('lo', limits[0]))
    below = node('LessOrEqual', 'below', margin, parameter('hi', limits[1]))
    near = node('And', 'within_margin', above, below)
    person = node('GreaterOrEqual', 'crossing_evidence', crossing, parameter('crossing', limits[2]))
    object_evidence = node('GreaterOrEqual', 'other_evidence', obstruction, parameter('obstruction', limits[3]))
    risk = node('And', 'risk', person, object_evidence)
    valid_open = node('And', 'open_near_margin', 'paired_exterior_20261130_open_gate', near)
    warn = node('And', 'warn', valid_open, risk)
    combined = node('Or', 'combined_veto', 'paired_obstruction_veto_2', warn)
    site = next(i for i, entry in enumerate(nodes) if entry.name in ('baseline_logits', 'logits'))
    for entry in end:
        entry.input[0] = combined
    for offset, entry in enumerate(additions):
        nodes.insert(site + offset, entry)


def write_reference(source, parameters, output):
    bundle = json.loads(source.read_bytes())
    raw = base64.b64decode(bundle['onnx_base64'], validate=True)
    if sha256(raw).hexdigest() != bundle['onnx_sha256']:
        raise ValueError('Reference fingerprint differs.')
    compiled = export_graph(raw, parameters).SerializeToString()
    digest = sha256(compiled).hexdigest()
    now = datetime.now(timezone.utc)
    bundle.update(onnx_base64=base64.b64encode(compiled).decode('ascii'), onnx_sha256=digest,
                  model_id=f'garage-spatial-clearance-{now:%Y%m%dT%H%M%SZ}-{digest[:12]}', trained_at=now.isoformat())
    with output.open('x', encoding='utf-8') as stream:
        json.dump(bundle, stream, indent=2, allow_nan=False)
    return bundle['model_id']


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument('reference', type=Path)
    cli.add_argument('parameters', type=Path)
    cli.add_argument('output', type=Path)
    args = cli.parse_args()
    with np.load(args.parameters, allow_pickle=False) as parameters:
        print(write_reference(args.reference, parameters, args.output))


if __name__ == '__main__':
    main()
