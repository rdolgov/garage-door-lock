"""Fit a conservative obstacle head on a frozen scene encoder and event splits.

The additional head can withdraw Clear. It preserves the existing door gates,
visibility filter, encoder, and motion guard. Calibration events select its
threshold. Evaluation events are opened only by a separate audit.
"""
import argparse
import base64
from collections import Counter
from datetime import datetime, timezone
from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path
import sys

import numpy as np
import onnx
from onnx import TensorProto, helper, numpy_helper
import onnxruntime as ort
from PIL import Image, __version__ as pillow_version
import torch
from torch.nn import functional as functional

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT/'capture_service')]
from joint_scene import MEAN, STD, ROIS, SIZE, frame_reason, letterboxed_regions
from ops.audit_clearance_lighting import lighting_grid

FEATURES = '/Reshape_output_0'
DIMENSIONS = 23040


def digest(raw):
    return sha256(raw).hexdigest()


def save(path, value):
    with path.open('x', encoding='utf-8') as stream:
        json.dump(value, stream, indent=2, allow_nan=False)
        stream.write('\n')


def encoder(bundle):
    raw = base64.b64decode(bundle['onnx_base64'], validate=True)
    if digest(raw) != bundle['onnx_sha256']:
        raise ValueError('Encoder checksum mismatch')
    graph = onnx.load_from_string(raw)
    graph.graph.output.append(helper.make_tensor_value_info(FEATURES, TensorProto.FLOAT, [1, DIMENSIONS]))
    options = ort.SessionOptions()
    options.intra_op_num_threads = 4
    options.inter_op_num_threads = 1
    return ort.InferenceSession(graph.SerializeToString(), options, providers=['CPUExecutionProvider'])


def embed(session, raw):
    with Image.open(BytesIO(raw)) as image:
        if frame_reason(image) != 'readable':
            return None
        pixels = letterboxed_regions(image, ROIS, SIZE).astype(np.float32)/255
    images = np.ascontiguousarray(((pixels-MEAN)/STD).transpose(0, 3, 1, 2))
    return session.run([FEATURES], {'images': images})[0][0]


def export_veto(bundle, coefficients, bias, threshold, output, scope=None, namespace=''):
    graph = onnx.load_from_string(base64.b64decode(bundle['onnx_base64'], validate=True))
    nodes = graph.graph.node
    if (not isinstance(namespace, str) or any(c not in 'abcdefghijklmnopqrstuvwxyz0123456789_' for c in namespace)
            or (namespace and any(value.startswith(namespace) for n in nodes for value in n.output))):
        raise ValueError('Choose an unused lowercase tensor namespace.')

    def constant(name, value):
        actual = namespace+name
        graph.graph.initializer.append(numpy_helper.from_array(np.asarray(value), actual))
        return actual

    def node(operation, inputs, name, **attributes):
        actual = name if name in ('logits', 'baseline_logits') else namespace+name
        nodes.append(helper.make_node(operation, inputs, [actual], name=actual, **attributes))
        return actual

    def column(tensor, index, name):
        return node('Gather', [tensor, constant(name+'_index', np.array([index], np.int64))], name, axis=1)

    original_names = {}
    for name in ('logits', 'baseline_logits'):
        producer, = [n for n in nodes if name in n.output]
        original_names[name] = namespace+'obstacle_veto_previous_'+name
        producer.name = original_names[name]
        producer.output[list(producer.output).index(name)] = original_names[name]
        for consumer in nodes:
            for index, source in enumerate(consumer.input):
                if source == name:
                    consumer.input[index] = original_names[name]
    score = node('Add', [node('MatMul', [FEATURES, constant('obstacle_veto_weights',
        coefficients.astype(np.float32).reshape(-1, 1))], 'obstacle_veto_dot'),
        constant('obstacle_veto_bias', np.array(bias, np.float32))], 'obstacle_veto_score')
    mask = node('GreaterOrEqual', [score, constant('obstacle_veto_threshold', np.array(threshold, np.float32))],
                'obstacle_veto_triggered')
    if scope is not None:
        selected = node('Gather', [FEATURES, constant('obstacle_scope_indices',
            np.asarray(scope['indices'], np.int64))], 'obstacle_scope_selected', axis=1)
        square = node('Mul', [selected, selected], 'obstacle_scope_square')
        scope_axis = constant('obstacle_scope_axis', np.array([1], np.int64))
        norm2 = node('ReduceSum', [square, scope_axis],
                     'obstacle_scope_norm2', keepdims=1)
        norm = node('Sqrt', [node('Max', [norm2, constant('obstacle_scope_epsilon',
            np.array(1e-16, np.float32))], 'obstacle_scope_safe_norm2')], 'obstacle_scope_norm')
        unit = node('Div', [selected, norm], 'obstacle_scope_unit')
        difference = node('Sub', [unit, constant('obstacle_scope_centers',
            np.asarray(scope['centers'], np.float32))], 'obstacle_scope_difference')
        distance2 = node('ReduceSum', [node('Mul', [difference, difference], 'obstacle_scope_squared'),
            scope_axis], 'obstacle_scope_distances2', keepdims=0)
        nearest = node('ReduceMin', [distance2, constant('obstacle_scope_prototype_axis',
            np.array([0], np.int64))], 'obstacle_scope_nearest2', keepdims=1)
        nearby = node('LessOrEqual', [nearest, constant('obstacle_scope_radius2',
            np.array(scope['radius']**2, np.float32))], 'obstacle_scope_nearby')
        mask = node('And', [mask, nearby], 'obstacle_scope_applies')
    for name, original in original_names.items():
        prefix = 'obstacle_veto_'+name
        closed = column(original, 0, prefix+'_closed')
        clear = column(original, 1, prefix+'_clear')
        blocked = column(original, 2, prefix+'_blocked')
        pair = node('Concat', [clear, blocked], prefix+'_pair', axis=1)
        mass = node('ReduceLogSumExp', [pair, constant(prefix+'_axis', np.array([1], np.int64))],
                    prefix+'_open_mass', keepdims=1)
        # Keep the Open/Closed probability mass and assign Open mass to Blocked.
        new_clear = node('Sub', [mass, constant(prefix+'_clear_offset', np.array(16., np.float32))], prefix+'_new_clear')
        new_blocked = node('Sub', [mass, constant(prefix+'_blocked_offset',
            np.array(np.log1p(np.exp(-16.)), np.float32))], prefix+'_new_blocked')
        changed = node('Concat', [closed, new_clear, new_blocked], prefix+'_changed', axis=1)
        probability = node('Softmax', [original_names['baseline_logits']], prefix+'_previous_probability', axis=1)
        closed_probability = column(probability, 0, prefix+'_previous_closed_probability')
        is_open = node('LessOrEqual', [closed_probability, constant(prefix+'_open_gate',
            np.array(1-bundle['thresholds']['open'], np.float32))], prefix+'_confirmed_open')
        applies = node('And', [mask, is_open], prefix+'_applies')
        node('Where', [applies, changed, original], name)
    onnx.checker.check_model(graph, full_check=True)
    raw = graph.SerializeToString()
    now = datetime.now(timezone.utc)
    result = bundle | {'model_id': f'garage-hatch-{output.stem}-{now:%Y%m%dT%H%M%SZ}-{digest(raw)[:12]}',
        'trained_at': now.isoformat(), 'onnx_sha256': digest(raw),
        'onnx_base64': base64.b64encode(raw).decode('ascii')}
    from joint_scene import JointSceneClassifier
    JointSceneClassifier.from_dict(result)
    save(output, result)
    return result['model_id']


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--plan', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    if pillow_version != '10.2.0' or not torch.cuda.is_available():
        raise RuntimeError('Use the CUDA training environment with Pi-matched Pillow 10.2.0')
    plan = json.loads(args.plan.read_bytes())
    if args.output.exists():
        raise FileExistsError('Choose an unused output directory')
    args.output.mkdir()
    raw = Path(plan['baseline_path']).read_bytes()
    if digest(raw) != plan['baseline_sha256']:
        raise ValueError('Frozen baseline mismatch')
    bundle = json.loads(raw)
    splits = {}
    for row in plan['items']:
        if splits.setdefault(row['group'], row['split']) != row['split']:
            raise ValueError('Event leaks across partitions')
    session = encoder(bundle)
    features, labels, weights, references = [], [], [], []
    rows = [r for r in plan['items'] if r['split'] in ('fit', 'calibration')]
    for index, row in enumerate(rows):
        raw = Path(row['path']).read_bytes()
        if digest(raw) != row['id']:
            raise ValueError('Frozen image mismatch')
        for tag, data in lighting_grid(raw):
            vector = embed(session, data)
            if vector is None:
                continue
            features.append(vector)
            labels.append(float(row['expected'] == 'open_blocked'))
            weights.append(1. if tag == 'original' else .35)
            references.append({'id': row['id'], 'group': row['group'], 'split': row['split'], 'variant': tag})
        if index % 20 == 0:
            print(json.dumps({'encoded_originals': index+1, 'of': len(rows)}), flush=True)
    vectors = np.stack(features)
    np.savez_compressed(args.output/'features.npz', features=vectors, labels=labels, weights=weights)
    save(args.output/'feature-rows.json', references)
    fitting = np.array([r['split'] == 'fit' for r in references])
    y = torch.tensor(np.array(labels)[fitting], dtype=torch.float32, device='cuda')
    mean = vectors[fitting].mean(0)
    scale = np.maximum(vectors[fitting].std(0), .05)
    x = torch.tensor((vectors[fitting]-mean)/scale, device='cuda')
    calibration = (vectors[~fitting]-mean)/scale
    counts = Counter((r['group'], label) for r, label in zip(references, labels) if r['split'] == 'fit')
    groups = Counter(label for _, label in counts)
    event_weights = np.array([weight/(counts[(r['group'], label)]*groups[label])
        for r, label, weight in zip(references, labels, weights) if r['split'] == 'fit'])
    event_weights /= event_weights.mean()
    reports = []
    for arm in plan['arms']:
        torch.manual_seed(arm['seed'])
        coefficients = torch.zeros(DIMENSIONS, device='cuda', requires_grad=True)
        bias = torch.zeros((), device='cuda', requires_grad=True)
        optimizer = torch.optim.Adam([coefficients, bias], lr=arm['learning_rate'])
        sample_weights = torch.tensor(event_weights, dtype=torch.float32, device='cuda')
        sample_weights = sample_weights*torch.where(y > .5, arm['blocked_cost'], 1.)
        for _ in range(arm['steps']):
            logits = x@coefficients+bias
            loss = (functional.binary_cross_entropy_with_logits(logits, y, reduction='none')*sample_weights).mean()
            loss = loss+arm['regularization']*coefficients.square().sum()
            optimizer.zero_grad()
            loss.backward()
            optimizer.step()
        w = coefficients.detach().cpu().numpy()
        b = float(bias.detach().cpu())
        scores = calibration@w+b
        calibration_y = np.array(labels)[~fitting]
        clear_max = float(scores[calibration_y == 0].max())
        threshold = max(arm['minimum_logit'], clear_max+arm['clear_margin'])
        folded = w/scale
        folded_bias = float(b-mean@folded)
        filename = args.output/(arm['name']+'.json')
        identity = export_veto(bundle, folded, folded_bias, threshold, filename)
        np.savez(args.output/(arm['name']+'-head.npz'), weights=folded, bias=folded_bias, threshold=threshold)
        report = {'arm': arm, 'model_id': identity, 'threshold': threshold,
            'calibration_clear_max': clear_max,
            'fit_blocked_detected': int(((x@coefficients+bias >= threshold) & (y > .5)).sum()),
            'fit_blocked_total': int((y > .5).sum()),
            'calibration_blocked_detected': int(((scores >= threshold) & (calibration_y > .5)).sum()),
            'calibration_blocked_total': int((calibration_y > .5).sum()),
            'fit_groups': len({r['group'] for r in references if r['split'] == 'fit'}),
            'source_sha256': digest(Path(__file__).read_bytes())}
        reports.append(report)
        print(json.dumps(report), flush=True)
    save(args.output/'fit-report.json', {'plan_sha256': digest(args.plan.read_bytes()),
        'gpu': torch.cuda.get_device_name(), 'arms': reports})


if __name__ == '__main__':
    main()
