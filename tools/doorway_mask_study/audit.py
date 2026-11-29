"""Compare a frozen doorway-clearance arm with the deployed model's desktop reference."""
import argparse
from collections import Counter, defaultdict
from datetime import datetime
from hashlib import sha256
from io import BytesIO
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

from PIL import Image

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT), str(ROOT / 'capture_service')]
from classifier import LinearSceneClassifier
from detection import DetectionManager
from ops.replay_composite_candidate import Collection
from tools.train_doorway_mask import ARMS, Scorer, digest, raw_image, read, save, verify_plan


def score_inputs(rows, baseline, scorer):
    margins = {}
    for start in range(0, len(rows), 16):
        inputs = {}
        for row in rows[start:start + 16]:
            key = row['id']
            if key in margins or key in inputs or key != row['sha256']:
                raise ValueError(f'Duplicate or inconsistent content ID: {key}')
            raw = raw_image(row)
            with Image.open(BytesIO(raw)) as image:
                if image.size != (720, 1280):
                    if baseline[key]['state'] != 'unknown':
                        raise ValueError(f'Wrong geometry without a baseline rejection: {key}')
                    margins[key] = None
                    continue
            inputs[key] = raw
        if inputs:
            margins.update(zip(inputs, scorer.score_bytes(list(inputs.values())), strict=True))
    if margins.keys() != baseline.keys():
        raise ValueError('The manifest and baseline cover different images.')
    return margins


def decision(baseline, margin, cutoff, policy):
    previous = baseline['state']
    if previous not in ('open_clear', 'open_blocked'):
        return previous
    if margin is None:
        raise ValueError('Confirmed Open requires a clearance score.')
    if baseline['protected_veto']:
        return previous if policy == 'guarded' else 'open_blocked'
    if policy == 'guarded':
        return 'open_clear' if previous == 'open_clear' or margin >= cutoff else 'open_blocked'
    return 'open_clear' if margin >= 0 else 'open_blocked'


def photo_metrics(cases, baseline, decisions, margins):
    groups, changed, misses, ambiguous = defaultdict(Counter), [], [], []
    for case in cases:
        key = case['sha256']
        truth, previous, updated = case['expected'], baseline[key]['state'], decisions[key]
        clear, blocked = truth == 'open_clear', truth == 'open_blocked'
        groups[case['group']].update({
            'cases': 1, 'baseline_correct': truth == previous, 'candidate_correct': truth == updated,
            'changes': previous != updated, 'clear_examples': clear, 'blocked_examples': blocked,
            'baseline_clear_warnings': clear and previous == 'open_blocked',
            'candidate_clear_warnings': clear and updated == 'open_blocked',
            'baseline_missed_obstacle_clear': blocked and previous == 'open_clear',
            'candidate_missed_obstacle_clear': blocked and updated == 'open_clear',
            'baseline_missed_obstacle_closed': blocked and previous == 'closed',
            'candidate_missed_obstacle_closed': blocked and updated == 'closed',
            'lost_correct_obstacle': blocked and previous == 'open_blocked' and previous != updated,
            'lost_correct_clear': clear and previous == 'open_clear' and previous != updated,
        })
        if previous != updated:
            difference = {**case, 'from': previous, 'to': updated, 'logit_margin': margins[key]}
            changed.append(difference)
            if blocked and updated in ('open_clear', 'closed'):
                misses.append(difference)
            if truth in ('unknown', 'uncertain') and updated == 'open_clear':
                ambiguous.append(difference)
    return dict(groups=groups, changed=changed, new_obstacle_miss_cases=misses, new_ambiguous_clear=ambiguous)


class PairedClassifier:
    clearance_enabled = True

    def __init__(self, active, baseline, decisions):
        self.active, self.baseline, self.decisions = active, baseline, decisions
        self.motion_guard = active.motion_guard

    def metadata(self):
        return self.active.metadata()

    def predict(self, jpeg, *, rotation_degrees):
        key = sha256(jpeg).hexdigest()
        prediction = self.active.predict(jpeg, rotation_degrees=rotation_degrees)
        if prediction['state'] != self.baseline[key]['state']:
            raise ValueError(f'Frozen baseline differs from reference at {key}.')
        if prediction['state'] != self.decisions[key]:
            prediction.update(state=self.decisions[key], clearance_evaluated=True, confidence=None)
        return prediction


def temporal_replay(model, frames, stride, offset):
    collection = Collection()
    start = datetime.fromisoformat(frames[0]['sampled_at'])
    decisions = []
    with TemporaryDirectory(prefix='garage-mask-audit-') as temp:
        folder = Path(temp)
        (folder / 'models').mkdir()
        (folder / 'models/active.json').write_text('{}', encoding='utf-8')
        detector = DetectionManager(collection, folder, clock=lambda: collection.camera.timestamp,
                                    classifier_loader=lambda _: model)
        detector.set_mode('detect', return_status=False)
        try:
            for index, frame in enumerate(frames):
                jpeg = Path(frame['path']).read_bytes()
                if sha256(jpeg).hexdigest() != frame['image_sha256']:
                    raise ValueError(f"Sequence image changed: {frame['image_sha256']}")
                # Keep the reference runner's arithmetic/order for timestamp boundaries.
                stamp = 1000. + datetime.fromisoformat(frame['sampled_at']).timestamp() - start.timestamp()
                collection.camera.data, collection.camera.timestamp = jpeg, stamp
                if stride != 1:
                    detector._update_motion(detector._motion, detector._generation, jpeg, stamp)
                if index % stride == offset:
                    detector._observe_once()
                status = detector.status()
                decisions.append({k: status[k] for k in ('state', 'can_close', 'decision_basis', 'door_motion')}
                                 | {'phase': frame['policy_phase']})
        finally:
            detector.close()
    stable = [r for r in decisions if r['phase'] == 'static_clear'][2:]
    closing = [r for r in decisions if r['phase'] == 'closing']
    return dict(stable_clear=sum(r['can_close'] is True for r in stable), stable_frames=len(stable),
                closing_clear=sum(r['can_close'] is True for r in closing), closing_frames=len(closing),
                decisions=decisions)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--run', type=Path, required=True, help='Local frozen study directory.')
    parser.add_argument('--arm', choices=ARMS, required=True)
    parser.add_argument('--reference', type=Path, required=True, help='Prior model JSON with embedded ONNX.')
    parser.add_argument('--reference-sha256', required=True, help='Expected SHA-256 of that JSON file.')
    parser.add_argument('--output', type=Path, required=True, help='New report path.')
    args = parser.parse_args()
    if args.output.exists():
        parser.error('Choose a new report path.')
    verify_plan(args.run)
    frozen_path, manifest_path = args.run / 'release-baselines.json', args.run / 'release-manifest.json'
    frozen = read(frozen_path)
    if digest(args.reference) != args.reference_sha256 or read(args.reference)['onnx_sha256'] != frozen['reference_onnx']:
        parser.error('The reference bundle or its ONNX graph differs from the requested comparison.')
    active = LinearSceneClassifier.load(args.reference)
    scorer = Scorer(args.run, args.arm)
    baseline, sequences = frozen['baseline'], frozen['sequences']
    margins = score_inputs(read(manifest_path)['rows'], baseline, scorer)
    configurations = [('closing', 'closing', 1, 0), ('closing_half', 'closing', 2, 1),
                      ('raised_hatch', 'raised_hatch', 1, 0)]
    prior = {name: temporal_replay(active, sequences[key], stride, offset)
             for name, key, stride, offset in configurations}
    report = dict(arm=args.arm, cutoff=scorer.cutoff, source_baseline=frozen['model_id'],
                  reference_sha256=args.reference_sha256, reference_onnx=frozen['reference_onnx'],
                  release_baselines_sha256=digest(frozen_path), release_manifest_sha256=digest(manifest_path),
                  candidate_onnx_sha256=digest(args.run / 'arms' / args.arm / 'model.onnx'))
    for policy in ('guarded', 'direct'):
        outcomes = {k: decision(previous, margins[k], scorer.cutoff, policy) for k, previous in baseline.items()}
        result = photo_metrics(frozen['cases'], baseline, outcomes, margins)
        model = PairedClassifier(active, baseline, outcomes)
        result['sequences'] = {}
        for name, key, stride, offset in configurations:
            after = temporal_replay(model, sequences[key], stride, offset)
            before = prior[name]
            result['sequences'][name] = dict(baseline=before, candidate=after,
                                             same_decisions=before['decisions'] == after['decisions'])
        report[policy] = result
    save(args.output, report)


if __name__ == '__main__':
    main()
