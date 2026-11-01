"""Retain this Pi's IP configuration during short mesh Wi-Fi handoffs.

Uses a networkd drop-in; does not read/change Wi-Fi credentials, pin an access
point, disable IPv6, or restart the radio. Run with the existing sudo access.
Source: https://www.freedesktop.org/software/systemd/man/255/systemd.network.html#IgnoreCarrierLoss=
"""
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import shutil
import subprocess

NETWORK_FILE = Path('/run/systemd/network/10-netplan-wlan0.network')
DROP_IN = Path('/etc/systemd/network/10-netplan-wlan0.network.d/80-garage-roaming.conf')
CONTENTS = '''# Keep DHCP/SLAAC addresses during brief handoffs on the same Wi-Fi.
[Network]
IgnoreCarrierLoss=5s
'''


def run(args):
    return subprocess.run(args, capture_output=True, text=True, timeout=30, check=True).stdout


def main():
    if os.geteuid() != 0:
        raise RuntimeError('Use the existing sudo permission for installation')
    status = run(['networkctl', 'status', 'wlan0', '--no-pager'])
    if str(NETWORK_FILE) not in status or not NETWORK_FILE.is_file():
        raise RuntimeError('Expected the existing netplan/networkd wlan0 profile; no changes made')
    DROP_IN.parent.mkdir(parents=True, exist_ok=True)
    if DROP_IN.exists() and DROP_IN.read_text() != CONTENTS:
        stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')
        shutil.copy2(DROP_IN, DROP_IN.with_name(DROP_IN.name+'.before-'+stamp))
    changed = not DROP_IN.exists() or DROP_IN.read_text() != CONTENTS
    if changed:
        DROP_IN.write_text(CONTENTS)
        DROP_IN.chmod(0o644)
        # Reload reconfigures the matching link. No down/up, DHCP release or
        # Wi-Fi reassociation is requested; the existing profile is preserved.
        run(['networkctl', 'reload'])
    effective = run(['networkctl', 'cat', '@wlan0'])
    if 'IgnoreCarrierLoss=5s' not in effective:
        raise RuntimeError('The new roaming setting is not in the effective profile')
    print(json.dumps({'configured': True, 'changed': changed, 'drop_in': str(DROP_IN),
                      'ignore_carrier_loss_seconds': 5, 'radio_restart_requested': False}))


if __name__ == '__main__':
    main()
