"""Read-only checks of the audited Pi installation, preserving local evidence.

Run on the Pi after installation. Baseline JSON contains status (without CSRF),
relative image paths/SHA256 under files, and committed_images. No image content,
CSRF token or credentials are written to the report. No hardware controls exist.
"""
import argparse
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
import hashlib
from io import BytesIO
import json
from pathlib import Path
import subprocess
import sys
import time
from urllib.request import build_opener, ProxyHandler

from PIL import Image

DATA = Path('/var/lib/garage-capture')
sys.path.insert(0, '/opt/garage-capture/current')
from classifier import LinearSceneClassifier


def request(base, path):
    started = time.monotonic()
    with build_opener(ProxyHandler({})).open(base+path, timeout=5) as response:
        body = response.read()
        return response.status, body, time.monotonic()-started


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--baseline', type=Path, required=True)
    parser.add_argument('--report', type=Path, required=True)
    parser.add_argument('--expected-clearance-enabled', action='store_true')
    parser.add_argument('--expected-mode', choices=['collect', 'detect'], default='collect')
    parser.add_argument('--expected-state', choices=['closed', 'open_clear', 'open_blocked', 'unknown'])
    parser.add_argument('--expected-model-sha256')
    args = parser.parse_args()
    before = json.loads(args.baseline.read_text())
    observations = []
    for base in ['http://127.0.0.1:8080', 'http://[::1]:8080']:
        code, body, elapsed = request(base, '/api/status')
        state = json.loads(body)
        state.pop('csrf_token', None)
        root_code, root, _ = request(base, '/')
        preview_code, preview, _ = request(base, '/preview-small.jpg')
        with Image.open(BytesIO(preview)) as image:
            dimensions = image.size
            image.verify()
        observations.append({'base': base, 'status_code': code,
                             'status_seconds': elapsed, 'status': state,
                             'root_ok': root_code == 200 and b'clearance' in root.lower(),
                             'preview_ok': preview_code == 200 and max(dimensions) <= 854})
    base = observations[0]['base']
    with ThreadPoolExecutor(max_workers=4) as pool:
        polls = list(pool.map(lambda _: request(base, '/api/status'), range(12)))
    active = DATA/'models/active.json'
    withheld = DATA/'models/under-review-v3.json'
    model = LinearSceneClassifier.load(active)
    metadata = model.metadata()
    _, jpeg, _ = request(base, '/preview.jpg')
    prediction = model.predict(jpeg, rotation_degrees=90)
    state = observations[0]['status']
    checks = {
        'ipv4_ipv6_dashboard_and_preview': all(r['root_ok'] and r['preview_ok'] for r in observations),
        'collection_running_as_requested': state['capture']['running'] ==
            (before['status']['capture']['running'] if args.expected_mode == 'collect' else False),
        'session_preserved': state['capture']['session_id'] == before['status']['capture']['session_id'],
        'settings_preserved': state['settings'] == before['status']['settings'],
        'old_images_unchanged': bool(before['files']) and all(
            (DATA/name).is_file() and hashlib.sha256((DATA/name).read_bytes()).hexdigest() == digest
            for name, digest in before['files'].items()),
        'image_count_retained': state['capture']['total_images'] >= before['committed_images'],
        'requested_operation_mode': state['detection']['operation_mode'] == args.expected_mode,
        'camera_live_error_free': state['camera']['connected'] and state['camera']['error'] is None,
        'clearance_enabled_as_requested': metadata['clearance_enabled'] == args.expected_clearance_enabled,
        'disabled_reason_consistent': bool(state['detection'].get('clearance_disabled_reason')) == (not args.expected_clearance_enabled),
        'no_permission_for_closed_unknown': state['detection']['state'] not in ('closed', 'unknown') or state['detection']['can_close'] is None,
        'detection_audio_mode': state['detection']['audio']['active'] == (args.expected_mode == 'detect'),
        'expected_live_state': args.expected_state is None or state['detection']['state'] == args.expected_state,
        'closed_detection_music_silent': state['detection']['state'] != 'closed' or
            (state['detection']['audio'].get('pending') is None and not state['detection']['audio'].get('busy')),
        'localized_head_loaded': not args.expected_clearance_enabled or metadata.get('clearance_model', {}).get('feature_schema') == 'threshold-hatch-hog-gray-v1',
        'closed_skips_clearance_when_door_first': metadata.get('pipeline') != 'door_position_then_clearance' or
            state['detection']['state'] != 'closed' or state['detection'].get('clearance_evaluated') is False,
        'expected_model_checksum': args.expected_model_sha256 is None or hashlib.sha256(active.read_bytes()).hexdigest() == args.expected_model_sha256,
        'new_door_head_loaded': metadata['door_model']['feature_schema'] == 'door-roi-graynorm10x15-gradients-v2',
        'failed_baseline_preserved': withheld.is_file() and hashlib.sha256(withheld.read_bytes()).hexdigest()
            == 'b28fe7cf42dccbc2a91b63d6dc633d0d2d18b6c6161b134d25e8f00f479f6e23',
        'parallel_status_polls': all(r[0] == 200 for r in polls),
        'service_enabled': subprocess.check_output(['systemctl', 'is-enabled', 'garage-capture.service'], text=True).strip() == 'enabled',
        'service_active': subprocess.check_output(['systemctl', 'is-active', 'garage-capture.service'], text=True).strip() == 'active',
    }
    report = {'checked_at': datetime.now(timezone.utc).isoformat(),
              'checks': checks, 'all_checks_passed': all(checks.values()),
              'observations': observations, 'poll_count': len(polls),
              'maximum_poll_seconds': max(r[2] for r in polls),
              'original_images_checked': len(before['files']),
              'model_sha256': hashlib.sha256(active.read_bytes()).hexdigest(),
              'live_raw_prediction': prediction,
              'release': str(Path('/opt/garage-capture/current').resolve())}
    args.report.write_text(json.dumps(report, indent=2, allow_nan=False)+'\n')
    print(json.dumps({k: report[k] for k in ['all_checks_passed', 'checks', 'maximum_poll_seconds', 'original_images_checked', 'model_sha256', 'live_raw_prediction']}))
    if not report['all_checks_passed']:
        raise SystemExit(1)


if __name__ == '__main__':
    main()
