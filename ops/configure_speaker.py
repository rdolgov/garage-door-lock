"""Configure the already-paired garage Bluetooth speaker; does not play sound.

Run with existing sudo permission after installing BlueZ, BlueALSA and alsa-utils.
Pairing belongs to an attended setup session, not this installer.
"""
import argparse
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import time


def run(args):
    return subprocess.run(args, capture_output=True, text=True, check=True,
                          timeout=30).stdout.strip()


def write_config(path, text):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists() and path.read_text() != text:
        shutil.copy2(path, path.with_name(path.name+'.before-'+time.strftime('%Y%m%dT%H%M%SZ', time.gmtime())))
    path.write_text(text)
    path.chmod(0o644)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('mac')
    args = parser.parse_args()
    mac = args.mac.upper()
    if os.geteuid() != 0:
        raise RuntimeError('Use the existing sudo permission for installation')
    if not re.fullmatch(r'(?:[0-9A-F]{2}:){5}[0-9A-F]{2}', mac):
        raise ValueError('Invalid Bluetooth address')
    for tool in ('bluetoothctl', 'bluealsa', 'aplay', 'busctl'):
        if not shutil.which(tool):
            raise RuntimeError('Install the audio packages first: missing '+tool)
    info = run(['bluetoothctl', 'info', mac])
    if 'Paired: yes' not in info or 'Trusted: yes' not in info:
        raise RuntimeError('Pair and trust this speaker before configuring it')
    write_config('/etc/alsa/conf.d/99-garage-speaker.conf', f'''# Garage camera speaker; other audio defaults are preserved.
pcm.garage_speaker {{
    type plug
    slave.pcm {{
        type bluealsa
        device "{mac}"
        profile "a2dp"
    }}
    hint {{ show on description "Garage Bluetooth speaker" }}
}}
''')
    write_config('/etc/garage-capture/audio.env', 'GARAGE_AUDIO_DEVICE=garage_speaker\n')
    write_config('/etc/systemd/system/bluealsa.service.d/garage-source.conf', '''[Service]
ExecStart=
ExecStart=/usr/bin/bluealsa -S -p a2dp-source --initial-volume=60 --keep-alive=5
''')
    # Only this paired speaker is reconnected. There is no scanning, pairing,
    # playback, or GPIO operation in the unattended reconnect job.
    helper = f'''import subprocess
import sys
import time
mac = {mac!r}
def call(args):
    return subprocess.run(args, capture_output=True, text=True, timeout=12)
def audio_ready():
    objects = call(['/usr/bin/busctl', '--system', '--list', 'tree', 'org.bluealsa'])
    suffix = '/dev_'+mac.replace(':', '_')+'/a2dpsrc/sink'
    return objects.returncode == 0 and any(line.strip().endswith(suffix) for line in objects.stdout.splitlines())
try:
    if audio_ready():
        sys.exit(0)
    device_path = '/org/bluez/hci0/dev_'+mac.replace(':', '_')
    call(['/usr/bin/busctl', '--system', '--timeout=10', 'call',
          'org.bluez', device_path, 'org.bluez.Device1', 'Connect'])
    for attempt in range(5):
        if audio_ready():
            print('Garage speaker audio reconnected')
            sys.exit(0)
        time.sleep(.2)
    print('Garage speaker audio unavailable; will retry')
    sys.exit(1)
except subprocess.TimeoutExpired:
    print('Garage speaker connection timed out; will retry')
    sys.exit(1)
'''
    write_config('/opt/garage-capture/audio-support/reconnect.py', helper)
    write_config('/etc/systemd/system/garage-speaker-reconnect.service', '''[Unit]
Description=Reconnect the paired garage Bluetooth speaker
After=bluetooth.service bluealsa.service
Wants=bluetooth.service bluealsa.service

[Service]
Type=oneshot
ExecStart=/usr/bin/python3 /opt/garage-capture/audio-support/reconnect.py
TimeoutStartSec=35
NoNewPrivileges=true
ProtectSystem=strict
ProtectHome=true
PrivateTmp=true
RestrictAddressFamilies=AF_UNIX
''')
    write_config('/etc/systemd/system/garage-speaker-reconnect.timer', '''[Unit]
Description=Retry the paired garage speaker connection

[Timer]
OnBootSec=20
OnUnitInactiveSec=30
AccuracySec=5
Unit=garage-speaker-reconnect.service

[Install]
WantedBy=timers.target
''')
    run(['systemctl', 'disable', '--now', 'bluealsa-aplay.service'])
    run(['systemctl', 'daemon-reload'])
    run(['systemctl', 'enable', '--now', 'bluetooth.service', 'bluealsa.service'])
    run(['systemctl', 'restart', 'bluealsa.service'])
    run(['systemctl', 'enable', '--now', 'garage-speaker-reconnect.timer'])
    run(['systemctl', 'start', 'garage-speaker-reconnect.service'])
    print(json.dumps({'configured': True, 'device': 'garage_speaker',
                      'speaker_address': mac, 'reconnect_interval_seconds': 30,
                      'playback_performed': False}))


if __name__ == '__main__':
    main()
