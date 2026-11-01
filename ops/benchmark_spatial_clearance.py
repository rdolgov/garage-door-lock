"""Dry-run a frozen spatial model against desktop-scored JPEGs, without devices.

Example (Pi scratch directory):
  python3 benchmark_spatial_clearance.py --module-dir /tmp/spatial-bench \
      --model /tmp/spatial-bench/model.json --manifest /tmp/spatial-bench/cases.json \
      --output /tmp/spatial-bench/result.json

Manifest: a JSON list, or an object containing cases/records/items. Each record
requires path (absolute), expected_state and expected_desktop_score; optional
id and image_sha256 add provenance. Only the supplied runtime module and image
files are read. No camera service, audio, GPIO or live settings are accessed.
"""
import argparse
from datetime import datetime, timezone
import hashlib
import importlib.util
import json
import math
from pathlib import Path
import platform
import statistics
import sys
import time


def sha256(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def percentile(values, fraction):
    if not values:
        return None
    values = sorted(values)
    position = (len(values)-1)*fraction
    left, right = math.floor(position), math.ceil(position)
    return values[left] + (values[right]-values[left])*(position-left)


def latency_summary(values):
    return {'count': len(values), 'median': statistics.median(values) if values else None,
            'p95': percentile(values, .95), 'max': max(values) if values else None}


def peak_rss_kib():
    try:
        import resource
        value = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
        return value / 1024 if sys.platform == 'darwin' else value
    except (ImportError, AttributeError):
        return None


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--module-dir', type=Path, required=True)
    parser.add_argument('--model', type=Path, required=True)
    parser.add_argument('--manifest', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--score-tolerance', type=float, default=1e-8)
    parser.add_argument('--warmup', type=int, default=2)
    args = parser.parse_args()
    if not math.isfinite(args.score_tolerance) or not 0 <= args.score_tolerance <= .1:
        parser.error('--score-tolerance must be finite and between 0 and .1')
    if not 0 <= args.warmup <= 20:
        parser.error('--warmup must be between 0 and 20')
    module_path = args.module_dir.resolve()/'spatial_clearance.py'
    if not module_path.is_file():
        raise ValueError('Supplied module directory lacks spatial_clearance.py')
    spec = importlib.util.spec_from_file_location('spatial_clearance_dry_run', module_path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    manifest = json.loads(args.manifest.read_text(encoding='utf-8'))
    if isinstance(manifest, list):
        records, manifest_metadata = manifest, {}
    elif isinstance(manifest, dict):
        record_key = next((key for key in ('cases', 'records', 'items') if isinstance(manifest.get(key), list)), None)
        if record_key is None:
            raise ValueError('Manifest requires a cases, records or items array')
        records = manifest[record_key]
        manifest_metadata = {key: value for key, value in manifest.items() if key != record_key}
    else:
        raise ValueError('Manifest must be an array or object')
    if not 1 <= len(records) <= 10000:
        raise ValueError('Manifest must contain 1 to 10000 cases')
    for index, record in enumerate(records):
        if not isinstance(record, dict) or not isinstance(record.get('path'), str) or not Path(record['path']).is_absolute():
            raise ValueError('Case '+str(index)+' requires an absolute image path')
        if record.get('expected_state') not in ('open_clear', 'open_blocked', 'unknown'):
            raise ValueError('Case '+str(index)+' has an invalid expected state')
        score = record.get('expected_desktop_score')
        if isinstance(score, bool) or not isinstance(score, (int, float)) or not math.isfinite(score) or not 0 <= score <= 1:
            raise ValueError('Case '+str(index)+' requires a finite desktop blocked score')
    model_sha, module_sha, manifest_sha = sha256(args.model), sha256(module_path), sha256(args.manifest)
    started = time.perf_counter()
    model = module.SpatialClearanceClassifier.load(args.model)
    load_ms = (time.perf_counter()-started)*1000
    warmup_errors = []
    for _ in range(args.warmup):
        try:
            model.predict(Path(records[0]['path']).read_bytes(), rotation_degrees=90)
        except Exception as exc:
            warmup_errors.append(str(exc)[:300])
    results, infer_times, io_times, total_times = [], [], [], []
    state_counts, mismatches, errors = {}, [], []
    for index, record in enumerate(records):
        result = {'id': record.get('id', index+1), 'path': record['path'],
                  'expected_state': record['expected_state'],
                  'expected_desktop_score': record['expected_desktop_score']}
        case_started = time.perf_counter()
        try:
            data = Path(record['path']).read_bytes()
            io_ms = (time.perf_counter()-case_started)*1000
            image_sha = hashlib.sha256(data).hexdigest()
            supplied_sha = record.get('image_sha256')
            if supplied_sha is not None and supplied_sha != image_sha:
                raise ValueError('JPEG hash differs from desktop manifest')
            infer_started = time.perf_counter()
            prediction = model.predict(data, rotation_degrees=90)
            infer_ms = (time.perf_counter()-infer_started)*1000
            score = prediction.get('blocked_score')
            if score is None or not math.isfinite(score):
                raise ValueError(prediction.get('error') or 'Prediction returned no finite blocked score')
            state_match = prediction['state'] == record['expected_state']
            difference = abs(score-record['expected_desktop_score'])
            score_match = difference <= args.score_tolerance
            result.update(prediction=prediction, image_sha256=image_sha, io_ms=io_ms, inference_ms=infer_ms,
                          total_ms=(time.perf_counter()-case_started)*1000,
                          state_matches_desktop=state_match, score_matches_desktop=score_match,
                          score_absolute_difference=difference)
            infer_times.append(infer_ms); io_times.append(io_ms); total_times.append(result['total_ms'])
            state_counts[prediction['state']] = state_counts.get(prediction['state'], 0)+1
            if not state_match or not score_match:
                mismatches.append(result['id'])
        except Exception as exc:
            result.update(error=str(exc)[:500], state_matches_desktop=False, score_matches_desktop=False,
                          total_ms=(time.perf_counter()-case_started)*1000)
            errors.append(result['id'])
        results.append(result)
    all_parity = not mismatches and not errors
    report = {'created_at': datetime.now(timezone.utc).isoformat(), 'dry_run_only': True,
              'hardware_actions': False, 'model': str(args.model.resolve()), 'module': str(module_path),
              'model_sha256': model_sha, 'module_sha256': module_sha, 'manifest_sha256': manifest_sha,
              'manifest_metadata': manifest_metadata, 'model_metadata': model.metadata(),
              'environment': {'python': platform.python_version(), 'machine': platform.machine(),
                              'platform': platform.platform(), 'peak_rss_kib': peak_rss_kib()},
              'model_load_ms': load_ms, 'warmup_count': args.warmup, 'warmup_errors': warmup_errors,
              'count': len(records), 'successful_inferences': len(infer_times), 'state_counts': state_counts,
              'inference_latency_ms': latency_summary(infer_times), 'file_read_latency_ms': latency_summary(io_times),
              'total_case_latency_ms': latency_summary(total_times), 'score_tolerance': args.score_tolerance,
              'all_scores_and_states_match_desktop': all_parity, 'parity_mismatch_ids': mismatches,
              'error_ids': errors, 'max_score_absolute_difference': max(
                  (r.get('score_absolute_difference', 0.) for r in results), default=0.),
              'files_unchanged_during_run': model_sha == sha256(args.model) and module_sha == sha256(module_path)
                  and manifest_sha == sha256(args.manifest), 'results': results}
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, indent=2, allow_nan=False)+'\n', encoding='utf-8')
    print(json.dumps({key: report[key] for key in ('dry_run_only', 'count', 'successful_inferences', 'state_counts',
          'inference_latency_ms', 'model_load_ms', 'all_scores_and_states_match_desktop',
          'max_score_absolute_difference', 'parity_mismatch_ids', 'error_ids', 'files_unchanged_during_run')}, indent=2))
    return 0 if all_parity and report['files_unchanged_during_run'] else 1


if __name__ == '__main__':
    try:
        raise SystemExit(main())
    except Exception as exc:
        print(json.dumps({'fatal_error': str(exc)[:500], 'dry_run_only': True}), file=sys.stderr)
        raise SystemExit(2)
