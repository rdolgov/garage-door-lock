"""Add hash-verified Closed calibration references without changing learned weights.

This is consumed calibration, not independent validation. Require the full audit
and Pi replay before deployment. No confidence or distance threshold is widened.
"""
import argparse
import copy
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/'capture_service'))
from door_state_v2 import DoorStateClassifier, extract_door_features


def add_references(source, rows):
    model = DoorStateClassifier.from_dict(source)
    if not model.reject_uniform_roi or not rows:
        raise ValueError('An explicit uniform-ROI guard and reviewed references are required.')
    if len(source['references'])+len(rows) > 256:
        raise ValueError('Reference capacity exceeded.')
    result = copy.deepcopy(source)
    evidence = []
    for row in rows:
        if (row.get('door_state') != 'closed' or row.get('review_status') != 'reviewed'
                or row.get('confidence') != 'high'):
            raise ValueError('Only confidently reviewed Closed examples can be added.')
        raw = Path(row['path']).read_bytes()
        digest = hashlib.sha256(raw).hexdigest()
        if digest != row.get('image_sha256'):
            raise ValueError('Calibration image checksum mismatch.')
        prediction = model.predict(raw)
        if (prediction['candidate_state'] != 'closed'
                or prediction['confidence'] < model.min_confidence):
            raise ValueError('The learned classifier does not confidently recognize this Closed example.')
        vector = (extract_door_features(raw, reject_uniform=True)-model.mean)/model.scale
        result['references'].append(vector.tolist())
        result['reference_labels'].append(0)
        evidence.append({'image_sha256': digest, 'filename': row.get('filename'),
                         'prior_prediction': prediction})
    result.setdefault('training', {})['additional_closed_references'] = evidence
    DoorStateClassifier.from_dict(result)
    return result, evidence


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source-model', type=Path, required=True)
    parser.add_argument('--source-sha256', required=True)
    parser.add_argument('--manifest', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    raw = args.source_model.read_bytes()
    if hashlib.sha256(raw).hexdigest() != args.source_sha256:
        raise ValueError('Source model checksum mismatch.')
    if args.output.exists():
        raise ValueError('Preserve prior artifacts; choose a new output directory.')
    manifest_raw = args.manifest.read_bytes()
    result, evidence = add_references(json.loads(raw), json.loads(manifest_raw)['items'])
    result['model_id'] = args.output.name+'-'+datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')
    args.output.mkdir(parents=True)
    target = args.output/'door-model.json'
    target.write_text(json.dumps(result, separators=(',', ':'), allow_nan=False)+'\n', encoding='utf-8')
    report = {'source_model_sha256': args.source_sha256,
              'manifest_sha256': hashlib.sha256(manifest_raw).hexdigest(),
              'candidate_sha256': hashlib.sha256(target.read_bytes()).hexdigest(),
              'added_references': evidence, 'reference_count': len(result['references']),
              'learned_arrays_and_thresholds_unchanged': True,
              'limitation': 'Consumed calibration; full regression audits still required.'}
    (args.output/'calibration-report.json').write_text(json.dumps(report, indent=2)+'\n', encoding='utf-8')
    print(json.dumps(report))


if __name__ == '__main__':
    main()
