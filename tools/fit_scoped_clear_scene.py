"""Fit an event-scoped Clear residual while preserving the current obstacle veto.

The fitted appearance radius and explicit base-score floor limit the correction.
Forced Blocked outputs from the independent hatch vetoes remain excluded. Fit
and calibration events are supplied in a hash-frozen private plan.
"""
import argparse
import base64
from datetime import datetime, timezone
import json
from pathlib import Path
import sys

import numpy as np
import onnx
from onnx import helper, numpy_helper
from PIL import __version__ as pillow_version
import torch

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT/'capture_service')]

from tools.train_scene_obstacle_veto import digest, embed, encoder, save
from ops.audit_clearance_lighting import lighting_grid
from joint_scene import JointSceneClassifier


def export_correction(bundle, center, radius, margin_floor, output, *, namespace='', log_odds_shift=4.25):
    graph = onnx.load_from_string(base64.b64decode(bundle['onnx_base64'], validate=True))
    nodes = graph.graph.node
    if (not isinstance(namespace, str) or any(c not in 'abcdefghijklmnopqrstuvwxyz0123456789_' for c in namespace)
            or (namespace and any(value.startswith(namespace) for n in nodes for value in n.output))):
        raise ValueError('Choose an unused lowercase tensor namespace.')
    if not -15 < margin_floor < 50 or not bundle['clearance_minimum_log_odds_shift'] <= log_odds_shift <= 32:
        raise ValueError('Invalid local correction strength; preserve the forced-Blocked hatch margin.')
    previous = namespace+'day_previous_logits'
    producer, = [n for n in nodes if list(n.output) == ['logits']]
    producer.output[0] = previous
    producer.name = previous
    for consumer in nodes:
        for index, source in enumerate(consumer.input):
            if source == 'logits':
                consumer.input[index] = previous

    def constant(name, value):
        actual = namespace+name
        graph.graph.initializer.append(numpy_helper.from_array(np.asarray(value), actual))
        return actual

    def node(operation, inputs, name, **attributes):
        actual = name if name == 'logits' else namespace+name
        nodes.append(helper.make_node(operation, inputs, [actual], name=actual, **attributes))
        return actual

    def scalar(name, value):
        return constant(name, np.array(value, np.float32))

    def column(tensor, index, name):
        return node('Gather', [tensor, constant(name+'_index', np.array([index], np.int64))], name, axis=1)

    closed = column('baseline_logits', 0, 'day_closed')
    clear = column('baseline_logits', 1, 'day_clear')
    blocked = column('baseline_logits', 2, 'day_blocked')
    margin = node('Sub', [clear, blocked], 'day_baseline_margin')
    difference = node('Sub', ['/Reshape_output_0', constant('day_center', center.reshape(1, -1))], 'day_difference')
    square = node('Mul', [difference, difference], 'day_square')
    axis = constant('day_axis', np.array([1], np.int64))
    mse = node('ReduceMean', [square, axis], 'day_mse', keepdims=1)
    nearby = node('LessOrEqual', [mse, scalar('day_radius2', radius**2)], 'day_nearby')
    strong = node('GreaterOrEqual', [margin, scalar('day_margin_floor', margin_floor)], 'day_strong')
    baseline_probability = node('Softmax', ['baseline_logits'], 'day_baseline_probability', axis=1)
    baseline_clear = column(baseline_probability, 1, 'day_baseline_clear_probability')
    baseline_closed = column(baseline_probability, 0, 'day_baseline_closed_probability')
    confirmed_open = node('LessOrEqual', [baseline_closed, scalar('day_open_gate', 1-bundle['thresholds']['open'])], 'day_open')
    clear_gate = scalar('day_clear_gate', bundle['thresholds']['clear'])
    not_already_clear = node('Less', [baseline_clear, clear_gate], 'day_below_gate')
    previous_margin = node('Sub', [column(previous, 1, 'day_previous_clear'),
                                  column(previous, 2, 'day_previous_blocked')], 'day_previous_margin')
    previous_shift = node('Sub', [previous_margin, margin], 'day_previous_shift')
    previous_probability = node('Softmax', [previous], 'day_previous_probability', axis=1)
    previous_clear = column(previous_probability, 1, 'day_previous_clear_probability')
    previous_accepted = node('And', [node('GreaterOrEqual', [previous_shift,
        scalar('day_previous_minimum_shift', bundle['clearance_minimum_log_odds_shift'])], 'day_previous_shift_ok'),
        node('GreaterOrEqual', [previous_clear, clear_gate], 'day_previous_clear_ok')], 'day_previous_accepted')
    mask = node('And', [nearby, strong], 'day_near_strong')
    mask = node('And', [mask, confirmed_open], 'day_near_strong_open')
    mask = node('And', [mask, not_already_clear], 'day_needs_correction')
    mask = node('And', [mask, node('Not', [previous_accepted], 'day_no_previous_correction')], 'day_applies')
    pair = node('Concat', [clear, blocked], 'day_open_pair', axis=1)
    mass = node('ReduceLogSumExp', [pair, axis], 'day_open_mass', keepdims=1)
    corrected_margin = node('Add', [margin, scalar('day_log_odds_shift', log_odds_shift)], 'day_corrected_margin')
    clear_offset = node('Softplus', [node('Neg', [corrected_margin], 'day_negative_margin')], 'day_clear_offset')
    blocked_offset = node('Softplus', [corrected_margin], 'day_blocked_offset')
    corrected = node('Concat', [closed, node('Sub', [mass, clear_offset], 'day_new_clear'),
        node('Sub', [mass, blocked_offset], 'day_new_blocked')], 'day_new_logits', axis=1)
    node('Where', [mask, corrected, previous], 'logits')
    onnx.checker.check_model(graph, full_check=True)
    raw = graph.SerializeToString()
    now = datetime.now(timezone.utc)
    result = bundle | {'model_id': f'garage-clear-{output.stem}-{now:%Y%m%dT%H%M%SZ}-{digest(raw)[:12]}',
        'trained_at': now.isoformat(), 'onnx_sha256': digest(raw), 'onnx_base64': base64.b64encode(raw).decode('ascii')}
    JointSceneClassifier.from_dict(result)
    save(output, result)
    return result['model_id']


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--plan', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--namespace', default='')
    args = parser.parse_args()
    if pillow_version != '10.2.0' or not torch.cuda.is_available():
        raise RuntimeError('Use the CUDA environment with Pi-matched Pillow 10.2.0')
    plan = json.loads(args.plan.read_bytes())
    if args.output.exists():
        raise FileExistsError('Preserve previous trial evidence')
    args.output.mkdir()
    baseline = Path(plan.get('reference_path', args.plan.parent/'baseline.json'))
    if digest(baseline.read_bytes()) != plan.get('reference_sha256', plan['baseline_sha256']):
        raise ValueError('Frozen baseline checksum mismatch')
    bundle = json.loads(baseline.read_bytes())
    session = encoder(bundle)
    vectors = {}
    for cohort in ('fit', 'blocked_fitting_calibration'):
        originals, augmented = [], []
        rows = plan[cohort]
        if cohort == 'fit':
            rows = [r for r in rows if r['id'] in plan['prototype_ids']]
        for index, row in enumerate(rows):
            data = Path(row['path']).read_bytes()
            if digest(data) != row['id']:
                raise ValueError('Frozen original changed')
            original = embed(session, data)
            if original is None:
                continue
            originals.append(original)
            augmented.extend(vector for tag, raw in lighting_grid(data)
                             if tag != 'original' and (vector := embed(session, raw)) is not None)
            if index % 20 == 0:
                print(cohort, index+1, 'of', len(rows), flush=True)
        vectors[cohort] = (np.stack(originals), np.stack(augmented))
    fit, fit_aug = vectors['fit']
    negative, negative_aug = vectors['blocked_fitting_calibration']
    # Fitting geometry comes from the originals, with a modest lighting contribution.
    gpu_fit = torch.tensor(fit, device='cuda', requires_grad=True)
    gpu_augmented = torch.tensor(fit_aug, device='cuda')
    center = .85*gpu_fit.mean(0)+.15*gpu_augmented.mean(0)
    center.square().mean().backward()
    if not torch.isfinite(gpu_fit.grad).all():
        raise ValueError('Non-finite CUDA fit')
    center = center.detach().cpu().numpy().astype(np.float32)
    def distances(values):
        return np.sqrt(np.mean((values-center)**2, axis=1))
    positive_distance = distances(np.concatenate([fit, fit_aug]))
    minimum_negative = float(min(distances(negative).min(), distances(negative_aug).min()))
    reports = []
    for arm in plan['arms']:
        fit_radius = float(np.quantile(positive_distance, arm['fit_quantile'])*arm['fit_factor'])
        radius = min(fit_radius, minimum_negative*arm['negative_fraction'])
        identity = export_correction(bundle, center, radius, arm['margin_floor'], args.output/(arm['name']+'.json'),
                                     namespace=args.namespace, log_odds_shift=arm.get('log_odds_shift', 4.25))
        reports.append({'arm': arm, 'model_id': identity, 'radius': radius,
            'original_distances': distances(fit).tolist(), 'minimum_blocked_distance': minimum_negative,
            'positive_originals': len(fit), 'positive_derivatives': len(fit_aug),
            'negative_originals': len(negative), 'negative_derivatives': len(negative_aug)})
    np.savez_compressed(args.output/'fit-features.npz', center=center, fit=fit,
        fit_augmented=fit_aug, blocked=negative, blocked_augmented=negative_aug)
    save(args.output/'fit-report.json', {'gpu': torch.cuda.get_device_name(),
        'plan_sha256': digest(args.plan.read_bytes()), 'source_sha256': digest(Path(__file__).read_bytes()), 'arms': reports})
    print(json.dumps(reports), flush=True)


if __name__ == '__main__':
    main()
