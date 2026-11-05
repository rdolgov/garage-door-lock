"""Recreate the v40 three-state training recipe from a private frozen manifest."""
import argparse
import base64
from collections import Counter
from datetime import datetime, timezone
import hashlib
from io import BytesIO
import json
from pathlib import Path
import random
import sys

import numpy as np
from PIL import Image, __version__ as PILLOW_VERSION
import torch
from torch import nn

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / 'capture_service')]
from joint_scene import CLASSES, FEATURE_SCHEMA, INPUT, ROIS, SIZE, frame_reason
from mobilenet_head import CONFIG, letterboxed_regions
from ops.audit_reviewed_models import current_expected
from tools.train_mobilenet import Network, augment, normalized, probabilities, sample_weights

TASK = 'joint-large'
SEED = 1661
BATCH = 12
WARMUP = 4
FINE_TUNE = 14


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def save(path, data):
    with path.open('x', encoding='utf-8') as stream:
        json.dump(data, stream, indent=2, allow_nan=False)
        stream.write('\n')


def read_manifest(path, expected_sha256):
    raw = path.read_bytes()
    if digest(raw) != expected_sha256:
        raise ValueError('Frozen manifest checksum mismatch.')
    document = json.loads(raw)
    rows = document['items']
    ids = set()
    groups = {}
    for row in rows:
        if row['id'] in ids:
            raise ValueError('Duplicate original in the frozen manifest.')
        ids.add(row['id'])
        split = row['split']
        group = row['group']
        if split not in ('fit', 'calibration', 'evaluation') or not group:
            raise ValueError('Expected a named event and a supported split.')
        if groups.setdefault(group, split) != split:
            raise ValueError('One event was assigned to multiple splits.')
    if 'evaluation' not in groups.values():
        raise ValueError('Reserve evaluation events before fitting.')
    return rows


def prepare(rows, split):
    items, images, targets = [], [], []
    excluded = Counter()
    for row in rows:
        if row['split'] != split:
            continue
        label = current_expected(row) if row['review_status'] == 'reviewed' else 'unknown'
        if label not in CLASSES:
            excluded['unscored_label'] += 1
            continue
        raw = Path(row['path']).read_bytes()
        if digest(raw) != row['image_sha256'] or row['image_sha256'] != row['id']:
            raise ValueError('Frozen original checksum mismatch.')
        with Image.open(BytesIO(raw)) as image:
            reason = frame_reason(image)
            if reason != 'readable':
                excluded[reason] += 1
                continue
            images.append(letterboxed_regions(image, ROIS, SIZE))
        items.append(row)
        targets.append(CLASSES.index(label))
    counts = Counter(CLASSES[target] for target in targets)
    if set(counts) != set(CLASSES):
        raise ValueError(f'The {split} split requires readable originals of all three classes.')
    report = {'count': len(items), 'events': len({row['group'] for row in items}),
              'classes': dict(counts), 'excluded': dict(excluded)}
    return items, images, torch.tensor(targets, dtype=torch.long), report


def train(fit, calibration):
    CONFIG[TASK] = {'backbone': 'mobilenet_v3_large', 'channels': 960, 'rois': ROIS,
                    'size': SIZE, 'classes': CLASSES}
    fit_rows, fit_images, y, _ = fit
    cal_rows, cal_images, yc, _ = calibration
    x = torch.from_numpy(np.stack(fit_images)).permute(0, 1, 4, 2, 3).float() / 255
    xc = torch.from_numpy(np.stack(cal_images)).permute(0, 1, 4, 2, 3).float() / 255
    fit_weights = sample_weights(fit_rows, y)
    cal_weights = sample_weights(cal_rows, yc)
    model = Network(TASK).cuda()
    model.features.requires_grad_(False)
    loss_fn = nn.CrossEntropyLoss(reduction='none')
    scaler = torch.amp.GradScaler('cuda')
    optimizer = torch.optim.AdamW(model.head.parameters(), lr=.001, weight_decay=.01)
    history = []
    best = None
    for epoch in range(1, WARMUP + FINE_TUNE + 1):
        if epoch == WARMUP + 1:
            model.features[-4:].requires_grad_(True)
            optimizer = torch.optim.AdamW([
                {'params': model.head.parameters(), 'lr': .0003},
                {'params': [p for p in model.features.parameters() if p.requires_grad], 'lr': .00003},
            ], weight_decay=.01)
        model.eval()
        model.head.train()
        for batch in torch.randperm(len(x)).split(BATCH):
            images = augment(x[batch].cuda())
            with torch.autocast('cuda', dtype=torch.float16):
                loss = (loss_fn(model(normalized(images)), y[batch].cuda()) * fit_weights[batch].cuda()).mean()
            optimizer.zero_grad()
            scaler.scale(loss).backward()
            scaler.unscale_(optimizer)
            nn.utils.clip_grad_norm_(model.parameters(), 5.)
            scaler.step(optimizer)
            scaler.update()
        scores = probabilities(model, xc, BATCH)
        log_loss = float((-scores[torch.arange(len(yc)), yc].clamp_min(1e-10).log() * cal_weights).mean())
        history.append({'epoch': epoch, 'calibration_weighted_loss': log_loss,
                        'calibration_correct': int((scores.argmax(1) == yc).sum())})
        print(json.dumps(history[-1]), flush=True)
        if epoch >= WARMUP + 8 and (best is None or log_loss < best[0]):
            best = log_loss, {key: value.detach().cpu().clone() for key, value in model.state_dict().items()}, epoch
    model.load_state_dict(best[1])
    p = probabilities(model, xc, BATCH).numpy()
    labels = yc.numpy()
    gates = {
        'closed': min(.9999, max(.95, float(p[labels != 0, 0].max()) + .01)),
        'open': min(.9999, max(.85, float((1 - p[labels == 0, 0]).max()) + .01)),
        'clear': min(.9999, max(.5, float(p[labels != 1, 1].max()) + .02)),
    }
    return model.cpu().eval(), xc[:6], gates, history, best[2]


def export(output, model, examples, gates, scene_id):
    import onnxruntime as ort

    weights, graph = output / 'weights.pt', output / 'network.onnx'
    torch.save(model.state_dict(), weights)
    width, height = SIZE
    torch.onnx.export(model, torch.zeros(len(ROIS), 3, height, width), str(graph),
                      input_names=['images'], output_names=['logits'], opset_version=18, dynamo=False)
    options = ort.SessionOptions()
    options.intra_op_num_threads = 2
    options.inter_op_num_threads = 1
    session = ort.InferenceSession(str(graph), options, providers=['CPUExecutionProvider'])
    maximum_error = 0.
    for example in examples:
        tensor = normalized(example.unsqueeze(0))
        with torch.inference_mode():
            expected = model(tensor).numpy()
        actual = session.run(['logits'], {'images': tensor.numpy()})[0]
        np.testing.assert_allclose(expected, actual, atol=.0002, rtol=.0002)
        maximum_error = max(maximum_error, float(np.abs(expected - actual).max()))
    raw = graph.read_bytes()
    graph_sha256 = digest(raw)
    now = datetime.now(timezone.utc)
    model_id = f"garage-joint-large-{now:%Y%m%dT%H%M%SZ}-{graph_sha256[:12]}"
    bundle = {'schema_version': 3, 'feature_schema': FEATURE_SCHEMA, 'model_id': model_id,
              'trained_at': now.isoformat(), 'scene_id': scene_id, 'input': INPUT,
              'classes': list(CLASSES), 'thresholds': gates, 'onnx_sha256': graph_sha256,
              'onnx_base64': base64.b64encode(raw).decode('ascii')}
    save(output / 'candidate.json', bundle)
    return {'model_id': model_id, 'trained_at': bundle['trained_at'], 'gate': gates,
            'onnx_sha256': graph_sha256, 'weights_sha256': digest(weights.read_bytes()),
            'onnx_parity_error': maximum_error, 'parameters': sum(p.numel() for p in model.parameters())}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--manifest', type=Path, required=True)
    parser.add_argument('--manifest-sha256', required=True)
    parser.add_argument('--output', type=Path)
    parser.add_argument('--scene-id')
    parser.add_argument('--pretrained-cache', type=Path, default=ROOT / 'data/models/embedding-v1/pretrained-cache')
    parser.add_argument('--check-only', action='store_true', help='Validate hashes, splits, labels and visibility without training.')
    args = parser.parse_args()
    if not args.check_only and (args.output is None or not args.scene_id or len(args.scene_id) > 200):
        parser.error('Fitting requires --output and a scene ID of 1–200 characters.')
    if not args.check_only and args.output.exists():
        raise FileExistsError('Choose a new directory for candidate artifacts.')
    if PILLOW_VERSION != '10.2.0':
        raise ValueError('Use the Pi-matched Pillow 10.2.0 preprocessing environment.')
    rows = read_manifest(args.manifest, args.manifest_sha256.lower())
    fit, calibration = (prepare(rows, split) for split in ('fit', 'calibration'))
    counts = {'fit': fit[3], 'calibration': calibration[3]}
    print(json.dumps(counts, indent=2), flush=True)
    if args.check_only:
        return
    if not torch.cuda.is_available():
        raise RuntimeError('This recipe requires CUDA.')
    torch.set_num_threads(2)
    torch.hub.set_dir(str(args.pretrained_cache))
    random.seed(SEED)
    np.random.seed(SEED)
    torch.manual_seed(SEED)
    torch.cuda.manual_seed_all(SEED)
    args.output.mkdir(parents=True)
    save(args.output / 'plan.json', {'manifest_sha256': args.manifest_sha256.lower(),
         'seed': SEED, 'batch': BATCH, 'warmup_epochs': WARMUP, 'fine_tune_epochs': FINE_TUNE,
         'partitions': counts, 'source_sha256': {name: digest(path.read_bytes()) for name, path in {
             'trainer': Path(__file__), 'shared_training': ROOT / 'tools/train_mobilenet.py',
             'runtime': ROOT / 'capture_service/joint_scene.py',
             'preprocessing': ROOT / 'capture_service/mobilenet_head.py',
         }.items()}})
    model, examples, gates, history, epoch = train(fit, calibration)
    evidence = export(args.output, model, examples, gates, args.scene_id)
    save(args.output / 'fit.json', {**evidence, 'history': history, 'epoch': epoch, 'partitions': counts,
         'fit_ids': [row['id'] for row in fit[0]], 'calibration_ids': [row['id'] for row in calibration[0]],
         'gpu': torch.cuda.get_device_name(), 'plan_sha256': digest((args.output / 'plan.json').read_bytes())})


if __name__ == '__main__':
    main()
