"""Train an inspectable, local-only classifier from reviewed capture labels.

Example: python tools/train_scene_model.py --dataset data/recordings/EXPORT
    --labels data/recordings/EXPORT/labels.csv --output data/models/prototype

The CSV requires filename,label,split,event_id,notes. No automatic ground-truth
labels, random adjacent-frame split, cloud upload, pickle or opener control.
"""
import argparse
from collections import Counter, defaultdict
from datetime import datetime, timezone
import csv
import hashlib
import json
from pathlib import Path
import sys

import numpy as np
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import log_loss

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/'capture_service'))
from classifier import CLASSES, FEATURE_SCHEMA, INPUT, extract_features, LinearSceneClassifier


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--dataset', type=Path, required=True)
    parser.add_argument('--labels', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--scene-id', default='garage-portrait-fixed-view-v1')
    parser.add_argument('--door-model', type=Path,
                        help='Optional validated independent door-position JSON head')
    parser.add_argument('--allow-single-event-time-holdout', action='store_true')
    parser.add_argument('--refit-reviewed', action='store_true',
                        help='After development evaluation, fit the deployment model on all reviewed known-class rows')
    args = parser.parse_args()
    manifest = {row['filename']: row for row in map(json.loads,
                (args.dataset/'manifest.jsonl').read_text().splitlines())}
    with args.labels.open(newline='', encoding='utf-8-sig') as stream:
        rows = list(csv.DictReader(stream))
    if not rows or len({r['filename'] for r in rows}) != len(rows):
        raise ValueError('Labels must be nonempty with unique filenames')
    groups = defaultdict(set)
    for row in rows:
        if row['filename'] not in manifest or Path(row['filename']).name != row['filename']:
            raise ValueError('Label references an unknown image')
        if row['label'] not in (*CLASSES, 'unknown', 'exclude'):
            raise ValueError('Unsupported reviewed label')
        if row['split'] not in ('train', 'validation', 'test', 'challenge', 'exclude'):
            raise ValueError('Unsupported split')
        if row['label'] in CLASSES and row['split'] in ('train', 'validation', 'test'):
            groups[row['event_id']].add(row['split'])
    overlapping = {k: sorted(v) for k, v in groups.items() if len(v) > 1}
    if overlapping and not args.allow_single_event_time_holdout:
        raise ValueError('Events cross splits; supply independent events or explicitly acknowledge time-only holdout')
    selected = [r for r in rows if r['split'] in ('train', 'validation', 'test') and r['label'] in CLASSES]
    features = {r['filename']: extract_features((args.dataset/'images'/r['filename']).read_bytes()) for r in selected}
    splits = {s: [r for r in selected if r['split'] == s] for s in ('train', 'validation', 'test')}
    for name, items in splits.items():
        if set(r['label'] for r in items) != set(CLASSES):
            raise ValueError(name+' needs reviewed examples for all three classes')
        for row in items:
            if any(manifest[row['filename']].get(k) != v for k, v in INPUT.items()):
                raise ValueError('Training image differs from calibrated orientation/dimensions')
    x = np.array([features[r['filename']] for r in splits['train']])
    y = np.array([CLASSES.index(r['label']) for r in splits['train']])
    mean, scale = x.mean(axis=0), np.maximum(x.std(axis=0), .10)
    z = (x-mean)/scale
    xv = (np.array([features[r['filename']] for r in splits['validation']])-mean)/scale
    yv = [CLASSES.index(r['label']) for r in splits['validation']]
    candidates = []
    for regularization in (.01, .1, 1.):
        model = LogisticRegression(C=regularization, class_weight='balanced', max_iter=1000,
                                   solver='lbfgs', random_state=0).fit(z, y)
        loss = float(log_loss(yv, model.predict_proba(xv), labels=list(range(3))))
        candidates.append((loss, regularization, model))
    loss, regularization, model = min(candidates, key=lambda item: item[0])
    # Only validation data sets this gate. Test/challenge data never tunes it.
    distances = np.sqrt(np.min(np.mean((xv[:, None, :]-z[None, :, :])**2, axis=2), axis=1))
    threshold = float(max(.12, distances.max()*1.25+.01))
    timestamp = datetime.now(timezone.utc).isoformat().replace('+00:00', 'Z')
    warnings = [
        'Advisory fixed-view prototype; model scores are not calibrated safety probabilities.',
        'One daylight session, one parked vehicle and raised-hatch examples; no night or general-obstacle validation.',
        'Moving the camera, changing rotation, or changing scene requires new reviewed examples and retraining.',
    ]
    if overlapping:
        warnings.append('Closed-door examples share one closure event across temporal splits; independent closed-event generalization is unmeasured.')
        warnings.append('Cross-split temporal events are listed explicitly; those validation frames are not independent events.')
    summary = {'counts': {s: dict(Counter(r['label'] for r in rs)) for s, rs in splits.items()},
               'total_exported': len(manifest), 'source_sessions': len({r['session_id'] for r in manifest.values()}),
               'garage_sessions': len({manifest[r['filename']]['session_id'] for r in selected}),
               'cross_split_events': overlapping, 'warnings': warnings,
               'labels_sha256': hashlib.sha256(args.labels.read_bytes()).hexdigest(),
               'regularization_C': regularization, 'validation_log_loss': loss,
               'normalization': 'Training-split mean/scale retained during deployment refit.',
               'label_review': 'Visual review; owner confirmed raised hatch blocked, shut hatch clear.'}
    payload = {'schema_version': 1, 'feature_schema': FEATURE_SCHEMA, 'classes': list(CLASSES),
               'input': INPUT, 'model_id': 'garage-scene-'+timestamp[:19].replace(':', '').replace('-', ''),
               'trained_at': timestamp, 'scene_id': args.scene_id,
               'clearance_enabled': False,
               'clearance_disabled_reason': 'Newly trained clearance model has not passed obstacle verification.',
               'mean': mean.tolist(), 'scale': scale.tolist(),
               'weights': model.coef_.tolist(), 'bias': model.intercept_.tolist(),
               'references': z.tolist(), 'thresholds': {'min_confidence': .8, 'max_reference_rms': threshold},
               'training': summary}
    if args.door_model is not None:
        door_payload = json.loads(args.door_model.read_text(encoding='utf-8'))
        if door_payload.get('feature_schema') == 'door-roi-graynorm10x15-gradients-v2':
            from door_state_v2 import DoorStateClassifier
        else:
            from door_state import DoorStateClassifier
        door_head = DoorStateClassifier.from_dict(door_payload)
        payload['door_model'] = door_payload
        summary['door_position_head'] = door_head.metadata()
    classifier = LinearSceneClassifier.from_dict(payload)
    results, totals = [], defaultdict(Counter)
    for row in rows:
        if row['split'] == 'exclude':
            continue
        prediction = classifier.predict((args.dataset/'images'/row['filename']).read_bytes(),
                        rotation_degrees=manifest[row['filename']]['rotation_degrees'])
        results.append({**row, **prediction})
        totals[row['split']][row['label']+' -> '+prediction['state']] += 1
    evaluation = {'results_by_split': {k: dict(v) for k, v in totals.items()},
                  'predictions': results,
                  'note': 'Development holdout from one recording session; labels visually audited during development. Not independent safety validation.'}
    summary['development_evaluation'] = {k: v for k, v in evaluation.items() if k != 'predictions'}
    if args.refit_reviewed:
        # Retain the development results above; replay on this final fit is
        # explicitly in-sample and must never be reported as test accuracy.
        final_x = np.array([features[r['filename']] for r in selected])
        final_y = np.array([CLASSES.index(r['label']) for r in selected])
        # The rejection threshold was calibrated in these coordinates. Changing
        # normalization here would silently change the meaning of that gate.
        final_mean, final_scale = mean, scale
        final_z = (final_x-final_mean)/final_scale
        final_model = LogisticRegression(C=regularization, class_weight='balanced', max_iter=1000,
                                         solver='lbfgs', random_state=0).fit(final_z, final_y)
        payload.update(mean=final_mean.tolist(), scale=final_scale.tolist(),
                       weights=final_model.coef_.tolist(), bias=final_model.intercept_.tolist(),
                       references=final_z.tolist())
        summary['deployment_fit'] = 'All reviewed known-class examples after development evaluation; no independent deployment test.'
        summary['deployment_fit_counts'] = dict(Counter(r['label'] for r in selected))
        summary['warnings'].append(f'Final deployment model refit on all {len(selected)} reviewed known-class examples; development holdout metrics belong to the earlier fit.')
        classifier = LinearSceneClassifier.from_dict(payload)
        replay = defaultdict(Counter)
        for row in rows:
            if row['split'] == 'exclude':
                continue
            pred = classifier.predict((args.dataset/'images'/row['filename']).read_bytes(),
                                      rotation_degrees=manifest[row['filename']]['rotation_degrees'])
            replay['challenge' if row['split'] == 'challenge' else 'in_sample'][row['label']+' -> '+pred['state']] += 1
        summary['deployment_replay'] = {k: dict(v) for k, v in replay.items()}
    args.output.mkdir(parents=True, exist_ok=True)
    model_path = args.output/'active.json'
    model_path.write_text(json.dumps(payload, allow_nan=False, separators=(',', ':'))+'\n', encoding='utf-8')
    report = {'trained_at': timestamp, 'model_id': payload['model_id'],
              'model_sha256': hashlib.sha256(model_path.read_bytes()).hexdigest(),
              'model_bytes': model_path.stat().st_size, 'summary': summary,
              'thresholds': payload['thresholds'], 'results_by_split': {k: dict(v) for k, v in totals.items()},
              'predictions': results}
    (args.output/'development-evaluation.json').write_text(json.dumps(evaluation, indent=2, allow_nan=False)+'\n', encoding='utf-8')
    (args.output/'training-report.json').write_text(json.dumps(report, indent=2, allow_nan=False)+'\n', encoding='utf-8')
    print(json.dumps({k: v for k, v in report.items() if k != 'predictions'}, indent=2))


if __name__ == '__main__':
    main()
