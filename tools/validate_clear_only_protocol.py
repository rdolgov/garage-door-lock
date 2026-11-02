"""Check positive-only source partitions without generating a heldout image."""
import argparse
import hashlib
import json
from pathlib import Path


def digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--manifest', type=Path, default=Path('data/training-clear-only-v1/protocol-manifest.json'))
    args = parser.parse_args()
    protocol = json.loads(args.manifest.read_text())
    if digest(protocol['source_manifest']) != protocol['source_manifest_sha256']:
        raise ValueError('Source event split changed.')
    source = json.loads(Path(protocol['source_manifest']).read_text())
    if digest(source['gold_path']) != protocol['original_gold_sha256']:
        raise ValueError('Frozen original gold changed.')
    groups = [protocol['fit_clear'], protocol['calibrate_clear']]
    if list(map(len, groups)) != [14, 6]:
        raise ValueError('Expected 14 fitting and 6 calibration clear cases.')
    ids, events = [], []
    for group in groups:
        ids.append({row['id'] for row in group})
        events.append({row['event_id'] for row in group})
        if len(ids[-1]) != len(group):
            raise ValueError('Duplicate case within partition.')
        for row in group:
            if (row['label'] != 'clear' or row['evaluation_tier'] != 'strict'
                    or row['expected_state'] != 'open_clear' or not row['binary_hard_truth']):
                raise ValueError('Non-clear or uncertain case in fitting/calibration.')
            if digest(row['path']) != row['image_sha256']:
                raise ValueError('Source image changed: '+row['id'])
    if ids[0] & ids[1] or events[0] & events[1]:
        raise ValueError('Source event crosses fitting/calibration partitions.')
    for row in protocol['cases']:
        if row['fit_allowed'] != (row['id'] in ids[0]):
            raise ValueError('Inconsistent fitting permission.')
        if row['threshold_calibration_allowed'] != (row['id'] in ids[1]):
            raise ValueError('Inconsistent calibration permission.')
    fresh = json.loads(Path(protocol['fresh120_protocol_path']).read_text(encoding='utf-8'))
    if fresh['source_protocol_sha256'] != digest(args.manifest):
        raise ValueError('Fresh bank plan refers to an obsolete positive-only protocol.')
    cases = {row['id']: row for row in protocol['cases']}
    for case_id in fresh['source_case_ids']:
        row = cases[case_id]
        if (row['event_id'] in events[0] | events[1] or row['label'] != 'clear'
                or row['original_v5_split'] != 'challenge'):
            raise ValueError('Fresh bank source violates event partition.')
    counts = [len(fresh['source_case_ids'])*sum(f['per_source'] for f in fresh[key])
              for key in ('clear_families', 'blocked_families')]
    if counts != [60, 60] or sum(counts) != fresh['total']:
        raise ValueError('Fresh bank family counts do not sum to balanced 120.')
    print(json.dumps({'valid': True, 'fit_clear': 14, 'calibrate_clear': 6,
                      'source_events_disjoint': True, 'planned_fresh120': counts,
                      'new_holdout_images_generated': False,
                      'manifest_sha256': digest(args.manifest)}, indent=2))


if __name__ == '__main__':
    main()
