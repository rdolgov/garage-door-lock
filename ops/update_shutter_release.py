"""Install a versioned capture-service source update on a managed Pi."""

import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
import py_compile
import re
import shutil
import socket
import subprocess
import sys
import time
from urllib.request import Request, build_opener, ProxyHandler


SOURCE = Path(__file__).resolve().parents[1]/'capture_service'
sys.path.insert(0, str(SOURCE))
from shutter_test import POSITION_TOLERANCE

BOOT_FOLLOW_FILES = (
    'server.py', 'shutter_follow.py', 'shutter_test.py', 'static/shutter.html', 'static/shutter.js',
)
DETECTION_HISTORY_FILES = ('detection.py', 'detection_history.py', 'read_detection_history.py')
SHARED_DECODE_FILES = ('decoded_frame.py', *DETECTION_HISTORY_FILES, 'door_motion.py', 'door_state_v2.py', 'joint_scene.py')
DETECTION_STABILITY_FILES = (*DETECTION_HISTORY_FILES, 'detection_audio.py')
SOURCE_FILES = (*BOOT_FOLLOW_FILES, *SHARED_DECODE_FILES, 'static/index.html', 'static/style.css')
DATA_FILES = ('models/active.json', 'detection-settings.json', 'shutter-endpoints.json', 'audio-status.json')
ROOT = Path('/opt/garage-capture')
DATA = Path('/var/lib/garage-capture')
UNIT = 'garage-capture.service'


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def data_hashes():
    return {name: digest(DATA/name) for name in DATA_FILES if (DATA/name).is_file()}


def read_status(path):
    opener = build_opener(ProxyHandler({}))
    with opener.open('http://127.0.0.1:8080'+path, timeout=4) as response:
        return json.load(response)


def verify_parked_shutter(status, follow):
    detection = status['detection']
    age = detection['frame_age_seconds']
    if (not status['camera']['connected'] or detection['operation_mode'] != 'detect'
            or detection['state'] != 'closed' or detection['error'] or age is None or not 0 <= age <= 3
            or (detection['door_motion'] or {}).get('active') is not False):
        raise RuntimeError('Update the capture service with the door stationary Closed and a current camera assessment.')
    origin = 'http://127.0.0.1:8080'
    request = Request(origin+'/api/shutter', data=b'{"action":"read"}', headers={
        'Origin': origin, 'Content-Type': 'application/json', 'X-CSRF-Token': status['csrf_token'],
    })
    with build_opener(ProxyHandler({})).open(request, timeout=4) as response:
        encoder = json.load(response)
    if (encoder['moving'] or encoder['fault'] or encoder['multi_turn'] or encoder['release_error']
            or abs(encoder['position'] - follow['positions']['block']) > POSITION_TOLERANCE):
        raise RuntimeError('Confirm that the stationary shutter is at its saved Block position before the update.')


def service(action):
    subprocess.run(['systemctl', action, UNIT], check=True, timeout=55)


def activate(current, release):
    temporary = current.with_name('current.shutter-next')
    temporary.symlink_to(release, target_is_directory=True)
    os.replace(temporary, current)


def wait_for_dashboard(camera_required, expected_mode, expected_positions, *, expect_follow=True):
    deadline = time.monotonic()+35
    while time.monotonic() < deadline:
        try:
            status = read_status('/api/status')
            follow = read_status('/api/shutter/follow')
            detection = status['detection']
            age = detection['frame_age_seconds']
            fresh = age is not None and 0 <= age <= 3 and detection['error'] is None
            connected = status['camera']['connected']
            follow_ready = (follow['armed'] is expect_follow and
                            (not expect_follow or not camera_required or expected_mode != 'detect'
                             or follow['alignment'] == 'aligned'))
            if (detection['model']['available'] and detection['operation_mode'] == expected_mode
                    and (not camera_required or (connected and (expected_mode != 'detect' or fresh)))
                    and follow['available'] and follow_ready and not follow['error']
                    and follow['positions'] == expected_positions):
                return {'model_id': detection['model']['model_id'], 'mode': expected_mode,
                        'camera_connected': connected, 'state': detection['state'], 'follow': follow}
        except (OSError, ValueError, KeyError):
            pass
        time.sleep(.6)
    raise RuntimeError('The updated dashboard or configured detector did not become healthy.')


def verify_detection_history(started_at, model_id):
    from detection_history import DetectionHistoryReader
    import sqlite3

    history = DetectionHistoryReader(DATA/'detection-history.sqlite3')
    deadline = time.monotonic()+10
    while time.monotonic() < deadline:
        try:
            for entry in history.entries(limit=20):
                status = entry['status']
                if (entry['observed_at'] >= started_at and entry['has_image']
                        and status['frame_role'] == 'classifier' and status['state'] == 'closed'
                        and status['classification_frame_at'] == entry['captured_at']
                        and status['model']['model_id'] == model_id):
                    record = history.record(entry['id'])
                    if record is not None and record[1] is not None:
                        details, jpeg = record
                        if jpeg.startswith(b'\xff\xd8') and sha256(jpeg).hexdigest() == details['image_sha256']:
                            return {'id': details['id'], 'captured_at': details['captured_at'],
                                    'state': status['state'], 'image_sha256': details['image_sha256'],
                                    'image_bytes': len(jpeg)}
        except (OSError, sqlite3.OperationalError):
            pass
        time.sleep(.25)
    raise RuntimeError('The updated service did not save a fresh Closed decision with its exact JPEG.')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--host', required=True, help='Expected local hostname of the target Pi')
    parser.add_argument('--model-sha256', required=True, help='Expected SHA-256 of the installed model JSON')
    parser.add_argument('--staged', action='store_true', help='Allow an unplugged camera during a migration rehearsal')
    update = parser.add_mutually_exclusive_group()
    update.add_argument('--boot-follow-only', action='store_true',
                        help='Apply the startup behavior with the reviewed model already installed')
    update.add_argument('--shared-decode-only', action='store_true',
                        help='Install the shared JPEG decoder and its detection callers')
    update.add_argument('--detection-stability-only', action='store_true',
                        help='Update clear recovery and its audio behavior while parked Closed')
    update.add_argument('--detection-history-only', action='store_true',
                        help='Add the read-only incident history while parked Closed')
    args = parser.parse_args()
    hostname = socket.gethostname()
    if os.geteuid() != 0 or hostname != args.host:
        raise SystemExit('Run as root on the explicitly named target Pi.')
    if not re.fullmatch('[a-f0-9]{64}', args.model_sha256):
        raise SystemExit('Specify the reviewed model JSON SHA-256 in lowercase.')
    parked_detection_update = args.detection_stability_only or args.detection_history_only
    if parked_detection_update and args.staged:
        raise SystemExit('Verify the connected camera and parked shutter for a detection update.')

    current = ROOT/'current'
    releases = (ROOT/'releases').resolve(strict=True)
    previous = current.resolve(strict=True)
    if not current.is_symlink() or previous.parent != releases:
        raise RuntimeError('Expected an existing managed release under /opt/garage-capture/releases.')
    preserved = data_hashes()
    if preserved.get('models/active.json') != args.model_sha256:
        raise RuntimeError('The active model differs from the requested model checksum.')
    status = read_status('/api/status')
    follow = read_status('/api/shutter/follow')
    if not args.staged and not status['camera']['connected']:
        raise RuntimeError('Connect the camera first, or specify --staged for a hardware migration.')
    if set(follow['positions']) != {'block', 'clear'} or not follow['available'] or follow['error']:
        raise RuntimeError('Check the staged servo configuration and both saved shutter endpoints first.')

    if args.shared_decode_only:
        files, prefix, receipt_name = SHARED_DECODE_FILES, 'shared-decode', 'shared-decode-update.json'
    elif args.detection_stability_only:
        files, prefix = DETECTION_STABILITY_FILES, 'detection-stability'
        receipt_name = 'detection-stability-update.json'
    elif args.detection_history_only:
        files, prefix = DETECTION_HISTORY_FILES, 'detection-history'
        receipt_name = 'detection-history-update.json'
    else:
        files = BOOT_FOLLOW_FILES if args.boot_follow_only else SOURCE_FILES
        prefix, receipt_name = 'shutter', 'shutter-update.json'
    hashes = {name: digest(SOURCE/name) for name in files}
    bundle_hash = sha256(json.dumps(hashes, sort_keys=True).encode()).hexdigest()
    if all((previous/name).is_file() and digest(previous/name) == checksum for name, checksum in hashes.items()):
        print(json.dumps({'release': str(previous), 'sources': hashes, 'already_current': True,
                          'model_sha256': preserved['models/active.json'],
                          'live': wait_for_dashboard(not args.staged, status['detection']['operation_mode'],
                                                     follow['positions'], expect_follow=follow['armed'])}))
        return

    armed_update = (parked_detection_update and follow['armed']
                    and follow['alignment'] == 'aligned' and follow['decision'] == 'block')
    if parked_detection_update and not armed_update:
        raise RuntimeError('Detection updates require the current Follow state to be armed and aligned.')
    if (follow['armed'] and not armed_update) or status['capture']['running']:
        raise RuntimeError('Put shutter following in Preview and stop recording before restarting the service.')
    parked_required = (args.boot_follow_only or args.shared_decode_only or parked_detection_update) and not args.staged
    if parked_required:
        verify_parked_shutter(status, follow)

    stamp = time.strftime('%Y%m%dT%H%M%SZ', time.gmtime())
    new = releases/(prefix+'-'+bundle_hash[:12]+'-'+stamp.lower())
    shutil.copytree(previous, new, symlinks=True, ignore=shutil.ignore_patterns('__pycache__'))
    for name, checksum in hashes.items():
        target = new/name
        if target.is_symlink() or not target.parent.resolve().is_relative_to(new):
            raise RuntimeError(f'Unexpected symlink at {name}.')
        shutil.copyfile(SOURCE/name, target)
        if digest(target) != checksum:
            raise RuntimeError(f'Copy checksum failed for {name}.')
        if target.suffix == '.py':
            py_compile.compile(str(target), doraise=True)

    latest_follow = read_status('/api/shutter/follow')
    latest_status = read_status('/api/status')
    follow_ready = (latest_follow['armed'] is True and latest_follow['alignment'] == 'aligned'
                    and latest_follow['decision'] == 'block' and latest_follow['positions'] == follow['positions']
                    and not latest_follow['error']
                    if armed_update else latest_follow['armed'] is False)
    if (current.resolve() != previous or data_hashes() != preserved
            or not follow_ready or latest_status['capture']['running']):
        raise RuntimeError('The live release, settings or controls changed during preparation. Rerun after checking the dashboard.')
    if parked_required:
        verify_parked_shutter(latest_status, latest_follow)
    service('stop')
    try:
        activate(current, new)
        started_at = time.time()
        service('start')
        live = wait_for_dashboard(not args.staged, status['detection']['operation_mode'], follow['positions'])
        history = verify_detection_history(started_at, live['model_id']) if args.detection_history_only else None
        if data_hashes() != preserved:
            raise RuntimeError('The model or saved preferences changed during the update.')
    except BaseException:
        if current.resolve() == new:
            service('stop')
            activate(current, previous)
        service('start')
        raise

    receipt = {'host': hostname, 'previous_release': str(previous), 'release': str(new),
               'sources': hashes, 'model_sha256': preserved['models/active.json'], 'live': live}
    if history is not None:
        receipt['history'] = history
    (new/receipt_name).write_text(json.dumps(receipt, indent=2)+'\n', encoding='utf-8')
    print(json.dumps(receipt, indent=2))


if __name__ == '__main__':
    main()
