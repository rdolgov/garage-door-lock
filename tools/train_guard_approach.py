"""Train fixed illumination/regularization guard ablations on a frozen event split.

This changes which existing v1 feature columns a compatible forest or linear
veto may inspect. It never changes preprocessing semantics, runtime thresholds,
labels, queue or deployment.
All derivatives of a source are excluded together before normalization/fitting.
"""
import argparse
from collections import Counter, defaultdict
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import sys
import time

import joblib
import numpy as np
import PIL
from sklearn.ensemble import ExtraTreesClassifier, RandomForestClassifier
from sklearn.linear_model import LogisticRegression

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT/'capture_service')]
from spatial_clearance import FEATURE_COUNT, REGIONS, SpatialClearanceClassifier, extract_features
from tools.feature_masks import gradient_columns
from tools.train_reviewed_clearance import event_class_weights
from tools.experiment_night_clearance import obstacle_cost_weights
from tools.train_spatial_clearance import export_model, metrics

RECIPES = {
    'matched': dict(learner='ExtraTrees', mask='all', trees=128, depth=24, leaf=1, cost=2.),
    'gradient': dict(learner='ExtraTrees', mask='gradients', trees=128, depth=24, leaf=1, cost=2.),
    'gradient256': dict(learner='ExtraTrees', mask='gradients', trees=256, depth=24, leaf=1, cost=2.),
    'gradient-shallow': dict(learner='ExtraTrees', mask='gradients', trees=128, depth=16, leaf=1, cost=2.),
    'gradient-cost1': dict(learner='ExtraTrees', mask='gradients', trees=128, depth=24, leaf=1, cost=1.),
    'gradient-randomforest': dict(learner='RandomForest', mask='gradients', trees=128, depth=24, leaf=1, cost=2.),
    'threshold-floor': dict(learner='ExtraTrees', mask='threshold-floor', trees=128, depth=24, leaf=1, cost=2.),
    'gradient-leaf3': dict(learner='ExtraTrees', mask='gradients', trees=128, depth=24, leaf=3, cost=2.),
    'gradient-stable': dict(learner='ExtraTrees', mask='stable-gradients', trees=128, depth=24, leaf=1, cost=2.),
    'gradient-linear-001': dict(learner='LogisticRegression', mask='gradients', trees=0, depth=0, leaf=0, cost=2., C=.01),
    'gradient-linear-1': dict(learner='LogisticRegression', mask='gradients', trees=0, depth=0, leaf=0, cost=2., C=1.),
}


def digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def feature_mask(name):
    if name == 'all':
        return np.ones(FEATURE_COUNT, dtype=bool)
    result = gradient_columns()
    if name == 'gradients':
        return result
    if name != 'threshold-floor':
        raise ValueError('Unknown feature mask.')
    offset = 0
    for region, _, (width, height) in REGIONS:
        count = (width//8-1)*(height//8-1)*36 + (width//4)*(height//4)
        if region == 'hatch':
            result[offset:offset+count] = False
        offset += count
    return result


def selected_sources(document, partition):
    if partition not in ('prototype', 'final'):
        raise ValueError('Choose prototype or final.')
    rows = [r for r in document['items'] if r.get('clearance_eligible')]
    ids = [r['id'] for r in rows]
    if len(ids) != len(set(ids)):
        raise ValueError('Duplicate reviewed sources.')
    events = defaultdict(set)
    for row in rows:
        if row.get('door_state') != 'open' or row.get('clearance') not in ('clear', 'blocked'):
            raise ValueError('Eligible source has inconsistent labels.')
        events[row['group']].add(row['split'])
    if any(len(splits) != 1 for splits in events.values()):
        raise ValueError('Whole event spans fitting/calibration/evaluation splits.')
    return [r for r in rows if partition == 'final' or r['split'] == 'fit']


def fitting_mask(provenance, rows):
    source_ids = {r['id'] for r in rows}
    mask = np.asarray([p['source_id'] in source_ids for p in provenance])
    if {p['source_id'] for p, used in zip(provenance, mask) if used} != source_ids:
        raise ValueError('Feature cache lacks a fitting source.')
    return mask


def stable_gradient_mask(x_fit, provenance):
    """Fit-only nuisance variance / between-original variance, half per ROI.

    No calibration/evaluation vector or label participates in this selection.
    All non-occlusion photometric derivatives (and the original) are used with
    equal source mass. The fixed original v1 column positions are preserved.
    """
    source_rows = defaultdict(list)
    originals = []
    for index, row in enumerate(provenance):
        if row['augmentation'] != 'assumed_depth_occlusion':
            source_rows[row['source_id']].append(index)
        if row['augmentation'] == 'original':
            originals.append(index)
    if len(originals) < 2 or len(originals) != len(source_rows):
        raise ValueError('Stable-feature selection needs original/photometric source pairs.')
    nuisance = np.mean([x_fit[indices].var(0) for indices in source_rows.values()], axis=0)
    between = x_fit[originals].var(0)
    ratio = nuisance/np.maximum(between, 1e-6)
    keep = np.zeros(FEATURE_COUNT, dtype=bool)
    offset = 0
    for _, _, (width, height) in REGIONS:
        hog = (width//8-1)*(height//8-1)*36
        indices = np.arange(offset, offset+hog)
        keep[indices[np.argsort(ratio[indices], kind='stable')[:hog//2]]] = True
        offset += hog + (width//4)*(height//4)
    return keep, ratio


def estimator_for(recipe, jobs=4):
    if recipe['learner'] == 'LogisticRegression':
        return LogisticRegression(C=recipe['C'], max_iter=2000, tol=1e-5,
                                  solver='lbfgs', random_state=17)
    factory = ExtraTreesClassifier if recipe['learner'] == 'ExtraTrees' else RandomForestClassifier
    return factory(n_estimators=recipe['trees'], max_depth=recipe['depth'],
                   min_samples_leaf=recipe['leaf'], max_features=.5,
                   n_jobs=jobs, random_state=17)


def event_mass_weights(provenance, original_weights, event_mass=None):
    """Optional event downweighting after balancing, before obstacle loss cost.

    Every derivative in an event receives the same multiplier, including
    synthetic Blocked derivatives. Each class is then restored to its original
    balanced total. Empty/identity mappings return the exact legacy weights.
    Only represented fitting events may be named; held events are never used
    to select or normalize these weights.
    """
    result = event_class_weights(provenance, original_weights)
    if event_mass is None:
        return result
    if not isinstance(event_mass, dict):
        raise ValueError('Event mass must be a mapping of fitting event IDs to positive multipliers.')
    events = {row['event_id'] for row in provenance}
    for event, multiplier in event_mass.items():
        if not isinstance(event, str) or not event or event not in events:
            raise ValueError('Event mass names an absent fitting event.')
        if (isinstance(multiplier, bool) or not isinstance(multiplier, (int, float))
                or not np.isfinite(multiplier) or not 0 < multiplier <= 1):
            raise ValueError('Event mass multipliers must be finite and in (0, 1].')
    if not event_mass or all(value == 1 for value in event_mass.values()):
        return result
    labels = np.asarray([int(row['label']) for row in provenance])
    factors = np.asarray([event_mass.get(row['event_id'], 1.) for row in provenance])
    changed = result*factors
    for label in np.unique(labels):
        mask = labels == label
        changed[mask] *= result[mask].sum()/changed[mask].sum()
    return changed


def reporting_scope(partition):
    if partition not in ('prototype', 'final'):
        raise ValueError('Choose prototype or final.')
    return {
        'held_sources_read_for_integrity': True,
        'held_sources_used_for_fitting': partition == 'final',
        'held_performance_used_for_training_or_selection': False,
        'final_fitting_overlaps_calibration_and_evaluation': partition == 'final',
        'held_data_use_scope': (
            'This fixed-recipe trainer validates all source hashes/features and '
            'uses sampled cached inputs for export parity. Held performance is '
            'not scored for fitting or configuration selection here. External '
            'candidate comparisons consume held-event development evidence; '
            'they are not untouched independent accuracy tests.'),
    }


def verify_export(estimator, payload, raw_features, mask):
    """Verify actual raw runtime inputs, not only masked training vectors."""
    if payload['kind'] == 'linear':
        if np.any(np.asarray(payload['weights'])[~mask] != 0.):
            raise RuntimeError('A disabled feature leaked into the exported linear guard.')
    else:
        for tree in payload['trees']:
            if any(int(index) >= 0 and not mask[int(index)] for index in tree['feature']):
                raise RuntimeError('A disabled feature leaked into the exported guard.')
    runtime = SpatialClearanceClassifier.from_dict(payload)
    masked = raw_features.copy()
    masked[:, ~mask] = 0.
    z = (masked-np.asarray(payload['mean']))/np.asarray(payload['scale'])
    expected = estimator.predict_proba(z)[:, 1]
    actual = np.asarray([runtime.score_features(row) for row in raw_features])
    error = float(np.max(np.abs(expected-actual)))
    if error > 1e-8:
        raise RuntimeError('Exported guard does not reproduce sklearn scores.')
    changed = raw_features.copy()
    changed[:, ~mask] = .93
    changed_scores = np.asarray([runtime.score_features(row) for row in changed])
    invariance = float(np.max(np.abs(changed_scores-actual)))
    if invariance != 0:
        raise RuntimeError('Disabled-feature perturbation changed a guard decision.')
    return error, invariance


def train(args):
    if PIL.__version__ != '10.2.0':
        raise ValueError('Use Pi-compatible Pillow10.2.0.')
    if args.output.exists():
        raise FileExistsError('Use a fresh trial output directory.')
    if digest(args.cache/'fitting-features.npz') != args.cache_sha256:
        raise ValueError('Frozen cache SHA does not match.')
    started = time.monotonic()
    document = json.loads(args.manifest.read_bytes())
    all_rows = selected_sources(document, 'final')
    rows = selected_sources(document, args.partition)
    by_id = {r['id']: r for r in all_rows}
    provenance = json.loads((args.cache/'augmentation-provenance.json').read_bytes())
    if {p['source_id'] for p in provenance} != set(by_id):
        raise ValueError('Feature cache source population differs from current reviews.')
    with np.load(args.cache/'fitting-features.npz') as stored:
        x, y, base = stored['x'], stored['y'], stored['weights']
    if not (len(x) == len(y) == len(base) == len(provenance)) or x.shape[1] != FEATURE_COUNT:
        raise ValueError('Invalid cache/provenance dimensions.')
    if not np.isfinite(x).all() or not np.isfinite(base).all() or np.any(base <= 0):
        raise ValueError('Non-finite features or invalid cached weights.')
    originals = {}
    for index, p in enumerate(provenance):
        row = by_id[p['source_id']]
        if p['augmentation'] == 'original':
            if p['source_id'] in originals:
                raise ValueError('Duplicate cached original.')
            raw = Path(row['path']).read_bytes()
            if hashlib.sha256(raw).hexdigest() != row['image_sha256']:
                raise ValueError('Reviewed source hash changed.')
            if not np.allclose(extract_features(raw), x[index], rtol=0, atol=1e-12):
                raise ValueError('Original feature cache differs from Pi preprocessing.')
            if int(y[index]) != int(row['clearance'] == 'blocked'):
                raise ValueError('Original cached label differs from saved review.')
            originals[p['source_id']] = index
        if int(y[index]) != int(p['label']):
            raise ValueError('Cache target differs from provenance.')
        if p['augmentation'] != 'assumed_depth_occlusion' and int(y[index]) != int(row['clearance'] == 'blocked'):
            raise ValueError('Photometric cached label differs from saved review.')
        # Authoritative current event groups, including corrections/merges.
        p['event_id'] = row['group']
    if set(originals) != set(by_id):
        raise ValueError('Missing cached original.')
    selected = fitting_mask(provenance, rows)
    x_fit, y_fit, base_fit = x[selected].copy(), y[selected], base[selected]
    fitting_provenance = [p for p, used in zip(provenance, selected) if used]
    recipe = RECIPES[args.recipe]
    ratios = None
    if recipe['mask'] == 'stable-gradients':
        keep, ratios = stable_gradient_mask(x_fit, fitting_provenance)
    else:
        keep = feature_mask(recipe['mask'])
    x_fit[:, ~keep] = 0.
    mean, scale = x_fit.mean(0), np.maximum(x_fit.std(0), .05)
    event_mass = getattr(args, 'event_mass', {})
    weights = obstacle_cost_weights(event_mass_weights(fitting_provenance, base_fit, event_mass), y_fit, recipe['cost'])
    model = estimator_for(recipe, args.jobs)
    model.fit((x_fit-mean)/scale, y_fit, sample_weight=weights)
    training = {
        'architecture': recipe['learner']+' veto with '+recipe['mask']+' feature mask',
        'learner': recipe['learner'], 'trees': recipe['trees'], 'depth': recipe['depth'],
        'min_samples_leaf': recipe['leaf'], 'blocked_training_cost': recipe['cost'],
        'feature_mask': recipe['mask'], 'enabled_columns': int(keep.sum()),
        'disabled_columns': int((~keep).sum()), 'fit_originals': len(rows),
        'fit_examples': len(x_fit), 'real_fit_counts': dict(Counter('open_'+r['clearance'] for r in rows)),
        'fit_groups': sorted({r['group'] for r in rows}), 'fit_source_ids': sorted(r['id'] for r in rows),
        'partition': args.partition, 'manifest_sha256': digest(args.manifest),
        'cache_sha256': args.cache_sha256,
        'cache_provenance_sha256': digest(args.cache/'augmentation-provenance.json'),
        'trainer_sha256': digest(__file__),
        'feature_source_sha256': digest(ROOT/'capture_service/spatial_clearance.py'),
        'mask_source_sha256': digest(ROOT/'tools/feature_masks.py'),
        'preprocessing_environment': {'pillow': PIL.__version__, 'numpy': np.__version__},
        'weight_policy': 'Equal event/class mass then fixed Blocked fitting cost; all source derivatives stay together.',
        'selection': 'Fixed recipe, fixed parent veto0.3. Prototype excludes calibration/evaluation sources before normalization and fitting; final overlaps fitting.',
        'limitations': ['Consumed event-development data; no reserved future120 access.',
                       'Synthetic interventions assume projected depth, not physical clearance.',
                       'Gradient masking does not remove shadow edges or recover saturated/hidden detail.'],
    }
    if event_mass:
        training['event_mass_multipliers'] = dict(event_mass)
        training['weight_policy'] = ('Equal event/class mass; multiply every derivative of named fitting events '
                                    'by the recorded event mass; restore each class total; apply fixed Blocked cost. '
                                    'No held source participates in weighting or normalization.')
    if 'C' in recipe:
        training['C'] = recipe['C']
    if ratios is not None:
        training['feature_mask_selection'] = 'Fitting-only mean within-source photometric variance / max(between-original variance,1e-6); stable sort, lowest half of HOG columns per ROI; equal source mass.'
        training['selected_mask_sha256'] = hashlib.sha256(keep.tobytes()).hexdigest()
    payload = export_model(model, 'linear' if recipe['learner'] == 'LogisticRegression' else 'forest', mean, scale, {'clear_max': .299999, 'blocked_min': .3}, training)
    payload['model_id'] = 'guard-approach-'+args.recipe+'-'+args.partition+'-'+datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S')
    # Verify every actual fitting original plus 64 distributed augmented inputs.
    verify_indices = sorted({originals[r['id']] for r in rows} | set(np.linspace(0, len(x)-1, min(64, len(x)), dtype=int)))
    error, invariance = verify_export(model, payload, x[verify_indices], keep)
    args.output.mkdir(parents=True)
    raw = json.dumps(payload, separators=(',', ':'), allow_nan=False)+'\n'
    (args.output/'refit-all-model.json').write_text(raw, encoding='utf-8')
    joblib.dump(model, args.output/'estimator.joblib', compress=3)
    np.savez_compressed(args.output/'preprocessing.npz', mean=mean, scale=scale, mask=keep)
    if ratios is not None:
        np.savez_compressed(args.output/'stable-feature-ranking.npz', photometric_to_between_ratio=ratios, mask=keep)
    (args.output/'fitting-provenance.json').write_text(json.dumps(fitting_provenance, indent=2), encoding='utf-8')
    report = {'model_id': payload['model_id'], 'trained_at': payload['trained_at'], 'training': training,
              'model_sha256': digest(args.output/'refit-all-model.json'),
              'export_max_error': error, 'disabled_columns_change_max_score_delta': invariance,
              'fit_metrics': metrics(y_fit, model.predict_proba((x_fit-mean)/scale)[:, 1], .299999, .3),
              **reporting_scope(args.partition), 'hardware_actions': False, 'installed': False,
              'elapsed_seconds': time.monotonic()-started}
    (args.output/'training-report.json').write_text(json.dumps(report, indent=2), encoding='utf-8')
    print(json.dumps({k:v for k,v in report.items() if k != 'training'}, indent=2), flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('manifest', 'cache', 'output'):
        parser.add_argument('--'+name, type=Path, required=True)
    parser.add_argument('--cache-sha256', required=True)
    parser.add_argument('--recipe', choices=RECIPES, required=True)
    parser.add_argument('--partition', choices=('prototype', 'final'), required=True)
    parser.add_argument('--jobs', type=int, default=4)
    parser.add_argument('--event-mass-json', type=Path,
                        help='Optional JSON map of fitting event IDs to multipliers in (0,1]; default preserves exact legacy balancing.')
    args = parser.parse_args()
    if not 1 <= args.jobs <= 8:
        parser.error('Use one to eight estimator worker threads.')
    args.event_mass = json.loads(args.event_mass_json.read_bytes()) if args.event_mass_json else {}
    train(args)


if __name__ == '__main__':
    main()
