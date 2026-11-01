"""Train a separate upper-left ROI door-position head from reviewed sequence ranges.

The fixed ranges below correspond to the visually reviewed 177-image export.
No vehicle/clearance labels are inferred from door position. The final feature
normalization stays fixed after validation; references may expand during refit.
"""
import argparse
from collections import Counter
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import sys

import numpy as np
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import log_loss

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/'capture_service'))
from door_state import DoorStateClassifier, extract_door_features, FEATURE_SCHEMA, INPUT, ROI, CLASSES


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--dataset', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--failure-dir', type=Path, default=Path('review/reported-failure'))
    args = parser.parse_args()
    manifest = [json.loads(line) for line in (args.dataset/'manifest.jsonl').read_text().splitlines()]
    if len(manifest) != 177:
        raise ValueError('Reviewed range annotations require the original 177-image export.')
    rows = []
    for index, row in enumerate(manifest, 1):
        if 25 <= index <= 85:
            rows.append({**row, 'label': 'open', 'split': 'train', 'event': 'opening-one'})
        elif 91 <= index <= 113:
            rows.append({**row, 'label': 'closed', 'split': 'train', 'event': 'closure-one-early'})
        elif 114 <= index <= 144:
            rows.append({**row, 'label': 'closed', 'split': 'validation', 'event': 'closure-one-late'})
        elif 152 <= index <= 177:
            rows.append({**row, 'label': 'open', 'split': 'validation', 'event': 'opening-two'})
    x = np.array([extract_door_features((args.dataset/'images'/r['filename']).read_bytes()) for r in rows])
    y = np.array([CLASSES.index(r['label']) for r in rows])
    train = np.array([r['split'] == 'train' for r in rows])
    mean, scale = x[train].mean(0), np.maximum(x[train].std(0), .1)
    z = (x-mean)/scale
    candidates = []
    for c in (.01, .1, 1):
        model = LogisticRegression(C=c, class_weight='balanced', max_iter=1000, random_state=0).fit(z[train], y[train])
        loss = float(log_loss(y[~train], model.predict_proba(z[~train]), labels=[0, 1]))
        candidates.append((loss, c, model))
    loss, c, model = min(candidates, key=lambda r: r[0])
    distance_gates = {}
    for class_index, state in enumerate(CLASSES):
        heldout = z[(~train) & (y == class_index)]
        references = z[train & (y == class_index)]
        distances = np.sqrt(np.min(np.mean((heldout[:, None, :]-references[None, :, :])**2, axis=2), axis=1))
        distance_gates[state] = float(max(.15, distances.max()*1.25+.01))
    now = datetime.now(timezone.utc).isoformat().replace('+00:00', 'Z')
    payload = {'schema_version': 1, 'feature_schema': FEATURE_SCHEMA, 'classes': list(CLASSES),
               'input': INPUT, 'roi': ROI, 'mean': mean.tolist(), 'scale': scale.tolist(),
               'weights': model.coef_[0].tolist(), 'bias': float(model.intercept_[0]),
               'references': z[train].tolist(), 'reference_labels': y[train].tolist(),
               'thresholds': {'min_confidence': .9, 'max_reference_rms_by_class': distance_gates},
               'model_id': 'door-roi-'+now[:19].replace(':', '').replace('-', ''), 'trained_at': now,
               'training': {'dataset': args.dataset.name, 'reviewed_frames': len(rows),
                            'feature_roi_purpose': 'Door panels versus sky/awning; car and floor excluded.',
                            'counts': {s: dict(Counter(r['label'] for r in rows if r['split'] == s)) for s in ('train', 'validation')},
                            'regularization_C': c, 'validation_log_loss': loss,
                            'warnings': ['One daylight camera view; no nighttime validation.',
                                         'Closed validation uses later frames of the same closure; opening-two is a separate opening event.',
                                         'Head recognizes door position only; it never establishes clearance.']}}
    initial = DoorStateClassifier.from_dict(payload)
    val = []
    for row in rows:
        if row['split'] == 'validation':
            pred = initial.predict((args.dataset/'images'/row['filename']).read_bytes())
            val.append({'filename': row['filename'], 'expected': row['label'], **pred})
    payload['training']['development_validation'] = dict(Counter(r['expected']+' -> '+r['state'] for r in val))
    # Keep train-only normalization and validation-calibrated threshold. Only
    # weights/references expand; do not silently invalidate threshold units.
    final = LogisticRegression(C=c, class_weight='balanced', max_iter=1000, random_state=0).fit(z, y)
    payload.update(weights=final.coef_[0].tolist(), bias=float(final.intercept_[0]), references=z.tolist(), reference_labels=y.tolist())
    payload['training']['final_fit'] = 'All 141 reviewed door-position frames; fixed train-only normalization.'
    classifier = DoorStateClassifier.from_dict(payload)
    probes = []
    cases = [('empty-closed', args.failure_dir/'latest.jpg', 'closed'),
             ('person-profile-open', args.failure_dir/'20261101T220830857618Z.jpg', 'open'),
             ('person-front-open', args.failure_dir/'20261101T220853218177Z.jpg', 'open')]
    for name, path, expected in cases:
        pred = classifier.predict(path.read_bytes())
        probes.append({'case': name, 'expected': expected, **pred})
    challenges = []
    for row in manifest[:24]:
        pred = classifier.predict((args.dataset/'images'/row['filename']).read_bytes(),
                                  rotation_degrees=row['rotation_degrees'])
        challenges.append({'filename': row['filename'], **pred})
    args.output.mkdir(parents=True, exist_ok=True)
    output = args.output/'door-model.json'
    output.write_text(json.dumps(payload, allow_nan=False, separators=(',', ':'))+'\n')
    report = {'model_id': payload['model_id'], 'bytes': output.stat().st_size,
              'sha256': hashlib.sha256(output.read_bytes()).hexdigest(), 'training': payload['training'],
              'thresholds': payload['thresholds'], 'validation': val, 'independent_probes': probes,
              'unrelated_challenges': dict(Counter(r['state'] for r in challenges))}
    (args.output/'report.json').write_text(json.dumps(report, indent=2, allow_nan=False)+'\n')
    print(json.dumps({k: v for k, v in report.items() if k != 'validation'}, indent=2))
    if not all(p['state'] == p['expected'] for p in probes):
        raise SystemExit('Independent probes did not all pass; do not deploy.')


if __name__ == '__main__':
    main()
