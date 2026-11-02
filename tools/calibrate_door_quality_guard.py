"""Shrink a door-view radius while preserving recorded positives and rejecting probes.

Only a consumed development calibration. Overlapping photometric derivatives may
become Unknown; original reviewed positives must remain supported. Run the full
snapshot/quality/sequence audits and Pi replay before deploying the output.
"""
import argparse
import copy
from datetime import datetime, timezone
import hashlib
import json
import math
from pathlib import Path
import sys


def guarded_radius(actual, augmented, negatives, current):
    if not actual or not negatives:
        raise ValueError('Recorded positives and rejection probes are required.')
    values = [*actual, *augmented, *negatives, current]
    if any(not math.isfinite(v) or v < 0 for v in values):
        raise ValueError('Reference distances must be finite and nonnegative.')
    nearest_negative = min(negatives)
    if max(actual) >= nearest_negative:
        raise ValueError('Recorded positives overlap rejection probes; calibration refused.')
    supported = [v for v in augmented if v < nearest_negative]
    furthest = max([*actual, *supported])
    radius = min(current, (furthest+nearest_negative)/2)
    if not max(actual) <= radius < nearest_negative:
        raise ValueError('A shrinking radius cannot retain the recorded positives.')
    return radius


def calibrate(model, report):
    evaluations = report['evaluations']
    floor = model['thresholds']['min_confidence']
    def distances(rows):
        return [r['reference_rms'] for r in rows
                if r.get('candidate_state') == 'closed' and r.get('confidence', 0) >= floor]
    positives = [r for r in evaluations['fit_recorded_replay']['predictions'] if r['expected'] == 'closed']
    if any(r.get('candidate_state') != 'closed' or r.get('confidence', 0) < floor for r in positives):
        raise ValueError('The classifier does not confidently recognize all recorded closed views.')
    actual = distances(positives)
    augmented = distances([r for r in evaluations['lighting_blur_regression']['predictions']
                           if r['expected'] == 'closed'])
    negatives = distances(evaluations['excluded_view_rejection']['predictions']
                          + evaluations['quality_probe_rejection']['predictions'])
    previous = model['thresholds']['max_reference_rms_by_class']['closed']
    radius = guarded_radius(actual, augmented, negatives, previous)
    result = copy.deepcopy(model)
    result['thresholds']['max_reference_rms_by_class']['closed'] = radius
    evidence = {'previous_closed_radius': previous, 'closed_radius': radius,
                'maximum_actual_closed_rms': max(actual), 'nearest_negative_rms': min(negatives),
                'photometric_closed_outside_guard': sum(v > radius for v in augmented),
                'method': 'Retain every recorded positive and separable photometric positives; shrink before the nearest consumed negative.',
                'limitation': 'Consumed development calibration, not independent validation. Full replay is required.'}
    result.setdefault('training', {})['quality_guard_calibration'] = evidence
    return result, evidence


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source-model', type=Path, required=True)
    parser.add_argument('--source-report', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--reject-uniform-roi', action='store_true',
                        help='Enable the explicit uniform-ROI guard and recompute rejection-probe predictions first.')
    args = parser.parse_args()
    raw = args.source_model.read_bytes()
    digest = hashlib.sha256(raw).hexdigest()
    report = json.loads(args.source_report.read_text(encoding='utf-8'))
    if report.get('sha256') != digest:
        raise ValueError('Source model does not match the source report checksum.')
    if args.output.exists():
        raise ValueError('Preserve prior artifacts; choose a new output directory.')
    source = json.loads(raw)
    if args.reject_uniform_roi:
        root = Path(__file__).resolve().parents[1]
        sys.path[:0] = [str(root), str(root/'capture_service')]
        from door_state_v2 import DoorStateClassifier
        from tools.train_reviewed_door import quality_rejection_probes
        source['quality'] = {'reject_uniform_roi': True}
        classifier = DoorStateClassifier.from_dict(source)
        generated = {'quality-'+name: data for name, data in quality_rejection_probes()}
        frozen_hashes = {r['id']: r['jpeg_sha256'] for r in
                         report['training']['rejection_calibration']['quality_probes']}
        for key, data in generated.items():
            if hashlib.sha256(data).hexdigest() != frozen_hashes.get(key):
                raise ValueError('Generated quality probes differ; use the frozen preprocessing environment.')
        node = report['evaluations']['quality_probe_rejection']
        node['predictions'] = [dict(r, **classifier.predict(generated[r['id']])) for r in node['predictions']]
        node = report['evaluations']['excluded_view_rejection']
        node['predictions'] = [dict(r, **classifier.predict(Path(r['path']).read_bytes())) for r in node['predictions']]
    model, evidence = calibrate(source, report)
    evidence['reject_uniform_roi'] = args.reject_uniform_roi
    evidence['source_model_sha256'] = digest
    model['model_id'] = args.output.name+'-'+datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')
    args.output.mkdir(parents=True)
    target = args.output/'door-model.json'
    target.write_text(json.dumps(model, separators=(',', ':'), allow_nan=False)+'\n', encoding='utf-8')
    evidence['candidate_sha256'] = hashlib.sha256(target.read_bytes()).hexdigest()
    (args.output/'calibration-report.json').write_text(json.dumps(evidence, indent=2)+'\n', encoding='utf-8')
    print(json.dumps(evidence))


if __name__ == '__main__':
    main()
