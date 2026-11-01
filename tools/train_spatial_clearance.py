"""Train offline localized clearance candidates on frozen reviewed event splits.

Only train-source images create fitting augmentation. Validation events select
configuration/thresholds. Challenge events are scored once after selection.
Optional refit-all is a distinct, explicitly in-sample artifact. Frozen heldout
synthetic cases are never opened by this tool.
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
from PIL import Image, ImageDraw, ImageEnhance
from sklearn.ensemble import ExtraTreesClassifier
from sklearn.linear_model import LogisticRegression

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT/'capture_service'))
from spatial_clearance import FEATURE_SCHEMA, FEATURE_COUNT, INPUT, SpatialClearanceClassifier, extract_features


def encoded(image, quality=93):
    stream = BytesIO(); image.save(stream, 'JPEG', quality=quality)
    return stream.getvalue()


def photo_variants(data):
    yield 'original', data
    with Image.open(BytesIO(data)) as source:
        image = source.convert('RGB')
    for factor in (.7, 1.3):
        yield 'brightness_'+str(factor), encoded(ImageEnhance.Brightness(image).enhance(factor))
        yield 'contrast_'+str(factor), encoded(ImageEnhance.Contrast(image).enhance(factor))
    yield 'jpeg35', encoded(image, 35)
    yield 'reduced_resolution', encoded(image.resize((360, 640)).resize(image.size))


def occlusion(image, rng, inside):
    """Assumed-depth training counterfactual, not surveyed physical ground truth."""
    image = image.copy()
    draw = ImageDraw.Draw(image)
    color = tuple(rng.randint(25, 225) for _ in range(3))
    kind = rng.choice(('box', 'bar', 'person', 'wheel'))
    bottom = rng.randint(930, 1230)
    center = round(351 + (bottom-843)*(255-351)/(1280-843)) + rng.randint(-10, 10) if inside else rng.randint(40, 130)
    if kind == 'box':
        width, height = rng.randint(25, 165), rng.randint(25, 220)
        bounds = (center-width//2, bottom-height, center+width//2, bottom)
        draw.rectangle(bounds, fill=color)
    elif kind == 'bar':
        width, height = rng.randint(80, 260), rng.randint(8, 65)
        y = rng.randint(820, 1120)
        if inside:
            jitter = center-round(351 + (bottom-843)*(255-351)/(1280-843))
            center = round(351 + (y+height-843)*(255-351)/(1280-843)) + jitter
        bottom = y+height
        bounds = (center-width//2, y, center+width//2, bottom)
        draw.rounded_rectangle(bounds, radius=4, fill=color)
    elif kind == 'person':
        height, width = rng.randint(370, 590), rng.randint(32, 75)
        head = bottom-height+25; shoulder = head+65; waist = bottom-175
        draw.ellipse((center-width//3, head-width//3, center+width//3, head+width//3), fill=color)
        draw.rectangle((center-width//2, shoulder, center+width//2, waist), fill=color)
        draw.line((center-width//2, shoulder, center-width, waist-20), fill=color, width=16)
        draw.line((center+width//2, shoulder, center+width, waist-20), fill=color, width=16)
        draw.line((center-12, waist, center-22, bottom), fill=color, width=20)
        draw.line((center+12, waist, center+22, bottom), fill=color, width=20)
        bounds = (center-width-8, head-width//3, center+width+8, bottom+10)
    else:
        radius = rng.randint(36, 90)
        y = bottom-radius
        draw.ellipse((center-radius, y-radius, center+radius, y+radius), outline=color, width=rng.randint(5, 13))
        draw.line((center-radius, y, center+radius, y), fill=color, width=4)
        draw.line((center, y-radius, center, y+radius), fill=color, width=4)
        bounds = (center-radius, y-radius, center+radius, y+radius)
    assumed_plane_x = round(351 + (bottom-843)*(255-351)/(1280-843))
    intersects_anchor = bounds[0] <= assumed_plane_x <= bounds[2]
    if inside and not intersects_anchor:
        raise ValueError('Synthetic positive misses its assumed anchor plane.')
    return image, {'kind': kind, 'inside_assumption': inside, 'color': list(color),
                   'bottom': bottom, 'center': center, 'bbox': list(bounds),
                   'anchor': {'x': center, 'y': bottom}, 'assumed_plane_x_at_anchor_y': assumed_plane_x,
                   'bbox_intersects_assumed_anchor_plane': intersects_anchor}


def build_training(rows, *, augment, seed):
    features, labels, weights, provenance = [], [], [], []
    rng = random.Random(seed)
    previews = []
    for row in rows:
        source = Path(row['path']).read_bytes()
        y = int(row['expected_state'] == 'open_blocked')
        variants = list(photo_variants(source)) if augment else [('original', source)]
        for name, data in variants:
            features.append(extract_features(data)); labels.append(y); weights.append(4. if name == 'original' else 1.)
            provenance.append({'source_id': row['id'], 'event_id': row['event_id'], 'augmentation': name, 'label': y})
        if augment and y == 0:
            with Image.open(BytesIO(source)) as image:
                image = image.convert('RGB')
            for index in range(24):
                inside = index < 18
                changed, parameters = occlusion(image, rng, inside)
                data = encoded(changed)
                features.append(extract_features(data)); labels.append(int(inside)); weights.append(.6)
                provenance.append({'source_id': row['id'], 'event_id': row['event_id'],
                                   'augmentation': 'assumed_depth_occlusion', 'label': int(inside), **parameters})
                if len(previews) < 24:
                    previews.append((data, f'{row["id"]} {parameters["kind"]} {"assumed block" if inside else "outside"}'))
    return np.asarray(features), np.asarray(labels), np.asarray(weights), provenance, previews


def metrics(labels, probabilities, clear_max, blocked_min):
    states = np.where(probabilities <= clear_max, 0, np.where(probabilities >= blocked_min, 1, -1))
    positive, negative = labels == 1, labels == 0
    return {'clear_count': int(negative.sum()), 'blocked_count': int(positive.sum()),
            'false_clear': int(np.sum(positive & (states == 0))),
            'blocked_unknown': int(np.sum(positive & (states == -1))),
            'blocked_warned': int(np.sum(positive & (states == 1))),
            'false_warning': int(np.sum(negative & (states == 1))),
            'clear_unknown': int(np.sum(negative & (states == -1))),
            'clear_accepted': int(np.sum(negative & (states == 0)))}


def estimator(kind, parameter):
    if kind == 'linear':
        return LogisticRegression(C=parameter, class_weight='balanced', max_iter=700, random_state=17)
    return ExtraTreesClassifier(n_estimators=80, max_depth=int(parameter), min_samples_leaf=2,
                                max_features=.25, class_weight='balanced', n_jobs=4, random_state=17)


def export_model(model, kind, mean, scale, thresholds, training):
    payload = {'schema_version': 1, 'feature_schema': FEATURE_SCHEMA, 'input': dict(INPUT), 'kind': kind,
               'mean': mean.tolist(), 'scale': scale.tolist(), 'thresholds': thresholds,
               'model_id': 'spatial-'+datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ'),
               'trained_at': datetime.now(timezone.utc).isoformat(), 'training': training}
    if kind == 'linear':
        payload.update(weights=model.coef_[0].tolist(), bias=float(model.intercept_[0]))
    else:
        trees = []
        for component in model.estimators_:
            tree = component.tree_
            values = tree.value[:, 0, :]
            probabilities = values[:, 1] / values.sum(axis=1)
            trees.append({'feature': tree.feature.tolist(), 'threshold': tree.threshold.tolist(),
                          'left': tree.children_left.tolist(), 'right': tree.children_right.tolist(),
                          'blocked_probability': probabilities.tolist()})
        payload['trees'] = trees
    return payload


def score_rows(runtime, rows):
    results = []
    for row in rows:
        prediction = runtime.predict(Path(row['path']).read_bytes())
        results.append({'id': row['id'], 'event_id': row['event_id'], 'path': row['path'],
                        'expected': row['expected_state'], **prediction})
    labels = np.array([r['expected'] == 'open_blocked' for r in results])
    probabilities = np.array([r['blocked_score'] for r in results])
    return {'metrics': metrics(labels, probabilities, runtime.clear_max, runtime.blocked_min), 'predictions': results}


def save_previews(previews, path):
    sheet = Image.new('RGB', (6*150, 4*300), 'white')
    draw = ImageDraw.Draw(sheet)
    for index, (data, title) in enumerate(previews[:24]):
        with Image.open(BytesIO(data)) as image:
            image.thumbnail((150, 267))
            x, y = (index % 6)*150, (index // 6)*300
            sheet.paste(image, (x, y)); draw.text((x+2, y+269), title, fill='black')
    sheet.save(path, quality=90)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--manifest', type=Path, default=ROOT/'data/training-v5/split-manifest.json')
    parser.add_argument('--output', type=Path, default=ROOT/'data/models/spatial-v1')
    parser.add_argument('--seed', type=int, default=20261105)
    parser.add_argument('--refit-all', action='store_true')
    parser.add_argument('--challenge-is-development', action='store_true',
                        help='Challenge already inspected in an earlier experiment; report it as development.')
    args = parser.parse_args()
    started = time.monotonic()
    manifest_bytes = args.manifest.read_bytes(); manifest = json.loads(manifest_bytes)
    rows = [r for r in manifest['cases'] if r['binary_hard_truth']]
    splits = {name: [r for r in rows if r['split'] == name] for name in ('train', 'validation', 'challenge')}
    if any({r['expected_state'] for r in split} != {'open_clear', 'open_blocked'} for split in splits.values()):
        raise ValueError('Each strict-open event split must contain both classes.')
    event_sets = {name: {r['event_id'] for r in split} for name, split in splits.items()}
    if event_sets['train'] & event_sets['validation'] or event_sets['train'] & event_sets['challenge'] or event_sets['validation'] & event_sets['challenge']:
        raise ValueError('Whole events overlap between fit/calibration/challenge.')
    args.output.mkdir(parents=True, exist_ok=True)
    x, y, sample_weight, augmentation, previews = build_training(splits['train'], augment=True, seed=args.seed)
    mean, scale = x.mean(axis=0), np.maximum(x.std(axis=0), .05)
    z = (x-mean)/scale
    validation_features, validation_labels, _, _, _ = build_training(splits['validation'], augment=True, seed=args.seed+1)
    # Selection uses original+photometric validation views only; no added objects
    # from validation sources and no challenge images are used during selection.
    val_indices = []
    offset = 0
    for row in splits['validation']:
        val_indices.extend(range(offset, offset+7))
        offset += 7 + (24 if row['expected_state'] == 'open_clear' else 0)
    xv = (validation_features[val_indices]-mean)/scale; yv = validation_labels[val_indices]
    experiments = []
    best = None
    for kind, parameter in [('linear', .01), ('linear', .1), ('linear', 1.), ('forest', 6), ('forest', 12)]:
        model = estimator(kind, parameter).fit(z, y, sample_weight=sample_weight)
        probabilities = model.predict_proba(xv)[:, 1]
        candidates = []
        for clear_max in (.05, .1, .2, .3, .4):
            for blocked_min in (.5, .6, .7):
                counts = metrics(yv, probabilities, clear_max, blocked_min)
                objective = (counts['false_clear'], counts['blocked_unknown'], counts['false_warning'], counts['clear_unknown'])
                candidates.append((objective, clear_max, blocked_min, counts))
        objective, clear_max, blocked_min, counts = min(candidates)
        experiments.append({'kind': kind, 'parameter': parameter, 'validation_transforms': counts,
                            'clear_max': clear_max, 'blocked_min': blocked_min, 'objective': list(objective)})
        choice = (objective, 0 if kind == 'linear' else 1, parameter)
        if best is None or choice < best[0]:
            best = (choice, model, kind, parameter, {'clear_max': clear_max, 'blocked_min': blocked_min})
    _, model, kind, parameter, thresholds = best
    training = {'manifest': str(args.manifest.resolve()), 'manifest_sha256': hashlib.sha256(manifest_bytes).hexdigest(),
                'generator_version': 2, 'bar_geometry': 'Positive bar anchor uses its actual y+height; every positive bbox intersects its assumed anchor line.',
                'trainer_sha256': hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
                'feature_source_sha256': hashlib.sha256((ROOT/'capture_service/spatial_clearance.py').read_bytes()).hexdigest(),
                'seed': args.seed, 'events': {k: sorted(v) for k, v in event_sets.items()},
                'real_counts': {k: dict(Counter(r['expected_state'] for r in v)) for k, v in splits.items()},
                'fitting_examples_including_augmentation': len(y), 'fitting_counts': dict(Counter(map(int, y))),
                'selected_kind': kind, 'selected_parameter': parameter,
                'challenge_interpretation': 'Event-separated development; inspected during earlier model experiment.'
                if args.challenge_is_development else 'Event-separated challenge scored after fixed configuration selection; one camera/session, not physical safety validation.',
                'limitations': ['One fixed camera/daylight session; real physical door volume not surveyed.',
                                'Synthetic fitting occlusions assume depth/placement; no proof of physical clearance.',
                                'Validation events tune model/thresholds; challenge events scored only after selection.',
                                'No frozen heldout100 cases were opened. Not installed or connected to garage.']}
    payload = export_model(model, kind, mean, scale, thresholds, training)
    runtime = SpatialClearanceClassifier.from_dict(payload)
    # Verify the export against sklearn before any challenge interpretation.
    np.testing.assert_allclose([runtime.score_features(row) for row in x[:20]], model.predict_proba(z[:20])[:, 1], atol=1e-8)
    payload_path = args.output/'zero-shot-model.json'
    payload_path.write_text(json.dumps(payload, separators=(',', ':'), allow_nan=False)+'\n', encoding='utf-8')
    zero_shot_sha = hashlib.sha256(payload_path.read_bytes()).hexdigest()
    report = {'model_sha256': zero_shot_sha, 'experiments': experiments,
              'selection': {'kind': kind, 'parameter': parameter, 'thresholds': thresholds},
              'training': training, 'evaluation': {name: score_rows(runtime, group) for name, group in splits.items()}}
    # Development90 is inspected only after configuration and export are frozen.
    development = ROOT/'data/audit/frozen-cases-v1/development/manifest.json'
    dev = json.loads(development.read_text())
    dev_rows = [{'id': r['case_id'], 'event_id': 'synthetic-development-source-'+r['source'],
                 'path': str(development.parent/r['image']), 'expected_state': r['expected']}
                for r in dev['cases'] if r['expected'] in ('open_clear', 'open_blocked')]
    report['development90_open_only'] = score_rows(runtime, dev_rows)
    report['development90_note'] = 'Post-freeze development probe; includes challenge source images, not independent validation.'
    if args.refit_all:
        final_x, final_y, final_weight, final_provenance, final_previews = build_training(rows, augment=True, seed=args.seed+2)
        final_mean, final_scale = final_x.mean(0), np.maximum(final_x.std(0), .05)
        final_model = estimator(kind, parameter).fit((final_x-final_mean)/final_scale, final_y, sample_weight=final_weight)
        final_training = {**training, 'fit': 'Refit on all reviewed strict-open rows including former challenge; no remaining real holdout.',
                          'real_fit_counts': dict(Counter(r['expected_state'] for r in rows)),
                          'fit_events': sorted({r['event_id'] for r in rows}),
                          'fitting_counts': dict(Counter(map(int, final_y))),
                          'fitting_examples_including_augmentation': len(final_y)}
        final_payload = export_model(final_model, kind, final_mean, final_scale, thresholds, final_training)
        final_runtime = SpatialClearanceClassifier.from_dict(final_payload)
        final_path = args.output/'refit-all-model.json'
        final_path.write_text(json.dumps(final_payload, separators=(',', ':'), allow_nan=False)+'\n', encoding='utf-8')
        report['refit_all'] = {'model_sha256': hashlib.sha256(final_path.read_bytes()).hexdigest(),
                              'in_sample': score_rows(final_runtime, rows),
                              'development90_open_only': score_rows(final_runtime, dev_rows),
                              'warning': 'All real labels now in fitting. These are replay counts, not a test result.'}
        (args.output/'refit-all-augmentation-provenance.json').write_text(json.dumps(final_provenance, indent=2)+'\n', encoding='utf-8')
    (args.output/'augmentation-provenance.json').write_text(json.dumps(augmentation, indent=2)+'\n', encoding='utf-8')
    save_previews(previews, args.output/'training-augmentation-review.jpg')
    report['elapsed_seconds'] = time.monotonic()-started
    (args.output/'training-report.json').write_text(json.dumps(report, indent=2, allow_nan=False)+'\n', encoding='utf-8')
    print(json.dumps({'output': str(args.output.resolve()), 'selection': report['selection'],
                      'zero_shot_evaluation': {k: v['metrics'] for k, v in report['evaluation'].items()},
                      'development90_open_only': report['development90_open_only']['metrics'],
                      'refit_all': {k: v['metrics'] for k, v in report.get('refit_all', {}).items()
                                    if k in ('in_sample', 'development90_open_only')},
                      'elapsed_seconds': report['elapsed_seconds']}, indent=2))


if __name__ == '__main__':
    main()
