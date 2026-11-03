"""Persist low-latency WLAN operation on the existing mains-powered Pi.

Run with existing sudo access. Does not restart the radio or network services.
"""
import json
import os
from pathlib import Path
import shutil
import subprocess


def run(*args):
    return subprocess.check_output(args, text=True, timeout=20).strip()


def main():
    if os.geteuid() != 0:
        raise RuntimeError('Use the existing sudo permission.')
    binary = shutil.which('iw')
    if binary is None:
        raise RuntimeError('Install the official Ubuntu iw package first.')
    if not Path('/sys/class/net/wlan0').is_dir():
        raise RuntimeError('Expected the existing wlan0 interface.')
    unit = Path('/etc/systemd/system/garage-wifi-latency.service')
    content = f'''[Unit]
Description=Keep garage Pi WLAN power saving disabled
BindsTo=sys-subsystem-net-devices-wlan0.device
After=sys-subsystem-net-devices-wlan0.device

[Service]
Type=oneshot
ExecStart={binary} dev wlan0 set power_save off
RemainAfterExit=yes
NoNewPrivileges=yes
ProtectSystem=strict
ProtectHome=yes
PrivateTmp=yes
CapabilityBoundingSet=CAP_NET_ADMIN
RestrictAddressFamilies=AF_NETLINK AF_UNIX

[Install]
WantedBy=multi-user.target sys-subsystem-net-devices-wlan0.device
'''
    if unit.exists() and unit.read_text() != content:
        raise RuntimeError('An unrelated unit already exists at this path; preserve it.')
    before = run(binary, 'dev', 'wlan0', 'get', 'power_save')
    unit.write_text(content); unit.chmod(0o644)
    run('systemctl', 'daemon-reload')
    run('systemctl', 'enable', unit.name)
    run('systemctl', 'restart', unit.name)
    after = run(binary, 'dev', 'wlan0', 'get', 'power_save')
    if after != 'Power save: off' or run('systemctl', 'is-active', unit.name) != 'active':
        raise RuntimeError('The Wi-Fi latency setting was not applied.')
    print(json.dumps({'before': before, 'after': after,
                      'boot_enabled': run('systemctl', 'is-enabled', unit.name) == 'enabled',
                      'radio_restart_requested': False, 'unit': str(unit)}))


if __name__ == '__main__':
    main()
