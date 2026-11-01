"""Verify installed IPv4/IPv6 access, retained capture state and saved files.

Read-only against the application/data; writes only a local verification report.
No CSRF token, Wi-Fi credential or camera image is included in that report.
"""
import argparse
from datetime import datetime, timezone
import hashlib
from io import BytesIO
import json
from pathlib import Path
import subprocess
from urllib.request import build_opener, ProxyHandler

from PIL import Image

DATA = Path('/var/lib/garage-capture')
DROP_IN = Path('/etc/systemd/network/10-netplan-wlan0.network.d/80-garage-roaming.conf')


def command(*args):
    return subprocess.run(args, capture_output=True, text=True, timeout=20, check=True).stdout.strip()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--baseline', type=Path, required=True)
    parser.add_argument('--report', type=Path, required=True)
    args = parser.parse_args()
    before = json.loads(args.baseline.read_text())
    opener = build_opener(ProxyHandler({}))
    addresses = ['http://127.0.0.1:8080', 'http://[::1]:8080']
    endpoints = {}
    states = []
    for base in addresses:
        with opener.open(base+'/api/status', timeout=12) as response:
            state = json.load(response)
            state.pop('csrf_token', None)
        with opener.open(base+'/', timeout=12) as response:
            dashboard = response.status == 200 and b'Start collection' in response.read()
        with opener.open(base+'/preview.jpg', timeout=12) as response:
            with Image.open(BytesIO(response.read())) as image:
                size = image.size
                image.verify()
        endpoints[base] = {'dashboard': dashboard, 'preview_size': list(size)}
        states.append(state)
    state = states[0]
    expected_size = (state['camera']['width'], state['camera']['height'])
    checks = {
        'ipv4_and_ipv6_http': all(item['dashboard'] for item in endpoints.values()),
        'live_camera_both_families': all(tuple(item['preview_size']) == expected_size for item in endpoints.values())
                                    and all(item['camera']['connected'] for item in states),
        'capture_state_preserved': state['capture']['running'] == before['status']['capture']['running'],
        'session_preserved': state['capture']['session_id'] == before['status']['capture']['session_id'],
        'settings_preserved': state['settings'] == before['status']['settings'],
        'capture_error_free': state['capture']['error'] is None,
        'original_files_preserved': all(hashlib.sha256((DATA/name).read_bytes()).hexdigest() == digest
                                        for name, digest in before['files'].items()),
        'all_previous_images_retained': state['capture']['total_images'] >= before['committed_images'],
        'service_enabled': command('systemctl', 'is-enabled', 'garage-capture.service') == 'enabled',
        'service_active': command('systemctl', 'is-active', 'garage-capture.service') == 'active',
        'roaming_drop_in_persistent': DROP_IN.is_file() and 'IgnoreCarrierLoss=5s' in DROP_IN.read_text(),
        'roaming_drop_in_effective': 'IgnoreCarrierLoss=5s' in command('sudo', '-n', 'networkctl', 'cat', '@wlan0'),
        'new_polling_script_served': False,
    }
    with opener.open(addresses[0]+'/static/app.js', timeout=12) as response:
        checks['new_polling_script_served'] = response.read() == (Path('/opt/garage-capture/current/static/app.js')).read_bytes()
    if before['status']['capture']['running']:
        checks['collection_continued_after_restart'] = state['capture']['total_images'] > before['committed_images']
    report = {'checked_at_utc': datetime.now(timezone.utc).isoformat(),
              'checks': checks, 'all_checks_passed': all(checks.values()),
              'endpoints': endpoints, 'original_images': before['committed_images'],
              'original_files': len(before['files']), 'status': state,
              'release': str(Path('/opt/garage-capture/current').resolve())}
    args.report.write_text(json.dumps(report, indent=2)+'\n')
    print(json.dumps({'all_checks_passed': report['all_checks_passed'], 'checks': checks,
                      'images': state['capture']['total_images'], 'running': state['capture']['running']}))
    assert report['all_checks_passed']


if __name__ == '__main__':
    main()
