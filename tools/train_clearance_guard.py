"""Calibrate a localized clear-reference matcher and report development probes.

Only clear references/calibration frames set the threshold. Simulation probes
are evaluated afterwards, never used to pick its threshold or claim safety.
"""
import argparse
import base64
from collections import Counter
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/'capture_service'))
from clearance_guard import ClearanceGuard, FEATURE_SCHEMA, INPUT, PHYSICAL_PROFILES, PHOTOMETRY, TILE, extract_rgb

TRAIN = {30, 33, 34, 40, 41, 44, 50, 56, 58}
CALIBRATION = {64, 65, 66, 67, 68}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--labels', type=Path, default=Path('data/audit/manual-labels.json'))
    parser.add_argument('--simulation', type=Path, default=Path('data/audit/simulation/audit.json'))
    parser.add_argument('--output', type=Path, default=Path('data/models/clearance-guard-v1'))
    parser.add_argument('--physical-profile', choices=sorted(PHYSICAL_PROFILES), default='broad',
                        help='Projected door-band margins in native image pixels; both are unmeasured prototypes.')
    args = parser.parse_args()
    gold = json.loads(args.labels.read_text())
    clears = [x for x in gold['items'] if x['label'] == 'clear' and x['evaluation_tier'] == 'strict']
    if len(clears) != 22 or not TRAIN | CALIBRATION <= {x['index'] for x in clears}:
        raise ValueError('This explicit reviewed-batch split requires its 22 strict clear examples.')
    train = [x for x in clears if x['index'] in TRAIN]
    calibration = [x for x in clears if x['index'] in CALIBRATION]
    test = [x for x in clears if x['index'] not in TRAIN | CALIBRATION]
    now = datetime.now(timezone.utc).isoformat()
    payload = {'schema_version': 1, 'feature_schema': FEATURE_SCHEMA, 'input': INPUT,
               'physical_profile': args.physical_profile, 'roi': PHYSICAL_PROFILES[args.physical_profile],
               'photometry': PHOTOMETRY,
               'tile_size': TILE, 'model_id': 'clearance-guard-'+args.physical_profile+'-'+now[:19].replace(':','').replace('-',''),
               'trained_at': now, 'threshold': .01,
               'reference_rgb_base64': [base64.b64encode(extract_rgb(Path(x['path']).read_bytes()).tobytes()).decode('ascii') for x in train],
               'training': {'train_indices': sorted(TRAIN), 'calibration_indices': sorted(CALIBRATION),
                            'development_holdout_indices': [x['index'] for x in test],
                            'normalization': 'Per-reference robust affine RGB fit on static roof y<220,x>288, outside tested band.',
                            'score': 'Minimum across complete references of maximum masked 4x4-tile mean absolute RGB error.',
                            'labels_sha256': hashlib.sha256(args.labels.read_bytes()).hexdigest(),
                            'warnings': ['Projected band has not been physically surveyed.', 'This is appearance matching, not semantic object detection.',
                                         'Low-contrast or sub-resolution obstacles can match the background.',
                                         'Development simulations do not establish real-world detection reliability.',
                                         'Eight initially held-out clear frames have now been inspected; they are development cases, not independent safety validation.']}}
    probe = ClearanceGuard.from_dict(payload)
    calibration_scores = [probe.predict(Path(x['path']).read_bytes())['score'] for x in calibration]
    # Fixed calibration rule, not selected from obstacle/simulation outcomes.
    payload['threshold'] = max(.008, max(calibration_scores)*1.2+.003)
    payload['training']['calibration_scores'] = calibration_scores
    guard = ClearanceGuard.from_dict(payload)
    evaluated = []
    for item in gold['items']:
        pred = guard.predict(Path(item['path']).read_bytes())
        split = 'train' if item['index'] in TRAIN else 'calibration' if item['index'] in CALIBRATION else 'development'
        evaluated.append({'id': item['id'], 'index': item['index'], 'label': item['label'],
                          'evaluation_tier': item['evaluation_tier'], 'split': split, **pred})
    sim = json.loads(args.simulation.read_text())
    simulations = []
    for case in sim['results']:
        path = args.simulation.parent/case['image']
        simulations.append({'case_id': case['case_id'], 'family': case['family'],
                            'expected': case['expected'], **guard.predict(path.read_bytes())})
    args.output.mkdir(exist_ok=True, parents=True)
    artifact = args.output/'guard.json'
    artifact.write_text(json.dumps(payload, allow_nan=False, separators=(',', ':'))+'\n')
    report = {'model_id': payload['model_id'], 'artifact_sha256': hashlib.sha256(artifact.read_bytes()).hexdigest(),
              'bytes': artifact.stat().st_size, 'threshold': payload['threshold'],
              'training': payload['training'],
              'real_summary': dict(Counter(f"{x['evaluation_tier']}:{x['label']}:{x['split']} -> {'matched' if x['matched_clear'] else 'unconfirmed'}" for x in evaluated)),
              'simulation_summary': dict(Counter(f"{x['family']}:{x['expected']} -> {'matched' if x['matched_clear'] else 'unconfirmed'}" for x in simulations)),
              'real': evaluated, 'simulation': simulations}
    (args.output/'report.json').write_text(json.dumps(report, indent=2, allow_nan=False)+'\n')
    print(json.dumps({k:v for k,v in report.items() if k not in ('real','simulation')}, indent=2))


if __name__ == '__main__':
    main()
