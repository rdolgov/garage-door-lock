"""Install sparse Open-door image sampling without restarting the detector.

Run on the existing Pi with sudo: python3 SCRIPT HELPER EXPECTED_SHA256.
Only the new sampler/helper units are changed. Existing hourly capture,
detector/model/settings, audio and original images are preserved.
"""
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys

ROOT = Path('/opt/garage-capture/automation')
UNITS = Path('/etc/systemd/system')
SERVICE = 'garage-open-door-snapshot.service'
TIMER = 'garage-open-door-snapshot.timer'
UNIT = '''[Unit]
Description=Collect unreviewed garage images while the detected door is open
After=garage-capture.service

[Service]
Type=oneshot
User=robot
Group=robot
ExecStart=/usr/bin/python3 /opt/garage-capture/automation/open_door_snapshot.py
TimeoutStartSec=40
UMask=0077
NoNewPrivileges=true
ProtectSystem=strict
ProtectHome=true
PrivateTmp=true
ReadWritePaths=/var/lib/garage-capture
'''
CLOCK = '''[Unit]
Description=Check for Open-door image collection every fifteen seconds

[Timer]
OnBootSec=30s
OnUnitInactiveSec=15s
AccuracySec=1s
Unit=garage-open-door-snapshot.service

[Install]
WantedBy=timers.target
'''


def run(*args, timeout=60):
    return subprocess.check_output(args, text=True, stderr=subprocess.STDOUT,
                                   timeout=timeout).strip()


def unit_state(action, name):
    result = subprocess.run(['systemctl', action, name], text=True,
                            capture_output=True, timeout=15)
    return result.stdout.strip()


def main():
    if os.geteuid() != 0:
        raise RuntimeError('Use the existing Pi sudo permission.')
    source = Path(sys.argv[1])
    raw = source.read_bytes()
    if hashlib.sha256(raw).hexdigest() != sys.argv[2]:
        raise ValueError('Open-door snapshot helper checksum mismatch.')
    compile(raw, str(source), 'exec')
    if run('systemctl', 'is-active', 'garage-capture.service') != 'active':
        raise RuntimeError('The existing camera service must already be active.')
    if not (ROOT/'hourly_snapshot.py').is_file():
        raise RuntimeError('The existing local snapshot API helper is missing.')
    ROOT.mkdir(parents=True, exist_ok=True)
    files = {ROOT/'open_door_snapshot.py': raw,
             UNITS/SERVICE: UNIT.encode(), UNITS/TIMER: CLOCK.encode()}
    previous = {path: path.read_bytes() if path.exists() else None for path in files}
    prior_active = unit_state('is-active', TIMER) == 'active'
    prior_enabled = unit_state('is-enabled', TIMER) == 'enabled'
    backup = ROOT/'backups'/datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')
    backup.mkdir(parents=True)
    for path, old in previous.items():
        if old is not None:
            (backup/path.name).write_bytes(old)
    try:
        # Serialize a helper update with any prior sampler invocation. This
        # never stops/restarts garage-capture.service or its camera process.
        if prior_active:
            run('systemctl', 'stop', TIMER)
        if previous[UNITS/SERVICE] is not None:
            run('systemctl', 'stop', SERVICE)
        for path, data in files.items():
            temporary = path.with_name(path.name+'.next')
            temporary.write_bytes(data)
            os.chmod(temporary, 0o644)
            os.replace(temporary, path)
        run('systemd-analyze', 'verify', str(UNITS/SERVICE), str(UNITS/TIMER))
        run('systemctl', 'daemon-reload')
        run('systemctl', 'enable', '--now', TIMER)
        run('systemctl', 'start', SERVICE, timeout=50)
        receipt = json.loads(Path('/var/lib/garage-capture/open-door-snapshot.json').read_text())
        if receipt.get('schema_version') != 1 or receipt.get('error'):
            raise RuntimeError('Sampler commissioning failed: '+str(receipt.get('error', 'invalid receipt')))
        print(json.dumps({'installed': True,
            'helper_sha256': hashlib.sha256(raw).hexdigest(),
            'timer_active': run('systemctl', 'is-active', TIMER),
            'timer_enabled': run('systemctl', 'is-enabled', TIMER),
            'next_run_monotonic': run('systemctl', 'show', TIMER,
                                      '--property=NextElapseUSecMonotonic', '--value'),
            'receipt': receipt, 'backup': str(backup)}))
    except BaseException:
        subprocess.run(['systemctl', 'stop', TIMER], check=False)
        subprocess.run(['systemctl', 'stop', SERVICE], check=False)
        if not prior_enabled:
            subprocess.run(['systemctl', 'disable', TIMER], check=False)
        for path, old in previous.items():
            if old is None:
                path.unlink(missing_ok=True)
            else:
                path.write_bytes(old)
        run('systemctl', 'daemon-reload')
        if prior_active:
            run('systemctl', 'start', TIMER)
        raise


if __name__ == '__main__':
    main()
