"""Pi smoke check: model replay/latency, LAN routes and mode persistence.

Uses existing saved JPEGs; never opens a second camera handle, operates a door,
or removes captured data. Leaves Detection selected, with music enabled after
the checks. Credentials and CSRF tokens are never written to the report.
"""
import argparse
from collections import Counter
import csv
import hashlib
import json
from pathlib import Path
import statistics
import subprocess
import sys
import time
from urllib.error import HTTPError, URLError
from urllib.request import build_opener, ProxyHandler, Request

sys.path.insert(0, '/opt/garage-capture/current')
from classifier import LinearSceneClassifier, CLASSES

DATA = Path('/var/lib/garage-capture')
BASE = 'http://127.0.0.1:8080'
HTTP = build_opener(ProxyHandler({}))


def status(base=BASE):
    return json.load(HTTP.open(base+'/api/status', timeout=12))


def post(path, payload):
    token = status()['csrf_token']
    req = Request(BASE+path, data=json.dumps(payload).encode(), method='POST',
                  headers={'Content-Type': 'application/json', 'X-CSRF-Token': token})
    return json.load(HTTP.open(req, timeout=12))


def wait_assessment():
    for _ in range(40):
        try:
            s = status()
            if s['camera']['connected'] and s['detection']['frame_age_seconds'] is not None:
                return s
        except (OSError, URLError, ValueError):
            pass
        time.sleep(.5)
    raise RuntimeError('No live detection frame after restart')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--labels', type=Path, required=True)
    parser.add_argument('--baseline', type=Path, required=True)
    parser.add_argument('--report', type=Path, required=True)
    args = parser.parse_args()
    before = json.loads(args.baseline.read_text())
    initial = status()
    checks = {
        'collection_preserved_on_install': initial['capture']['running'] == before['status']['capture']['running'],
        'session_preserved_on_install': initial['capture']['session_id'] == before['status']['capture']['session_id'],
        'settings_preserved_on_install': initial['settings'] == before['status']['settings'],
        'model_installed_without_auto_switch': initial['detection']['model']['available'] and initial['detection']['operation_mode'] == 'collect',
        'all_originals_unchanged': all(hashlib.sha256((DATA/name).read_bytes()).hexdigest() == digest
                                     for name, digest in before['files'].items()),
    }
    model = LinearSceneClassifier.load(DATA/'models'/'active.json')
    with args.labels.open(newline='', encoding='utf-8-sig') as stream:
        labels = list(csv.DictReader(stream))
    replay, times = Counter(), []
    for row in labels:
        if row['label'] == 'exclude':
            continue
        data = (DATA/'images'/row['filename']).read_bytes()
        # Earlier commissioning images deliberately have landscape dimensions.
        t = time.perf_counter()
        result = model.predict(data, rotation_degrees=90)
        times.append((time.perf_counter()-t)*1000)
        replay[row['label']+' -> '+result['state']] += 1
    checks['known_training_replay'] = all(replay[c+' -> '+c] == sum(r['label'] == c for r in labels) for c in CLASSES)
    checks['challenge_rejected'] = replay['unknown -> unknown'] == sum(r['label'] == 'unknown' for r in labels)
    for base, name in ((BASE, 'ipv4'), ('http://[::1]:8080', 'ipv6')):
        s = status(base)
        page = HTTP.open(base+'/', timeout=12).read()
        js = HTTP.open(base+'/static/app.js', timeout=12).read()
        preview = HTTP.open(base+'/preview.jpg', timeout=12).read()
        checks[name+'_ui_and_camera'] = (b'detect-mode-button' in page and b'/api/operation' in js
                                        and preview.startswith(b'\xff\xd8') and s['camera']['connected'])
    post('/api/detection/settings', {'audio_enabled': False})
    detected = post('/api/operation', {'mode': 'detect'})
    checks['detect_pauses_saving'] = not detected['capture']['running']
    try:
        post('/api/start', {})
        checks['start_rejected_in_detection'] = False
    except HTTPError as exc:
        checks['start_rejected_in_detection'] = exc.code == 409
    observed = wait_assessment()
    checks['live_inference'] = observed['detection']['frame_age_seconds'] <= 3 and observed['detection']['inference_ms'] is not None
    post('/api/operation', {'mode': 'collect'})
    resumed = status()
    checks['collection_restores_prior_state'] = resumed['capture']['running'] == before['status']['capture']['running']
    post('/api/operation', {'mode': 'detect'})
    subprocess.run(['sudo', '-n', 'systemctl', 'restart', 'garage-capture.service'], check=True, timeout=45)
    final = wait_assessment()
    checks['detect_and_mute_survive_restart'] = (final['detection']['operation_mode'] == 'detect'
                          and not final['detection']['audio_enabled'] and not final['capture']['running'])
    checks['capture_settings_unchanged'] = final['settings'] == before['status']['settings']
    post('/api/detection/settings', {'audio_enabled': True})
    final = status()
    final.pop('csrf_token', None)
    checks['service_enabled'] = subprocess.run(['systemctl', 'is-enabled', 'garage-capture.service'], capture_output=True, text=True).stdout.strip() == 'enabled'
    if final['detection']['state'] == 'closed':
        checks['closed_silent'] = final['detection']['audio']['pending'] is None and not final['detection']['audio']['busy']
    report = {'checks': checks, 'passed': all(checks.values()),
              'replay_is_in_sample_not_test_accuracy': dict(replay),
              'pi_inference_ms': {'median': statistics.median(times), 'max': max(times), 'frames': len(times)},
              'status': final,
              'service_memory_bytes': subprocess.run(['systemctl', 'show', 'garage-capture.service', '-p', 'MemoryCurrent', '--value'], capture_output=True, text=True).stdout.strip()}
    args.report.write_text(json.dumps(report, indent=2, allow_nan=False)+'\n')
    print(json.dumps({k: v for k, v in report.items() if k != 'status'}, indent=2))
    if not report['passed']:
        raise SystemExit(1)


if __name__ == '__main__':
    main()
