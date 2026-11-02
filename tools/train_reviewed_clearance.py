"""Fit the existing localized clearance head from a frozen desktop-review export.

Whole recording events stay together during development cross-validation.
Selection and final replay are explicitly reused-data evidence, not a new test.
"""
import argparse
from collections import Counter, defaultdict
from datetime import datetime, timezone
import hashlib
from io import BytesIO
import json
from pathlib import Path
import platform
import sys
import time

import numpy as np
import PIL
from PIL import Image, ImageEnhance, ImageFilter, features as pillow_features
from sklearn.model_selection import GroupKFold

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT/'capture_service'))
from spatial_clearance import SpatialClearanceClassifier, extract_features
from tools.train_spatial_clearance import build_training, encoded, estimator, export_model, metrics
from tools.lighting_augmentation import encoded_lighting_variants


def reviewed_open_rows(manifest):
    rows = []
    for item in manifest['items']:
        # The current overlay fields are authoritative. Imported labels/notes
        # can describe the older assistant annotation and must never win here.
        if (item.get('review_status') != 'reviewed' or item.get('door_state') != 'open'
                or item.get('clearance') not in ('clear', 'blocked')):
            continue
        row = dict(item, expected_state='open_'+item['clearance'])
        row['path'] = item.get('path') or item['image_path']
        data = Path(row['path']).read_bytes()
        expected_hash = item.get('image_sha256', item.get('id'))
        if hashlib.sha256(data).hexdigest() != expected_hash:
            raise ValueError('Capture differs from frozen review hash: '+str(row['id']))
        rows.append(row)
    if {r['expected_state'] for r in rows} != {'open_clear', 'open_blocked'}:
        raise ValueError('Reviewed open images must contain both clearance classes.')
    return rows


def event_class_weights(provenance, original_weights):
    """Equal total weight per represented event/class cell, then per class."""
    totals = defaultdict(float)
    cells = defaultdict(set)
    for row, weight in zip(provenance, original_weights):
        totals[(row['event_id'], int(row['label']))] += weight
        cells[int(row['label'])].add(row['event_id'])
    result = np.asarray([weight/totals[(row['event_id'], int(row['label']))]
                         /len(cells[int(row['label'])])
                         for row, weight in zip(provenance, original_weights)])
    return result*len(result)/result.sum()


def extra_photos(data, lighting_profile='baseline'):
    with Image.open(BytesIO(data)) as source:
        image = source.convert('RGB')
    yield 'brightness_0.45', encoded(ImageEnhance.Brightness(image).enhance(.45))
    yield 'blur_1.2', encoded(image.filter(ImageFilter.GaussianBlur(1.2)))
    if lighting_profile == 'garage-v2':
        yield from encoded_lighting_variants(data)
    elif lighting_profile != 'baseline':
        raise ValueError('Unknown lighting augmentation profile.')


def make_features(rows, seed, lighting_profile='baseline', lighting_weight=.35):
    x, y, weights, provenance, _ = build_training(rows, augment=True, seed=seed)
    additions, labels, added_provenance, added_weights = [], [], [], []
    for row in rows:
        label = int(row['expected_state'] == 'open_blocked')
        for name, data in extra_photos(Path(row['path']).read_bytes(), lighting_profile):
            additions.append(extract_features(data)); labels.append(label)
            # Keep genuine sources and the original mild transforms dominant.
            # Strong directional-light simulations have less reliable visibility.
            added_weights.append(1. if name in ('brightness_0.45', 'blur_1.2') else lighting_weight)
            added_provenance.append({'source_id': row['id'], 'event_id': row['event_id'],
                                     'augmentation': name, 'label': label})
    return (np.vstack([x, additions]), np.r_[y, labels],
            np.r_[weights, added_weights], provenance+added_provenance)


def runtime_scores(runtime, x):
    return np.asarray([runtime.score_features(row) for row in x])


def predictions(rows, scores, thresholds, **extra):
    output = []
    for row, score in zip(rows, scores):
        state = ('open_clear' if score <= thresholds['clear_max'] else
                 'open_blocked' if score >= thresholds['blocked_min'] else 'unknown')
        output.append({'id': row['id'], 'path': row['path'], 'event_id': row['event_id'],
                       'filename': row['filename'], 'expected': row['expected_state'],
                       'state': state, 'blocked_score': float(score),
                       'reviewed_by': row.get('reviewed_by'), **extra})
    return output


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--manifest', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--seed', type=int, default=20261107)
    parser.add_argument('--features-only', action='store_true', help='Build the verified feature cache without fitting candidate models.')
    parser.add_argument('--lighting-profile', choices=('baseline', 'garage-v2'), default='baseline')
    parser.add_argument('--lighting-weight', type=float, default=.35)
    args = parser.parse_args()
    if not 0 < args.lighting_weight <= 1:
        parser.error('--lighting-weight must be greater than zero and at most one.')
    started = time.monotonic(); raw = args.manifest.read_bytes(); manifest = json.loads(raw)
    rows = reviewed_open_rows(manifest)
    args.output.mkdir(parents=True, exist_ok=True)
    cache = args.output/'fitting-features.npz'
    provenance_path = args.output/'augmentation-provenance.json'
    environment = {'python': platform.python_version(), 'numpy': np.__version__,
                   'pillow': PIL.__version__, 'jpeg': pillow_features.version('jpg'),
                   'libjpeg_turbo': pillow_features.version('libjpeg_turbo')}
    sources = b''.join((ROOT/'tools'/name).read_bytes() for name in
                       ('train_reviewed_clearance.py', 'train_spatial_clearance.py', 'lighting_augmentation.py'))
    signature = hashlib.sha256(raw+sources+args.lighting_profile.encode()+str(args.seed).encode()+str(args.lighting_weight).encode()
                               +json.dumps(environment, sort_keys=True).encode()).hexdigest()
    signature_path = args.output/'feature-cache-signature.txt'
    if cache.exists() and signature_path.exists() and signature_path.read_text() == signature:
        with np.load(cache) as stored: x, y, base_weights = stored['x'], stored['y'], stored['weights']
        provenance = json.loads(provenance_path.read_text())
    else:
        x, y, base_weights, provenance = make_features(rows, args.seed, args.lighting_profile, args.lighting_weight)
        np.savez_compressed(cache, x=x, y=y, weights=base_weights)
        provenance_path.write_text(json.dumps(provenance, indent=2))
        signature_path.write_text(signature)
    print(json.dumps({'stage': 'features_ready', 'examples': len(y), 'real_rows': len(rows)}), flush=True)
    if args.features_only:
        (args.output/'feature-cache-report.json').write_text(json.dumps({'training':{
            'manifest_sha256':hashlib.sha256(raw).hexdigest(),'preprocessing_environment':environment,
            'feature_source_sha256':hashlib.sha256((ROOT/'capture_service/spatial_clearance.py').read_bytes()).hexdigest(),
            'seed':args.seed,'lighting_profile':args.lighting_profile,'lighting_weight':args.lighting_weight,'real_rows':len(rows),'examples':len(y)}},indent=2))
        return
    source_index = {r['id']: i for i, r in enumerate(rows)}
    source_indices = np.asarray([source_index[r['source_id']] for r in provenance])
    original_positions = np.asarray([next(i for i, p in enumerate(provenance)
                                        if p['source_id'] == row['id'] and p['augmentation'] == 'original') for row in rows])
    evaluation_mask = np.asarray([p['augmentation'] != 'assumed_depth_occlusion' for p in provenance])
    events = np.asarray([r['event_id'] for r in rows]); real_y = np.asarray([r['expected_state'] == 'open_blocked' for r in rows])
    folds = list(GroupKFold(n_splits=min(4, len(set(events)))).split(np.zeros(len(rows)), real_y, events))
    experiments, candidates = [], []
    for kind, parameter in [('linear', .01), ('linear', .1), ('forest', 6), ('forest', 10), ('forest', 14)]:
        scores = np.full(len(y), np.nan); fold_info = []
        for fold, (train_rows, valid_rows) in enumerate(folds):
            fit_mask = np.isin(source_indices, train_rows)
            test_mask = np.isin(source_indices, valid_rows) & evaluation_mask
            assert not set(events[train_rows]) & set(events[valid_rows])
            mean = x[fit_mask].mean(0); scale = np.maximum(x[fit_mask].std(0), .05)
            fit_provenance = [p for p, used in zip(provenance, fit_mask) if used]
            weights = event_class_weights(fit_provenance, base_weights[fit_mask])
            model = estimator(kind, parameter).set_params(class_weight=None).fit((x[fit_mask]-mean)/scale, y[fit_mask], sample_weight=weights)
            scores[test_mask] = model.predict_proba((x[test_mask]-mean)/scale)[:, 1]
            fold_info.append({'fold': fold, 'train_events': sorted(set(events[train_rows])),
                              'validation_events': sorted(set(events[valid_rows]))})
        used = evaluation_mask
        choices = []
        for clear_max in (.05, .1, .15, .2, .25, .3, .35, .4):
            for blocked_min in (.5, .6, .7):
                counts = metrics(y[used], scores[used], clear_max, blocked_min)
                original_counts = metrics(real_y, scores[original_positions], clear_max, blocked_min)
                # A blocked unknown is a warning, not a false clear. Among
                # usable candidates, prioritize avoiding false clear decisions.
                # Reject the degenerate zero-clear-acceptance "solution" rather
                # than rewarding an estimator that always withholds clearance.
                usable = original_counts['clear_accepted'] >= .25*original_counts['clear_count']
                objective = (not usable, original_counts['false_clear'], counts['false_clear'],
                             -counts['clear_accepted'], counts['blocked_unknown'], counts['false_warning'])
                choices.append((objective, clear_max, blocked_min, counts))
        objective, clear_max, blocked_min, counts = min(choices)
        original_counts = metrics(real_y, scores[original_positions], clear_max, blocked_min)
        entry = {'kind': kind, 'parameter': parameter, 'thresholds': {'clear_max': clear_max, 'blocked_min': blocked_min},
                 'cross_validation_transforms': counts, 'cross_validation_originals': original_counts,
                 'objective': list(objective), 'folds': fold_info}
        experiments.append(entry); candidates.append((objective, kind != 'linear', parameter, entry, scores))
        print(json.dumps({'stage': 'candidate', **{k: v for k, v in entry.items() if k != 'folds'}}), flush=True)
    _, _, _, selection, cv_scores = min(candidates, key=lambda c: c[:3])
    kind, parameter, thresholds = selection['kind'], selection['parameter'], selection['thresholds']
    mean = x.mean(0); scale = np.maximum(x.std(0), .05)
    weights = event_class_weights(provenance, base_weights)
    fitted = estimator(kind, parameter).set_params(class_weight=None).fit((x-mean)/scale, y, sample_weight=weights)
    training = {'manifest': str(args.manifest.resolve()), 'manifest_sha256': hashlib.sha256(raw).hexdigest(),
                'preprocessing_environment': environment,
                'review_export_sha256': manifest['review_export_sha256'],
                'trainer_sha256': hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
                'feature_source_sha256': hashlib.sha256((ROOT/'capture_service/spatial_clearance.py').read_bytes()).hexdigest(),
                'seed': args.seed, 'lighting_profile':args.lighting_profile,
                'lighting_weight':args.lighting_weight,
                'selected_kind': kind, 'selected_parameter': parameter,
                'real_fit_counts': dict(Counter(r['expected_state'] for r in rows)),
                'human_review_fit_counts': dict(Counter(r['expected_state'] for r in rows if r.get('reviewed_by') == 'user')),
                'fit_events': sorted(set(events)), 'fitting_examples_including_augmentation': len(y),
                'weight_policy': 'Equal total per event/class cell, then per class; each source and all its augmentations remain in one CV fold.',
                'selection_policy': 'Require at least 25% held-event original clear acceptance; then prioritize original false clears, transformed false clears, and clear coverage. This avoids selecting an always-unknown model.',
                'fit': 'Final refit on all reviewed strict-open rows. Cross-validation tunes configuration and thresholds; no independent real holdout remains.',
                'label_policy': manifest['label_policy'],
                'limitations': ['One fixed camera and limited recording events; synthetic occlusions assume physical placement.',
                                'Closed dusk captures are excluded from clearance fitting; closed is never a clear-path label.',
                                'Cross-validation and transformed source images are reused development evidence.',
                                'No reserved future 120-case protocol or frozen 100-obstacle case images were opened by this trainer.']}
    payload = export_model(fitted, kind, mean, scale, thresholds, training)
    payload['model_id'] = args.output.name+'-'+datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')
    runtime = SpatialClearanceClassifier.from_dict(payload)
    parity_indices = np.linspace(0, len(x)-1, min(100, len(x))).astype(int)
    np.testing.assert_allclose(runtime_scores(runtime, x[parity_indices]),
                               fitted.predict_proba((x[parity_indices]-mean)/scale)[:, 1], atol=1e-8)
    output = args.output/'refit-all-model.json'
    output.write_text(json.dumps(payload, allow_nan=False, separators=(',', ':'))+'\n')
    final_scores = runtime_scores(runtime, x)
    all_counts = metrics(real_y, final_scores[original_positions], **thresholds)
    human_indices = np.asarray([i for i, r in enumerate(rows) if r.get('reviewed_by') == 'user'])
    human_counts = metrics(real_y[human_indices], final_scores[original_positions[human_indices]], **thresholds)
    transformed_counts = metrics(y[evaluation_mask], final_scores[evaluation_mask], **thresholds)
    # Do not publish a candidate that already contradicts the recorded labels.
    checks = {'zero_recorded_false_clear': all_counts['false_clear'] == 0,
              'all_recorded_clear_accepted': all_counts['clear_accepted'] == all_counts['clear_count'],
              'zero_human_false_clear': human_counts['false_clear'] == 0,
              'zero_transformed_false_clear': transformed_counts['false_clear'] == 0,
              'useful_transformed_clear_coverage': transformed_counts['clear_accepted'] >= .85*transformed_counts['clear_count']}
    cv_rows = predictions(rows, cv_scores[original_positions], thresholds, evidence='event-separated development; configuration/threshold selection uses these scores')
    report = {'model_id': payload['model_id'], 'trained_at': payload['trained_at'], 'training': training,
              'bytes': output.stat().st_size, 'model_sha256': hashlib.sha256(output.read_bytes()).hexdigest(),
              'selection': selection, 'experiments': experiments, 'checks': checks, 'all_checks_passed': all(checks.values()),
              'evaluations': {'event_cross_validation': {'metrics': selection['cross_validation_originals'], 'predictions': cv_rows},
                              'event_cross_validation_transforms': {'metrics': selection['cross_validation_transforms']},
                              'fit_all_replay_in_sample': {'metrics': all_counts, 'predictions': predictions(rows, final_scores[original_positions], thresholds)},
                              'fit_human_replay_in_sample': {'metrics': human_counts, 'predictions': predictions([rows[i] for i in human_indices], final_scores[original_positions[human_indices]], thresholds)},
                              'fit_source_transform_regression': {'metrics': transformed_counts}},
              'limitations': training['limitations'], 'elapsed_seconds': time.monotonic()-started}
    (args.output/'training-report.json').write_text(json.dumps(report, indent=2, allow_nan=False)+'\n')
    print(json.dumps({k: report[k] for k in ('model_id', 'model_sha256', 'bytes', 'checks', 'all_checks_passed', 'elapsed_seconds')}, indent=2), flush=True)
    print(json.dumps({'cross_validation': selection['cross_validation_originals'], 'final_replay': all_counts,
                      'human_replay': human_counts, 'transforms': transformed_counts}), flush=True)
    if not all(checks.values()):
        raise SystemExit('Recorded/transform checks failed; candidate must not deploy.')


if __name__ == '__main__':
    main()
