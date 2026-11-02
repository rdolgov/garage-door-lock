"""One fixed positive-only coverage recalibration; no fitting/model search.

Preserves parent weights/features exactly. Preregisters the rule before scoring
the 20 original CLEAR images. Obstacle outputs are development reports only.
"""
import argparse
from collections import Counter
import copy
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import sys

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT/'capture_service'))
from clear_scene import ClearSceneClassifier


PARAMETER_KEYS = ('model_schema', 'feature_schema', 'descriptor_schema', 'normal_label', 'input',
                  'center', 'scale', 'support_vectors', 'support_weights', 'gamma')


def parameter_sha(payload):
    return hashlib.sha256(json.dumps({k: payload[k] for k in PARAMETER_KEYS}, sort_keys=True,
                                    separators=(',', ':'), allow_nan=False).encode()).hexdigest()


def evaluate(model, rows):
    predictions = []
    for row in rows:
        predictions.append({'id': row.get('id'), 'path': row['path'], 'event_id': row.get('event_id'),
                            'expected': row.get('expected_state'), 'evaluation_tier': row.get('evaluation_tier'),
                            **model.predict(Path(row['path']).read_bytes())})
    positives = [r for r in predictions if r['expected'] == 'open_clear']
    obstacles = [r for r in predictions if r['expected'] == 'open_blocked']
    return {'count': len(predictions), 'state_counts': dict(Counter(r['state'] for r in predictions)),
            'clear_count': len(positives), 'clear_accepted': sum(r['is_clear'] for r in positives),
            'false_warning_or_unconfirmed_clear': sum(not r['is_clear'] for r in positives),
            'blocked_count': len(obstacles), 'false_clear': sum(r['is_clear'] for r in obstacles),
            'blocked_anomaly': sum(r['state'] == 'anomaly' for r in obstacles),
            'blocked_unconfirmed': sum(r['state'] == 'unconfirmed' for r in obstacles), 'predictions': predictions}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--parent-model', type=Path, default=ROOT/'data/models/clear-scene-v1/clear-scene-model.json')
    parser.add_argument('--protocol', type=Path, default=ROOT/'data/training-clear-only-v1/protocol-manifest.json')
    parser.add_argument('--output', type=Path, default=ROOT/'data/models/clear-scene-v2')
    args = parser.parse_args()
    if (args.output/'clear-scene-model.json').exists() or (args.output/'report.json').exists():
        raise ValueError('Output already contains a frozen experiment; choose a new version directory.')
    parent_bytes = args.parent_model.read_bytes(); parent = json.loads(parent_bytes)
    parent_sha = hashlib.sha256(parent_bytes).hexdigest()
    original_report = args.parent_model.parent/'report.json'
    parent_report_sha = hashlib.sha256(original_report.read_bytes()).hexdigest() if original_report.exists() else None
    protocol_bytes = args.protocol.read_bytes(); protocol = json.loads(protocol_bytes)
    fit_rows, calibration_rows = protocol['fit_clear'], protocol['calibrate_clear']
    clear_rows = fit_rows+calibration_rows
    if len(fit_rows) != 14 or len(calibration_rows) != 6 or any(r['expected_state'] != 'open_clear' for r in clear_rows):
        raise ValueError('Coverage rule requires exactly the frozen 14+6 original CLEAR examples.')
    args.output.mkdir(parents=True, exist_ok=True)
    preregistration = {'registered_at': datetime.now(timezone.utc).isoformat(),
                       'parent_model_sha256': parent_sha, 'protocol_sha256': hashlib.sha256(protocol_bytes).hexdigest(),
                       'clear_ids': [r['id'] for r in clear_rows],
                       'rule': 'clear_min=.95*min(similarity of original14FIT_CLEAR+original6CALIBRATION_CLEAR); anomaly_max=.9*clear_min.',
                       'fixed_parameters': 'Exact parent SVM support vectors/weights, gamma, center, scale and descriptor; no refit, search or obstacle-dependent choices.',
                       'reason': 'Research follow-up to rejected original normal views; not independent validation.',
                       'new120_generated_or_read': False}
    preregister_path = args.output/'calibration-preregister.json'
    with preregister_path.open('x', encoding='utf-8') as stream:
        json.dump(preregistration, stream, indent=2, allow_nan=False); stream.write('\n')
    parent_runtime = ClearSceneClassifier.from_dict(parent)
    scores = []
    for row in clear_rows:
        data = Path(row['path']).read_bytes()
        if hashlib.sha256(data).hexdigest() != row['image_sha256']:
            raise ValueError('Positive-only coverage image changed.')
        result = parent_runtime.predict(data)
        if result['similarity_score'] is None:
            raise ValueError('Coverage image produced no similarity score.')
        scores.append({'id': row['id'], 'similarity_score': result['similarity_score']})
    minimum = min(r['similarity_score'] for r in scores)
    payload = copy.deepcopy(parent)
    payload['thresholds'] = {'clear_min': .95*minimum, 'anomaly_max': .9*.95*minimum}
    payload['model_id'] = 'clear-scene-coverage-v2-'+datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')
    payload['recalibrated_at'] = datetime.now(timezone.utc).isoformat()
    training = payload['training']
    training.update(parent_model_sha256=parent_sha, recalibration_only=True,
                    calibration_originals=20, calibration_ids=[r['id'] for r in clear_rows],
                    calibration_events=sorted({r['event_id'] for r in clear_rows}),
                    calibration_role='14 original fitting clear views plus6 separately recorded calibration clear views; positive-only coverage, not independent validation.',
                    threshold_rule=preregistration['rule'],
                    recalibration_source_sha256=hashlib.sha256(Path(__file__).read_bytes()).hexdigest())
    assert parameter_sha(parent) == parameter_sha(payload)
    runtime = ClearSceneClassifier.from_dict(payload)
    destination = args.output/'clear-scene-model.json'
    serialized = json.dumps(payload, separators=(',', ':'), allow_nan=False)+'\n'
    if len(serialized.encode()) > 23*1024*1024:
        raise ValueError('Composite model size budget exceeded.')
    with destination.open('x', encoding='utf-8') as stream:
        stream.write(serialized)
    frozen_sha = hashlib.sha256(destination.read_bytes()).hexdigest()
    # Threshold artifact fixed; all obstacle and uncertain data are read below.
    cases = protocol['cases']; sets = protocol['evaluate_after_freeze']
    strict_open = [r for r in cases if r['binary_hard_truth']]
    challenge_ids = set(sets['strict_binary_challenge_ids'])
    all_open_ids = set(sets['all_recorded_manual_open_ids']) | set(sets['strict_manual_open_ids'])
    all_open = [r for r in cases if r['id'] in all_open_ids]
    results = {'positive_coverage20': evaluate(runtime, clear_rows),
               'strict_open_development': evaluate(runtime, strict_open),
               'challenge_development': evaluate(runtime, [r for r in strict_open if r['id'] in challenge_ids]),
               'all_manual_open_strict': evaluate(runtime, [r for r in all_open if r.get('evaluation_tier') == 'strict']),
               'all_manual_open_review_uncertainty': evaluate(runtime, [r for r in all_open if r.get('evaluation_tier') == 'review_uncertainty']),
               'all_manual_review_uncertainty_including_ambiguous': evaluate(runtime, [r for r in cases if r.get('evaluation_tier') == 'review_uncertainty'])}
    results['all_manual_open_review_uncertainty']['interpretation'] = 'Descriptive outputs only; moderate/ambiguous labels are not hard physical ground truth or accuracy.'
    results['all_manual_review_uncertainty_including_ambiguous']['interpretation'] = 'All44 uncertain-tier frames, including15 ambiguous-depth views; descriptive predictions only, not physical accuracy.'
    for bank in ('development', 'heldout'):
        path = ROOT/'data/audit/frozen-cases-v1'/bank/'manifest.json'
        manifest = json.loads(path.read_text())
        rows = [{'id': r['case_id'], 'event_id': 'consumed-synthetic-'+bank,
                 'path': str(path.parent/r['image']), 'expected_state': r['expected']}
                for r in manifest['cases'] if r['expected'] in ('open_clear', 'open_blocked')]
        results['consumed_'+bank+'_synthetics'] = evaluate(runtime, rows)
    report = {'model': str(destination.resolve()), 'model_sha256': frozen_sha,
              'parent_model_sha256': parent_sha, 'trained_parameter_sha256': parameter_sha(payload),
              'parameters_identical_to_parent': parameter_sha(parent) == parameter_sha(payload),
              'metadata': runtime.metadata(), 'preregistration': preregistration, 'positive_scores20': scores,
              'thresholds': payload['thresholds'], 'evaluations': results, 'new120_generated_or_read': False,
              'warning': 'Single fixed positive-only recalibration, no obstacle fitting/tuning. All reported obstacle cases are consumed development data; anomaly is not an identified physical obstacle.'}
    report['v1_model_unchanged'] = hashlib.sha256(args.parent_model.read_bytes()).hexdigest() == parent_sha
    report['v1_report_unchanged'] = original_report.exists() and hashlib.sha256(original_report.read_bytes()).hexdigest() == parent_report_sha
    (args.output/'report.json').write_text(json.dumps(report, indent=2, allow_nan=False)+'\n', encoding='utf-8')
    print(json.dumps({'model_sha256': frozen_sha, 'thresholds': payload['thresholds'],
                      'parameters_identical_to_parent': report['parameters_identical_to_parent'],
                      'v1_model_unchanged': report['v1_model_unchanged'], 'v1_report_unchanged': report['v1_report_unchanged'],
                      'evaluations': {name: {k: v for k, v in result.items() if k != 'predictions'} for name, result in results.items()}}, indent=2))


if __name__ == '__main__':
    main()
