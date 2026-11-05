"""Dry-run real classifier and detection policy on supplied JPEGs, without hardware.

The camera adapter supplies JPEGs and fresh timestamps. Scores and decisions
are calculated by the candidate code, never substituted from desktop results.
"""
import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path
import statistics
import sys
import tempfile
import time


class Camera:
    data, timestamp = None, 0.
    def latest(self): return self.data, self.timestamp
    def status(self): return {'rotation_degrees': 90, 'connected': self.data is not None}


class Collection:
    def __init__(self): self.camera = Camera()
    def status(self): return {'capture': {'running': False}}
    def start(self): pass
    def stop(self): pass


def unchanged_unconfirmed_door(result, baseline):
    """Preserve a baseline door abstention, never conceal a clearance failure."""
    return all(row.get('state')=='unknown' and row.get('door_state')=='unknown'
               and row.get('pipeline_stage')=='door_position' and row.get('clearance_evaluated') is False
               and row.get('error')=='Door position could not be confirmed.'
               and row.get('can_close') is None for row in (result,baseline))


def compatible_door_calibration(candidate, baseline):
    """Permit only appended Closed references and stricter raw quality rejection.

    This is a structural constraint, not a release approval. Current reviews,
    obstacles, quality cases and each existing abstention must still replay.
    Learned arrays, feature geometry and confidence/distance gates stay exact.
    """
    if not isinstance(candidate, dict) or not isinstance(baseline, dict):
        return False
    if candidate == baseline:
        return True
    allowed = {'model_id', 'trained_at', 'training', 'references',
               'reference_labels', 'quality'}
    if {k: v for k, v in candidate.items() if k not in allowed} != {
            k: v for k, v in baseline.items() if k not in allowed}:
        return False
    old_refs, new_refs = baseline.get('references'), candidate.get('references')
    old_labels, new_labels = baseline.get('reference_labels'), candidate.get('reference_labels')
    if not all(isinstance(v, list) for v in (old_refs, new_refs, old_labels, new_labels)):
        return False
    count = len(old_refs)
    if (not 1 <= count <= len(new_refs) <= 256 or len(old_labels) != count
            or len(new_labels) != len(new_refs) or new_refs[:count] != old_refs
            or new_labels[:count] != old_labels
            or any(type(label) is not int or label != 0 for label in new_labels[count:])):
        return False
    old_quality, new_quality = baseline.get('quality', {}), candidate.get('quality', {})
    if not isinstance(old_quality, dict) or not isinstance(new_quality, dict):
        return False
    key = 'min_roi_quantile_range'
    if ({k: v for k, v in old_quality.items() if k != key}
            != {k: v for k, v in new_quality.items() if k != key}):
        return False
    lower, upper = old_quality.get(key, 0.), new_quality.get(key, 0.)
    import math
    return (all(not isinstance(v, bool) and isinstance(v, (int, float))
                and math.isfinite(v) for v in (lower, upper))
            and 0 <= lower <= upper <= 1)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source-dir', type=Path, required=True)
    parser.add_argument('--model', type=Path, required=True)
    parser.add_argument('--manifest', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--baseline-model',type=Path)
    args = parser.parse_args()
    sys.path.insert(0, str(args.source_dir.resolve()))
    from classifier import LinearSceneClassifier
    from detection import DetectionManager
    model = LinearSceneClassifier.load(args.model)
    manifest = json.loads(args.manifest.read_text())
    baseline=None
    if manifest.get('allow_preexisting_door_unknown'):
        if args.baseline_model is None or hashlib.sha256(args.baseline_model.read_bytes()).hexdigest()!=manifest.get('baseline_model_sha256'):
            raise ValueError('Door-abstention comparison requires the verified active baseline.')
        baseline=LinearSceneClassifier.load(args.baseline_model)
        candidate_payload=json.loads(args.model.read_bytes());baseline_payload=json.loads(args.baseline_model.read_bytes())
        if candidate_payload.get('door_model')!=baseline_payload.get('door_model'):
            if (manifest.get('allow_verified_door_calibration') is not True
                    or not compatible_door_calibration(candidate_payload.get('door_model'),
                                                       baseline_payload.get('door_model'))):
                raise ValueError('Door calibration changes learned arrays, geometry or decision gates.')
    records, latencies = [], []
    manager, clock = Collection(), [1000.]
    with tempfile.TemporaryDirectory(prefix='garage-candidate-replay-') as temporary:
        root = Path(temporary)
        (root/'models').mkdir()
        (root/'models/active.json').write_text('{}')
        detector = DetectionManager(manager, root, clock=lambda: clock[0], classifier_loader=lambda _: model)
        detector.set_mode('detect', return_status=False)
        try:
            for item in manifest['cases']:
                data = Path(item['path']).read_bytes()
                if hashlib.sha256(data).hexdigest() != item['image_sha256']:
                    raise ValueError('Image checksum mismatch: '+item['id'])
                manager.camera.data = data
                detector.invalidate()
                for _ in range(3):
                    clock[0] += .5
                    manager.camera.timestamp = clock[0]
                    started = time.perf_counter()
                    detector._observe_once()
                    latencies.append((time.perf_counter()-started)*1000)
                result = detector.status()
                previous=baseline.predict(data,rotation_degrees=90) if baseline else {}
                score = result['probabilities'].get('open_blocked')
                records.append({**item, 'state': result['state'], 'can_close': result['can_close'],
                                'raw_state': result['raw_model_state'], 'blocked_score': score,
                                'door_state': result['door_state'], 'decision_basis': result['decision_basis'],
                                'inference_ms': result['inference_ms'],
                                'clearance_evaluated': result.get('clearance_evaluated'),
                                'unchanged_unconfirmed_door':unchanged_unconfirmed_door(result,previous),
                                'matches_desktop_policy': result['state'] == item['desktop_state'],
                                'score_difference': abs(score-item['desktop_score']) if score is not None else None})
                if len(records)%25==0:
                    print(json.dumps({'replayed':len(records),'total':len(manifest['cases'])}),flush=True)
        finally:
            detector.close()
    blocked = [r for r in records if r['expected'] == 'open_blocked']
    clear = [r for r in records if r['expected'] == 'open_clear']
    closed = [r for r in records if r['expected'] == 'closed']
    obstacle_key='obstacles_warned_or_unchanged_door_abstention' if baseline else 'all_obstacles_warned'
    checks = {obstacle_key: all(r['state'] == 'open_blocked' or (baseline and r['unchanged_unconfirmed_door']) for r in blocked),
              'no_obstacle_clear_permission': all(r['can_close'] is not True for r in blocked),
              'closed_silent_state': all(r['state'] == 'closed' for r in closed),
              'clear_scene_acceptance_not_always_warning': sum(r['state'] == 'open_clear' for r in clear) >= len(clear)//2,
              'unknown_quality_rejected': all(r['state']=='unknown' for r in records if r['expected']=='unknown')}
    ordered = sorted(latencies)
    report = {'hardware_actions': False, 'fresh_observations_per_case':3, 'model_sha256': hashlib.sha256(args.model.read_bytes()).hexdigest(),
              'checks': checks, 'all_checks_passed': all(checks.values()), 'count': len(records),
              'confusion': dict(Counter(r['expected']+' -> '+r['state'] for r in records)),
              'desktop_policy_matches': sum(r['matches_desktop_policy'] for r in records),
              'blocked_warned':sum(r['state']=='open_blocked' for r in blocked),
              'blocked_unchanged_door_unknown':sum(r['unchanged_unconfirmed_door'] for r in blocked),
              'maximum_score_difference': max((r['score_difference'] or 0. for r in records), default=0.),
              'median_ms_by_expected_state': {expected: statistics.median(r['inference_ms'] for r in records if r['expected'] == expected)
                  for expected in sorted({r['expected'] for r in records})},
              'latency_ms': {'median': statistics.median(latencies),
                             'p95': ordered[min(len(ordered)-1, int(.95*len(ordered)))], 'max': max(latencies)},
              'results': records}
    args.output.write_text(json.dumps(report, indent=2, allow_nan=False)+'\n')
    print(json.dumps({k:v for k,v in report.items() if k != 'results'}, indent=2))
    if not report['all_checks_passed']: raise SystemExit(1)


if __name__ == '__main__': main()
