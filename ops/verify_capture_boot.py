"""Read-only boot checks, plus a private baseline/report file; no reboot or playback.

Run on the Pi before/after an independently requested reboot. Credentials and
the per-process CSRF token are excluded from reports. Captured files are never
changed. The baseline belongs in /var/tmp so it survives a normal reboot.
"""
import argparse
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import subprocess
from urllib.request import urlopen

UNITS = ('garage-capture.service', 'garage-speaker-reconnect.timer',
         'bluetooth.service', 'bluealsa.service')
DATA = Path('/var/lib/garage-capture')


def command(*args):
    result = subprocess.run(args, capture_output=True, text=True, timeout=15)
    return result.stdout.strip()


def snapshot():
    with urlopen('http://127.0.0.1:8080/api/status', timeout=10) as response:
        state = json.load(response)
    state.pop('csrf_token', None)
    files = {}
    for name in ('images', 'thumbs'):
        for path in sorted((DATA / name).iterdir()):
            if path.is_file():
                files[str(path.relative_to(DATA))] = hashlib.sha256(path.read_bytes()).hexdigest()
    with urlopen('http://127.0.0.1:8080/', timeout=10) as response:
        web_ok = response.status == 200 and b'Start collection' in response.read()
    with urlopen('http://127.0.0.1:8080/preview.jpg', timeout=10) as response:
        preview_ok = response.status == 200 and response.read(2) == b'\xff\xd8'
    return {'checked_at_utc': datetime.now(timezone.utc).isoformat(),
            'boot_id': Path('/proc/sys/kernel/random/boot_id').read_text().strip(),
            'release': str(Path('/opt/garage-capture/current').resolve()),
            'status': state, 'files': files, 'web_ok': web_ok, 'preview_ok': preview_ok,
            'units': {unit: {'enabled': command('systemctl', 'is-enabled', unit),
                             'active': command('systemctl', 'is-active', unit)}
                      for unit in UNITS}}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('phase', choices=('before', 'after'))
    parser.add_argument('--baseline', type=Path, required=True)
    parser.add_argument('--report', type=Path)
    args = parser.parse_args()
    current = snapshot()
    if args.phase == 'before':
        with args.baseline.open('x', encoding='utf-8') as stream:
            json.dump(current, stream, indent=2)
            stream.write('\n')
        print(json.dumps({'baseline': str(args.baseline), 'boot_id': current['boot_id'],
                          'images': current['status']['capture']['total_images'],
                          'capture_running': current['status']['capture']['running']}))
        return
    before = json.loads(args.baseline.read_text())
    old, new = before['status'], current['status']
    expected = 'Image collection resumed.' if old['capture']['running'] else 'Ready to start collection.'
    checks = {
        'boot_id_changed': current['boot_id'] != before['boot_id'],
        'services_enabled_and_active': all(value == {'enabled': 'enabled', 'active': 'active'}
                                           for value in current['units'].values()),
        'webui_available': current['web_ok'],
        'camera_connected_with_jpeg': new['camera']['connected'] and current['preview_ok'],
        'capture_state_preserved': new['capture']['running'] == old['capture']['running'],
        'capture_error_free': new['capture']['error'] is None,
        'settings_preserved': new['settings'] == old['settings'],
        'original_files_preserved': all(current['files'].get(name) == digest
                                        for name, digest in before['files'].items()),
        'original_count_preserved': new['capture']['total_images'] >= old['capture']['total_images'],
        'audio_preference_preserved': new['announcements']['enabled'] == old['announcements']['enabled'],
        'startup_speech_completed': (not new['announcements'].get('startup_pending', True)
                                   and new['announcements']['last_message'] == expected
                                   and new['announcements']['error'] is None
                                   and new['speaker']['last_spoken_text'] == expected),
    }
    result = {'checks': checks, 'all_checks_passed': all(checks.values()),
              'previous_boot_id': before['boot_id'], 'original_files': len(before['files']),
              'expected_startup_phrase': expected, 'after': current}
    if args.report:
        args.report.write_text(json.dumps(result, indent=2)+'\n')
    print(json.dumps({key: result[key] for key in ('all_checks_passed', 'checks', 'expected_startup_phrase')}))
    if not result['all_checks_passed']:
        raise SystemExit(1)


if __name__ == '__main__':
    main()
