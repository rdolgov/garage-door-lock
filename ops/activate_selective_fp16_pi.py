"""Activate a prepared Pi 5 source and model pair with a verified rollback."""

from datetime import datetime, timezone
from hashlib import sha256
import json
import os
from pathlib import Path
import shutil
import socket
import subprocess
import sys
import tempfile
import time
from urllib.request import ProxyHandler, Request, build_opener

ROOT = Path('/opt/garage-capture')
CURRENT = ROOT / 'current'
DATA = Path('/var/lib/garage-capture')
ACTIVE = DATA / 'models/active.json'
UNIT = 'garage-capture.service'
URL = 'http://127.0.0.1:8080'
SOURCE = ('joint_scene.py', 'split_litert_scene.py')
PREFERENCES = ('detection-settings.json', 'shutter-endpoints.json', 'audio-status.json')


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def api(path, body=None, token=None):
    headers = {} if body is None else {'Origin': URL, 'Content-Type': 'application/json', 'X-CSRF-Token': token}
    request = Request(URL + path, data=None if body is None else json.dumps(body).encode(), headers=headers)
    with build_opener(ProxyHandler({})).open(request, timeout=5) as response:
        return json.load(response)


def stationary_closed(status):
    state = status['detection']
    age = state['frame_age_seconds']
    return (status['camera']['connected'] and not status['capture']['running']
            and state['operation_mode'] == 'detect' and state['state'] == 'closed'
            and state['error'] is None and (state['door_motion'] or {}).get('active') is False
            and age is not None and 0 <= age <= 3)


def check_shutter(status, follow):
    if not stationary_closed(status) or not follow['available'] or follow['error']:
        raise RuntimeError('Wait for a healthy, stationary Closed door before changing releases.')
    servo = api('/api/shutter', {'action': 'read'}, status['csrf_token'])
    if (servo['fault'] or servo['moving'] or servo['multi_turn']
            or abs(servo['position'] - follow['positions']['block']) > 18):
        raise RuntimeError('The shutter is not stationary at its saved block position.')


def service(action):
    subprocess.run(['systemctl', action, UNIT], check=True, timeout=45)


def replace_model(data, info):
    fd, name = tempfile.mkstemp(prefix='active.fp16.', dir=ACTIVE.parent)
    path = Path(name)
    try:
        with os.fdopen(fd, 'wb') as stream:
            os.fchown(stream.fileno(), info.st_uid, info.st_gid)
            os.fchmod(stream.fileno(), 0o600)
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(path, ACTIVE)
    finally:
        path.unlink(missing_ok=True)


def use_release(release):
    tmp = CURRENT.with_name('current.selective-fp16-next')
    tmp.symlink_to(release, target_is_directory=True)
    os.replace(tmp, CURRENT)


def wait_closed(identity):
    deadline = time.monotonic() + 40
    while time.monotonic() < deadline:
        try:
            status = api('/api/status')
            model = status['detection']['model']
            if model.get('model_id') == identity and model.get('available') and stationary_closed(status):
                return status
        except (OSError, ValueError, KeyError):
            pass
        time.sleep(.5)
    raise RuntimeError('The restarted service did not report fresh, stationary detection.')


def restore_follow(status, should_arm, positions):
    follow = api('/api/shutter/follow')
    if follow['positions'] != positions or follow['error']:
        raise RuntimeError('The saved shutter endpoints failed verification.')
    if not should_arm:
        return follow
    check_shutter(status, follow)
    api('/api/shutter/follow', {'armed': True}, status['csrf_token'])
    for _ in range(14):
        follow = api('/api/shutter/follow')
        if follow['armed'] and follow['alignment'] == 'aligned' and follow['decision'] == 'block':
            return follow
        time.sleep(.35)
    raise RuntimeError('Follow did not return to its stationary block position.')


def prepare(stage, spec, previous, release):
    previous_source = (previous / 'joint_scene.py').read_bytes().replace(b'\r\n', b'\n')
    if sha256(previous_source).hexdigest() != spec['previous_source_sha256']:
        raise RuntimeError('The current Pi classifier source differs from the expected baseline.')
    for name in SOURCE:
        if digest(stage / name) != spec['sources'][name]:
            raise RuntimeError('Staged classifier source checksum mismatch.')
    shutil.copytree(previous, release, symlinks=True, ignore=shutil.ignore_patterns('__pycache__'))
    for name in SOURCE:
        target = release / name
        if target.is_symlink():
            raise RuntimeError('Refusing to replace a source symlink.')
        target.write_bytes((stage / name).read_bytes())
    print(json.dumps({'release': str(release), 'previous': str(previous)}))


def activate(stage, spec, previous, release):
    previous_data = ACTIVE.read_bytes()
    candidate = (stage / 'candidate.json').read_bytes()
    evidence = json.loads((stage / 'preflight.json').read_bytes())
    if (sha256(candidate).hexdigest() != spec['candidate_sha256']
            or evidence['candidate_sha256'] != spec['candidate_sha256']
            or evidence['release'] != str(release) or not evidence['all_checks_passed']
            or any(digest(release / name) != spec['sources'][name] for name in SOURCE)):
        raise RuntimeError('The prepared runtime and its replay evidence do not match.')
    info = ACTIVE.stat()
    before = api('/api/status')
    follow = api('/api/shutter/follow')
    check_shutter(before, follow)
    prefs = {name: digest(DATA / name) for name in PREFERENCES if (DATA / name).is_file()}
    stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')
    backup = ACTIVE.parent / f'previous-selective-fp16-{stamp}.json'
    with backup.open('xb') as file:
        os.fchown(file.fileno(), info.st_uid, info.st_gid)
        os.fchmod(file.fileno(), 0o600)
        file.write(previous_data)
    paused = switched = False
    try:
        if follow['armed']:
            paused = True
            if api('/api/shutter/follow', {'armed': False}, before['csrf_token'])['armed']:
                raise RuntimeError('Preview could not be confirmed.')
        if digest(ACTIVE) != spec['baseline_sha256'] or CURRENT.resolve() != previous:
            raise RuntimeError('The active release changed during preparation.')
        status = api('/api/status')
        check_shutter(status, api('/api/shutter/follow'))
        switched = True
        service('stop')
        replace_model(candidate, info)
        use_release(release)
        service('start')
        live = wait_closed(spec['model_id'])
        if (live['settings'] != before['settings'] or live['detection']['audio_enabled'] != before['detection']['audio_enabled']
                or any(digest(DATA / name) != checksum for name, checksum in prefs.items())
                or digest(ACTIVE) != spec['candidate_sha256']):
            raise RuntimeError('Model checksum or saved preferences failed verification.')
        aligned = restore_follow(live, follow['armed'], follow['positions'])
    except BaseException:
        if switched:
            service('stop')
            use_release(previous)
            replace_model(previous_data, info)
            service('start')
        if paused:
            restore_follow(wait_closed(json.loads(previous_data)['model_id']), True, follow['positions'])
        raise
    det = live['detection']
    print(json.dumps({'release': str(release), 'previous_release': str(previous), 'backup': str(backup),
                      'model_id': spec['model_id'], 'candidate_sha256': spec['candidate_sha256'],
                      'all_checks_passed': True, 'state': det['state'], 'stage': det['pipeline_stage'],
                      'frame_age_seconds': det['frame_age_seconds'], 'follow': aligned}))


def main():
    operation, location = sys.argv[1:]
    stage = Path(location).resolve(strict=True)
    spec = json.loads((stage / 'deployment-spec.json').read_bytes())
    if os.geteuid() != 0 or socket.gethostname() != 'pi5-4g-garage':
        raise RuntimeError('Run on the verified garage Pi 5 as root.')
    root = (ROOT / 'releases').resolve(strict=True)
    previous = CURRENT.resolve(strict=True)
    release = root / spec['release']
    if (not CURRENT.is_symlink() or previous.parent != root or release.resolve().parent != root
            or str(previous) != spec['previous_release'] or digest(ACTIVE) != spec['baseline_sha256']):
        raise RuntimeError('The managed release or baseline changed.')
    if operation == 'prepare':
        prepare(stage, spec, previous, release)
    elif operation == 'activate':
        activate(stage, spec, previous, release)
    else:
        raise ValueError(operation)


if __name__ == '__main__':
    main()
