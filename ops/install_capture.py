"""Install only this project's capture service on the already-authorized Pi.

Run remotely as root: python3 install_capture.py ARCHIVE EXPECTED_SHA256.
No password, GPIO action, camera wiring or opener integration belongs here.
"""
import grp
import hashlib
import json
import os
from pathlib import Path
import pwd
import shutil
import subprocess
import sys
import tarfile
import time


def run(args, timeout=30):
    return subprocess.run(args, text=True, capture_output=True, timeout=timeout, check=True).stdout.strip()


def main():
    if os.geteuid() != 0:
        raise RuntimeError('Installer needs the existing sudo permission')
    archive = Path(sys.argv[1]).resolve()
    expected = sys.argv[2]
    actual = hashlib.sha256(archive.read_bytes()).hexdigest()
    if actual != expected:
        raise RuntimeError('Transfer checksum mismatch')
    account = pwd.getpwnam('robot')
    grp.getgrnam('video')
    grp.getgrnam('audio')
    import PIL, numpy  # Reuse installed OS packages; no system upgrade.
    root = Path('/opt/garage-capture')
    release = root/'releases'/actual[:16]
    current = root/'current'
    if current.exists() and not current.is_symlink():
        raise RuntimeError('Expected current to be a managed symlink; existing directory preserved')
    release.mkdir(parents=True, exist_ok=True)
    with tarfile.open(archive) as bundle:
        for member in bundle.getmembers():
            path = Path(member.name)
            if path.is_absolute() or '..' in path.parts or member.issym() or member.islnk():
                raise RuntimeError('Unsafe archive member')
            if not (member.isfile() or member.isdir()):
                raise RuntimeError('Unexpected archive type')
        bundle.extractall(release, filter='data')
    for path in release.rglob('*'):
        os.chmod(path, 0o755 if path.is_dir() else 0o644)
    run(['/usr/bin/python3', '-m', 'py_compile', str(release/'server.py'),
         str(release/'camera.py'), str(release/'collector.py'), str(release/'audio.py'),
         str(release/'announcements.py'), str(release/'orientation.py'),
         str(release/'classifier.py'), str(release/'detection.py'),
         str(release/'detection_audio.py'), str(release/'door_state.py'),
         str(release/'web_diagnostics.py'), str(release/'preview.py'),
         str(release/'status_probe.py'), str(release/'door_state_v2.py'),
         str(release/'spatial_clearance.py'), str(release/'door_first.py'),
         str(release/'clear_scene.py')])
    devices = sorted(Path('/dev/v4l/by-id').glob('*NexiGo*video-index0'))
    if not devices:
        devices = sorted(Path('/dev/v4l/by-id').glob('*N60*video-index0'))
    device = str(devices[0]) if devices else '/dev/video0'
    if not Path(device).exists():
        raise RuntimeError('The existing webcam is not connected')
    data = Path('/var/lib/garage-capture')
    data.mkdir(mode=0o750, parents=True, exist_ok=True)
    os.chown(data, account.pw_uid, account.pw_gid)
    unit_path = Path('/etc/systemd/system/garage-capture.service')
    if unit_path.exists():
        backup = root/('service-before-'+time.strftime('%Y%m%dT%H%M%SZ',time.gmtime())+'.service')
        shutil.copy2(unit_path, backup)
    unit = f'''[Unit]
Description=Garage webcam data collection and LAN dashboard
After=network.target

[Service]
Type=simple
User=robot
Group=robot
SupplementaryGroups=video audio
Environment=GARAGE_AUDIO_DEVICE=
EnvironmentFile=-/etc/garage-capture/audio.env
WorkingDirectory=/opt/garage-capture/current
ExecStart=/usr/bin/python3 /opt/garage-capture/current/server.py --host auto --port 8080 --data-dir /var/lib/garage-capture --device {device} --width 1280 --height 720 --fps 3 --audio-device=${{GARAGE_AUDIO_DEVICE}}
Restart=on-failure
RestartSec=3
TimeoutStopSec=35
StateDirectory=garage-capture
StateDirectoryMode=0750
UMask=0077
NoNewPrivileges=true
ProtectSystem=strict
ProtectHome=true
PrivateTmp=true
ProtectKernelTunables=true
ProtectControlGroups=true
RestrictSUIDSGID=true
LockPersonality=true
ReadWritePaths=/var/lib/garage-capture
DevicePolicy=closed
DeviceAllow=char-video4linux rw
DeviceAllow=char-alsa rw
MemoryMax=384M

[Install]
WantedBy=multi-user.target
'''
    # Stop normally before switching code. The data directory is never replaced.
    run(['systemctl', 'stop', 'garage-capture.service'], timeout=45) if unit_path.exists() else None
    next_link = root/'current.next'
    next_link.unlink(missing_ok=True)
    next_link.symlink_to(release, target_is_directory=True)
    os.replace(next_link, current)
    unit_path.write_text(unit)
    run(['systemctl', 'daemon-reload'])
    run(['systemctl', 'enable', '--now', 'garage-capture.service'])
    state = run(['systemctl', 'is-active', 'garage-capture.service'])
    print(json.dumps({'installed': True, 'service': state, 'release': str(release),
                      'data': str(data), 'camera_device': device, 'port': 8080,
                      'packages': {'Pillow': PIL.__version__, 'numpy': numpy.__version__}}))


if __name__ == '__main__':
    main()
