"""Install this project's hourly Pi snapshot timer, preserving the running detector.

Run remotely using the existing sudo permission: python3 SCRIPT HELPER SHA256.
"""
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys

ROOT = Path('/opt/garage-capture/automation')
SERVICE = 'garage-hourly-snapshot.service'
TIMER = 'garage-hourly-snapshot.timer'
UNIT = '''[Unit]
Description=Save an hourly garage training snapshot without pausing detection
After=garage-capture.service
Requires=garage-capture.service
StartLimitIntervalSec=10min
StartLimitBurst=3

[Service]
Type=oneshot
User=robot
Group=robot
ExecStart=/usr/bin/python3 /opt/garage-capture/automation/hourly_snapshot.py
TimeoutStartSec=45
Restart=on-failure
RestartSec=60s
UMask=0077
NoNewPrivileges=true
ProtectSystem=strict
ProtectHome=true
PrivateTmp=true
ReadWritePaths=/var/lib/garage-capture
'''
CLOCK = '''[Unit]
Description=Hourly garage snapshot and a catch-up after reboot

[Timer]
OnBootSec=2min
OnCalendar=hourly
Persistent=true
RandomizedDelaySec=30s
AccuracySec=10s
Unit=garage-hourly-snapshot.service

[Install]
WantedBy=timers.target
'''


def run(*args, timeout=60):
    return subprocess.check_output(args, text=True, stderr=subprocess.STDOUT, timeout=timeout).strip()


def main():
    if os.geteuid() != 0:
        raise RuntimeError('Use the existing Pi sudo permission.')
    source = Path(sys.argv[1]);raw = source.read_bytes()
    if hashlib.sha256(raw).hexdigest() != sys.argv[2]:
        raise ValueError('Hourly helper checksum mismatch.')
    compile(raw, str(source), 'exec')
    if run('systemctl','is-active','garage-capture.service') != 'active':
        raise RuntimeError('The existing capture service must already be active.')
    ROOT.mkdir(parents=True, exist_ok=True)
    files = {ROOT/'hourly_snapshot.py': raw,
             Path('/etc/systemd/system')/SERVICE: UNIT.encode(),
             Path('/etc/systemd/system')/TIMER: CLOCK.encode()}
    previous = {path: path.read_bytes() if path.exists() else None for path in files}
    backup = ROOT/'backups'/datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')
    backup.mkdir(parents=True)
    for path, old in previous.items():
        if old is not None:
            (backup/path.name).write_bytes(old)
    try:
        for path, data in files.items():
            temporary = path.with_name(path.name+'.next')
            temporary.write_bytes(data);os.chmod(temporary,0o644);os.replace(temporary,path)
        run('systemd-analyze','verify',str(Path('/etc/systemd/system')/SERVICE),str(Path('/etc/systemd/system')/TIMER))
        run('systemctl','daemon-reload')
        run('systemctl','enable','--now',TIMER)
        # Commission one real sample immediately; no mode switch or speaker call.
        run('systemctl','start',SERVICE,timeout=55)
        receipt = json.loads(Path('/var/lib/garage-capture/hourly-snapshot.json').read_text())
        print(json.dumps({'installed':True,'timer_active':run('systemctl','is-active',TIMER),
            'timer_enabled':run('systemctl','is-enabled',TIMER),
            'next_run':run('systemctl','show',TIMER,'--property=NextElapseUSecRealtime','--value'),
            'receipt':receipt,'backup':str(backup)}))
    except BaseException:
        subprocess.run(['systemctl','stop',TIMER],check=False)
        subprocess.run(['systemctl','stop',SERVICE],check=False)
        if previous[Path('/etc/systemd/system')/TIMER] is None:
            subprocess.run(['systemctl','disable',TIMER],check=False)
        for path, old in previous.items():
            if old is None:
                path.unlink(missing_ok=True)
            else:
                path.write_bytes(old)
        run('systemctl','daemon-reload')
        if previous[Path('/etc/systemd/system')/TIMER] is not None:
            run('systemctl','start',TIMER)
        raise


if __name__ == '__main__':
    main()
