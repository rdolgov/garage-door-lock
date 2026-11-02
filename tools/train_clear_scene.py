"""Fit a preregistered positive-only clear scene; no obstacle fitting/tuning.

The only project data touched before artifact freeze are fit_clear and
calibrate_clear. Every obstacle/legacy simulation result is evaluated afterward
and must be reported as development, without choosing new parameters from it.
"""
import argparse
from collections import Counter
from datetime import datetime, timezone
import hashlib
from io import BytesIO
import json
from pathlib import Path
import random
import sys
import time

import numpy as np
from PIL import Image, ImageDraw, ImageEnhance, ImageFilter
from sklearn.svm import OneClassSVM

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT/'capture_service'))
from clear_scene import ClearSceneClassifier, MODEL_SCHEMA, FEATURE_SCHEMA, DESCRIPTOR_SCHEMA, FEATURE_COUNT, INPUT, extract_features


def encoded(image, quality=93):
    buffer = BytesIO(); image.save(buffer, 'JPEG', quality=quality)
    return buffer.getvalue()


def clear_lighting(data, rng):
    yield 'original', data
    with Image.open(BytesIO(data)) as source:
        image = source.convert('RGB')
    for factor in (.65, .8, 1.2, 1.4):
        yield 'brightness_'+str(factor), encoded(ImageEnhance.Brightness(image).enhance(factor))
    for factor in (.7, 1.3):
        yield 'contrast_'+str(factor), encoded(ImageEnhance.Contrast(image).enhance(factor))
    yield 'jpeg35', encoded(image, 35)
    yield 'downsample_half', encoded(image.resize((360, 640)).resize(image.size))
    original = np.asarray(image, dtype=np.float64)
    for index in range(12):
        mask = Image.new('L', image.size)
        draw = ImageDraw.Draw(mask)
        cx, cy = rng.randint(0, 720), rng.randint(350, 1200)
        rx, ry = rng.randint(180, 550), rng.randint(180, 500)
        depth = rng.randint(35, 95)
        draw.ellipse((cx-rx, cy-ry, cx+rx, cy+ry), fill=depth)
        mask = mask.filter(ImageFilter.GaussianBlur(70))
        attenuation = 1-np.asarray(mask, dtype=np.float64)/255
        changed = Image.fromarray(np.clip(original*attenuation[:, :, None], 0, 255).astype(np.uint8))
        yield 'smooth_shadow_'+str(index), encoded(changed)


def eval_rows(runtime, rows):
    results = []
    for row in rows:
        prediction = runtime.predict(Path(row['path']).read_bytes())
        results.append({'id': row.get('id'), 'event_id': row.get('event_id'), 'path': row['path'],
                        'expected': row.get('expected_state'), **prediction})
    clear = [r for r in results if r['expected'] == 'open_clear']
    blocked = [r for r in results if r['expected'] == 'open_blocked']
    return {'counts': dict(Counter(r['state'] for r in results)),
            'clear_count': len(clear), 'clear_accepted': sum(r['is_clear'] for r in clear),
            'false_warning_or_unconfirmed_clear': sum(not r['is_clear'] for r in clear),
            'blocked_count': len(blocked), 'false_clear': sum(r['is_clear'] for r in blocked),
            'blocked_anomaly': sum(r['state'] == 'anomaly' for r in blocked),
            'blocked_unconfirmed': sum(r['state'] == 'unconfirmed' for r in blocked), 'predictions': results}


def summary(report):
    return {key: value for key, value in report.items() if key != 'predictions'}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--protocol', type=Path, default=ROOT/'data/training-clear-only-v1/protocol-manifest.json')
    parser.add_argument('--output', type=Path, default=ROOT/'data/models/clear-scene-v1')
    parser.add_argument('--seed', type=int, default=20261108)
    args = parser.parse_args()
    if (args.output/'clear-scene-model.json').exists() or (args.output/'report.json').exists():
        raise ValueError('Output already contains a frozen experiment; choose a new version directory.')
    started = time.monotonic()
    protocol_bytes = args.protocol.read_bytes(); protocol = json.loads(protocol_bytes)
    fitting, calibration = protocol['fit_clear'], protocol['calibrate_clear']
    if len(fitting) != 14 or len(calibration) != 6 or any(r['expected_state'] != 'open_clear' for r in fitting+calibration):
        raise ValueError('Frozen protocol requires 14 fit CLEAR and 6 calibration CLEAR images only.')
    if {r['event_id'] for r in fitting} & {r['event_id'] for r in calibration}:
        raise ValueError('Clear fitting/calibration events overlap.')
    rng = random.Random(args.seed)
    features, provenance, originals = [], [], []
    for row in fitting:
        data = Path(row['path']).read_bytes()
        if hashlib.sha256(data).hexdigest() != row['image_sha256']:
            raise ValueError('Fitting clear image checksum changed.')
        for name, augmented in clear_lighting(data, rng):
            if name == 'original':
                originals.append(len(features))
            features.append(extract_features(augmented))
            provenance.append({'source_id': row['id'], 'event_id': row['event_id'], 'label': 'clear',
                               'augmentation': name, 'image_sha256': hashlib.sha256(augmented).hexdigest()})
    x = np.asarray(features)
    center, scale = x.mean(axis=0), np.maximum(x.std(axis=0), .05)
    z = (x-center)/scale
    original_z = z[originals]
    pairwise_squared = np.sum((original_z[:, None, :]-original_z[None, :, :])**2, axis=2)
    nonzero_pairs = pairwise_squared[np.triu_indices(len(original_z), 1)]
    nonzero_pairs = nonzero_pairs[nonzero_pairs > 1e-9]
    gamma = 1/max(float(np.median(nonzero_pairs)), 1.)
    svm = OneClassSVM(kernel='rbf', gamma=gamma, nu=.05, tol=1e-5, cache_size=256).fit(z)
    coefficients = svm.dual_coef_[0]
    positive_total = float(coefficients.sum())
    weights = coefficients/positive_total
    training = {'approach': 'clear_only', 'protocol': str(args.protocol.resolve()),
                'protocol_sha256': hashlib.sha256(protocol_bytes).hexdigest(),
                'fit_label': 'clear', 'fit_originals': 14, 'fit_augmented_count': len(x),
                'fit_ids': [r['id'] for r in fitting], 'fit_events': sorted({r['event_id'] for r in fitting}),
                'calibration_label': 'clear', 'calibration_originals': 6,
                'calibration_ids': [r['id'] for r in calibration],
                'calibration_events': sorted({r['event_id'] for r in calibration}),
                'seed': args.seed, 'nu': .05, 'gamma_rule': '1 / median squared distance between fit-clear originals after clear-only normalization.',
                'score_rule': 'Positive normalized OneClassSVM dual-weighted RBF kernel average, in [0,1]; not a probability.',
                'threshold_rule': '5th percentile of exactly six original reviewed CLEAR calibration similarity scores; anomaly band = .8 * clear_min.',
                'obstacle_labels_used_for_fitting_or_tuning': False,
                'feature_source_sha256': hashlib.sha256((ROOT/'capture_service/spatial_clearance.py').read_bytes()).hexdigest(),
                'trainer_source_sha256': hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
                'limitations': ['Only14 reviewed clear frames and6 calibration clear frames from one camera/daylight session.',
                                'Similarity is appearance normality, not proof that the physical swept volume is empty.',
                                'Lighting/shadow augmentation contains no physical objects and no obstacle labels.',
                                'All obstacle, old90 and old100 evaluations occur after artifact freeze and are development only.']}
    payload = {'schema_version': 1, 'model_schema': MODEL_SCHEMA, 'feature_schema': FEATURE_SCHEMA,
               'descriptor_schema': DESCRIPTOR_SCHEMA, 'normal_label': 'clear', 'input': dict(INPUT),
               'model_id': 'clear-scene-'+datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ'),
               'trained_at': datetime.now(timezone.utc).isoformat(), 'center': center.tolist(), 'scale': scale.tolist(),
               'support_vectors': svm.support_vectors_.tolist(), 'support_weights': weights.tolist(), 'gamma': gamma,
               'thresholds': {'clear_min': .5, 'anomaly_max': .4}, 'training': training}
    runtime = ClearSceneClassifier.from_dict(payload)
    np.testing.assert_allclose([runtime.score_features(row) for row in x[:20]], svm.score_samples(z[:20])/positive_total, atol=1e-8)
    calibration_scores = []
    for row in calibration:
        data = Path(row['path']).read_bytes()
        if hashlib.sha256(data).hexdigest() != row['image_sha256']:
            raise ValueError('Calibration clear image checksum changed.')
        calibration_scores.append(runtime.score_features(extract_features(data)))
    clear_min = float(np.quantile(calibration_scores, .05))
    payload['thresholds'] = {'clear_min': clear_min, 'anomaly_max': .8*clear_min}
    runtime = ClearSceneClassifier.from_dict(payload)
    args.output.mkdir(parents=True, exist_ok=True)
    model_path = args.output/'clear-scene-model.json'
    serialized = json.dumps(payload, separators=(',', ':'), allow_nan=False)+'\n'
    if len(serialized.encode()) > 23*1024*1024:
        raise ValueError('Candidate too large for 24MiB composite budget.')
    model_path.write_text(serialized, encoding='utf-8')
    frozen_sha = hashlib.sha256(model_path.read_bytes()).hexdigest()
    # FIRST access to obstacle/evaluation records; artifact and thresholds fixed.
    cases = protocol['cases']
    strict_open = [r for r in cases if r['binary_hard_truth']]
    validation_probe_ids = set(protocol['evaluate_after_freeze']['blocked_validation_ids'])
    challenge_ids = set(protocol['evaluate_after_freeze']['strict_binary_challenge_ids'])
    evaluations = {'fit_clear': eval_rows(runtime, fitting), 'calibration_clear': eval_rows(runtime, calibration),
                   'strict_open_development': eval_rows(runtime, strict_open),
                   'blocked_validation_development': eval_rows(runtime, [r for r in strict_open if r['id'] in validation_probe_ids]),
                   'challenge_development': eval_rows(runtime, [r for r in strict_open if r['id'] in challenge_ids])}
    for bank in ('development', 'heldout'):
        manifest_path = ROOT/'data/audit/frozen-cases-v1'/bank/'manifest.json'
        manifest = json.loads(manifest_path.read_text())
        rows = [{'id': r['case_id'], 'event_id': 'consumed-synthetic-'+bank,
                 'path': str(manifest_path.parent/r['image']), 'expected_state': r['expected']}
                for r in manifest['cases'] if r['expected'] in ('open_clear', 'open_blocked')]
        evaluations['consumed_'+bank+'_synthetics'] = eval_rows(runtime, rows)
    report = {'model': str(model_path.resolve()), 'model_sha256': frozen_sha, 'model_bytes': model_path.stat().st_size,
              'metadata': runtime.metadata(), 'calibration_scores': calibration_scores,
              'thresholds': payload['thresholds'], 'evaluations': evaluations,
              'elapsed_seconds': time.monotonic()-started,
              'new120_generated_or_read': False, 'evaluation_note': 'No obstacle labels fit or tune this frozen model; post-freeze obstacle reports are development evidence only.'}
    (args.output/'report.json').write_text(json.dumps(report, indent=2, allow_nan=False)+'\n', encoding='utf-8')
    (args.output/'clear-augmentation-provenance.json').write_text(json.dumps(provenance, indent=2)+'\n', encoding='utf-8')
    print(json.dumps({'model': str(model_path.resolve()), 'model_sha256': frozen_sha, 'model_bytes': report['model_bytes'],
                      'support_vectors': len(weights), 'thresholds': payload['thresholds'],
                      'evaluations': {name: summary(value) for name, value in evaluations.items()},
                      'elapsed_seconds': report['elapsed_seconds']}, indent=2))


if __name__ == '__main__':
    main()
