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


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source-dir', type=Path, required=True)
    parser.add_argument('--model', type=Path, required=True)
    parser.add_argument('--manifest', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    sys.path.insert(0, str(args.source_dir.resolve()))
    from classifier import LinearSceneClassifier
    from detection import DetectionManager
    model = LinearSceneClassifier.load(args.model)
    manifest = json.loads(args.manifest.read_text())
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
                score = result['probabilities'].get('open_blocked')
                records.append({**item, 'state': result['state'], 'can_close': result['can_close'],
                                'raw_state': result['raw_model_state'], 'blocked_score': score,
                                'door_state': result['door_state'], 'decision_basis': result['decision_basis'],
                                'inference_ms': result['inference_ms'],
                                'clearance_evaluated': result.get('clearance_evaluated'),
                                'matches_desktop_policy': result['state'] == item['desktop_state'],
                                'score_difference': abs(score-item['desktop_score']) if score is not None else None})
        finally:
            detector.close()
    blocked = [r for r in records if r['expected'] == 'open_blocked']
    clear = [r for r in records if r['expected'] == 'open_clear']
    closed = [r for r in records if r['expected'] == 'closed']
    checks = {'all_obstacles_warned': all(r['state'] == 'open_blocked' for r in blocked),
              'no_obstacle_clear_permission': all(r['can_close'] is not True for r in blocked),
              'closed_silent_state': all(r['state'] == 'closed' for r in closed),
              'clear_scene_acceptance_not_always_warning': sum(r['state'] == 'open_clear' for r in clear) >= len(clear)//2}
    ordered = sorted(latencies)
    report = {'hardware_actions': False, 'model_sha256': hashlib.sha256(args.model.read_bytes()).hexdigest(),
              'checks': checks, 'all_checks_passed': all(checks.values()), 'count': len(records),
              'confusion': dict(Counter(r['expected']+' -> '+r['state'] for r in records)),
              'desktop_policy_matches': sum(r['matches_desktop_policy'] for r in records),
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
