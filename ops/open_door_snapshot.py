"""Collect sparse, unreviewed Open-door images through the existing local API.

The Pi timer invokes this serialized helper every 15 seconds. It saves at most
once a minute, never changes operating mode, and never treats a prediction as a
training label. Existing collector storage limits remain authoritative.
"""
import argparse
from datetime import datetime, timedelta, timezone
import hashlib
import json
import math
import os
from pathlib import Path
import secrets
from urllib.parse import urlsplit
from urllib.request import build_opener, ProxyHandler

try:  # Installed beside hourly_snapshot.py; also importable from project tests.
    from .hourly_snapshot import request_json, SAFE_NAME
except ImportError:
    from hourly_snapshot import request_json, SAFE_NAME

INTERVAL_SECONDS = 60
CLOSED_SECONDS = 30
MAX_FRAME_AGE = 3
LOG_BYTES = 1024 * 1024
STATE_NAME = 'open-door-snapshot.json'
LOG_NAME = 'open-door-snapshots.jsonl'


def timestamp(value):
    if not isinstance(value, str):
        raise ValueError('Expected a timestamp with a timezone.')
    result = datetime.fromisoformat(value.replace('Z', '+00:00'))
    if result.tzinfo is None:
        raise ValueError('Timestamp has no timezone.')
    return result.astimezone(timezone.utc)


def iso(stamp):
    return stamp.astimezone(timezone.utc).isoformat()


def durable_json(path, value, *, force=False):
    if not force and path.exists():
        try:
            previous = json.loads(path.read_text(encoding='utf-8'))
            # Timer execution is already recorded by systemd. Avoid an fsync
            # every 15 seconds just to update an otherwise unchanged poll time.
            if ({key: val for key, val in previous.items() if key != 'checked_at'}
                    == {key: val for key, val in value.items() if key != 'checked_at'}):
                return
        except (ValueError, AttributeError):
            pass
    temporary = path.with_name(path.name + '.next')
    with temporary.open('w', encoding='utf-8') as stream:
        json.dump(value, stream, indent=2, allow_nan=False)
        stream.write('\n')
        stream.flush()
        os.fsync(stream.fileno())
    os.replace(temporary, path)
    if hasattr(os, 'O_DIRECTORY'):
        descriptor = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY)
        try:
            os.fsync(descriptor)
        finally:
            os.close(descriptor)


def append_receipt(root, receipt):
    path = root / LOG_NAME
    raw = json.dumps(receipt, separators=(',', ':'), allow_nan=False) + '\n'
    if path.exists() and path.stat().st_size + len(raw.encode('utf-8')) > LOG_BYTES:
        os.replace(path, path.with_suffix('.jsonl.1'))
    with path.open('a', encoding='utf-8') as stream:
        stream.write(raw)
        stream.flush()
        os.fsync(stream.fileno())


def fresh_assessment(status, now):
    """Return an observed Open/Closed state only for a current healthy result."""
    camera, detection = status.get('camera', {}), status.get('detection', {})
    model = detection.get('model', {})
    expected = model.get('input', {})
    if (detection.get('operation_mode') != 'detect'
            or camera.get('connected') is not True or camera.get('error')
            or type(camera.get('rotation_degrees')) is not int or camera['rotation_degrees'] != 90
            or model.get('available') is not True or model.get('error')
            or not isinstance(model.get('model_id'), str) or not model['model_id']
            or expected.get('rotation_degrees') != 90
            or type(expected.get('width')) is not int or type(expected.get('height')) is not int
            or expected['width'] != camera.get('width') or expected['height'] != camera.get('height')
            or detection.get('error') or detection.get('door_view_match') is not True):
        return None
    age = detection.get('frame_age_seconds')
    if (isinstance(age, bool) or not isinstance(age, (int, float))
            or not math.isfinite(age) or not 0 <= age <= MAX_FRAME_AGE):
        return None
    try:
        ages = [(now - timestamp(detection.get('frame_timestamp'))).total_seconds(),
                (now - timestamp(camera.get('last_frame_at'))).total_seconds()]
    except (ValueError, TypeError, OverflowError):
        return None
    if not all(-.5 <= value <= MAX_FRAME_AGE for value in ages):
        return None
    state = detection.get('state')
    if detection.get('door_state') == 'open' and state in ('open_clear', 'open_blocked'):
        return state
    if detection.get('door_state') == 'closed' and state == 'closed':
        return state
    return None


def read_state(path):
    if not path.exists():
        return {'schema_version': 1}
    value = json.loads(path.read_text(encoding='utf-8'))
    if not isinstance(value, dict) or value.get('schema_version') != 1:
        raise ValueError('Invalid auto-collection state.')
    for name in ('last_attempt_at', 'next_capture_at', 'retry_after', 'closed_since',
                 'event_started_at', 'last_capture_at'):
        if value.get(name) is not None:
            timestamp(value[name])
    return value


def capture_open(data_dir, base_url='http://127.0.0.1:8080', *, now=None):
    parsed = urlsplit(base_url)
    if (parsed.scheme != 'http' or parsed.hostname not in ('127.0.0.1', 'localhost', '::1')
            or parsed.username or parsed.password or parsed.path or parsed.query or parsed.fragment):
        raise ValueError('Open-door capture requires the existing loopback HTTP service.')
    root = Path(data_dir).resolve()
    root.mkdir(parents=True, exist_ok=True)
    path = root / STATE_NAME
    stamp = now.astimezone(timezone.utc) if now is not None else datetime.now(timezone.utc)
    if now is not None and now.tzinfo is None:
        raise ValueError('Test clock must have a timezone.')
    try:
        state = read_state(path)
    except (ValueError, TypeError, OverflowError):
        # Preserve corrupt evidence and cool down rather than capturing on every
        # timer tick after a damaged/partially restored receipt.
        backup = path.with_name(path.name + '.corrupt-' + stamp.strftime('%Y%m%dT%H%M%S%fZ'))
        os.replace(path, backup)
        state = {'schema_version': 1, 'error': 'Auto-collection state was corrupt; preserved for inspection.',
                 'retry_after': iso(stamp + timedelta(seconds=INTERVAL_SECONDS))}
        state.update(checked_at=iso(stamp), saved=False, skipped='State recovery cooldown.')
        durable_json(path, state)
        return state

    state.update(checked_at=iso(stamp), saved=False)
    if state.get('retry_after') and stamp < timestamp(state['retry_after']):
        state['skipped'] = 'Retry cooldown.'
        durable_json(path, state)
        return state
    opener = build_opener(ProxyHandler({}))
    try:
        status = request_json(opener, base_url + '/api/status')
        # A status request may take several seconds. Judge freshness against
        # receipt time, rather than the time before the HTTP request started.
        stamp = now.astimezone(timezone.utc) if now is not None else datetime.now(timezone.utc)
        state['checked_at'] = iso(stamp)
        observed = fresh_assessment(status, stamp)
        state.update(error=None, retry_after=None, observed_state=observed)
        if observed == 'closed':
            state['closed_since'] = state.get('closed_since') or iso(stamp)
            if (stamp - timestamp(state['closed_since'])).total_seconds() >= CLOSED_SECONDS:
                state.update(event_id=None, event_started_at=None)
        else:
            # Unknown cannot certify the end of an event or count toward a
            # continuous confirmed-Closed interval.
            state['closed_since'] = None
        if observed not in ('open_clear', 'open_blocked'):
            state['skipped'] = 'No fresh confirmed Open door.'
            durable_json(path, state)
            return state
        if not state.get('event_id'):
            state['event_id'] = 'auto-open-' + stamp.strftime('%Y%m%dT%H%M%SZ') + '-' + secrets.token_hex(4)
            state['event_started_at'] = iso(stamp)
        if state.get('next_capture_at') and stamp < timestamp(state['next_capture_at']):
            state['skipped'] = 'Capture interval.'
            durable_json(path, state)
            return state
        detection = status['detection']
        if (state.get('last_capture_at')
                and timestamp(detection['frame_timestamp']) <= timestamp(state['last_capture_at'])):
            state['skipped'] = 'This camera frame has already been captured.'
            durable_json(path, state)
            return state
        token = status.get('csrf_token')
        if not isinstance(token, str) or not token:
            raise ValueError('Capture status did not provide a control token.')
        # Durable before POST: an interrupted/lost response may have saved an
        # image. Do not retry that side effect immediately after process restart.
        state.update(last_attempt_at=iso(stamp), next_capture_at=iso(stamp + timedelta(seconds=INTERVAL_SECONDS)),
                     skipped='Capture attempt in progress.')
        durable_json(path, state, force=True)
        response = request_json(opener, base_url + '/api/snapshot', payload={}, token=token, origin=base_url)
        item = response['item']
        name, identifier = item.get('filename'), item.get('id')
        if not isinstance(name, str) or not SAFE_NAME.fullmatch(name) or type(identifier) is not int or identifier < 1:
            raise ValueError('Capture service returned invalid snapshot metadata.')
        if identifier == state.get('last_capture_frame_id'):
            raise ValueError('Capture service returned an already recorded frame ID.')
        captured = timestamp(item.get('captured_at'))
        finished = stamp if now is not None else datetime.now(timezone.utc)
        if not -.5 <= (finished - captured).total_seconds() <= 5:
            raise ValueError('Captured snapshot timestamp is not fresh.')
        if (captured - stamp).total_seconds() < -MAX_FRAME_AGE:
            raise ValueError('Captured snapshot predates the observed Open doorway.')
        if state.get('last_capture_at') and captured <= timestamp(state['last_capture_at']):
            raise ValueError('Capture service returned an already recorded camera frame.')
        image = root / 'images' / name
        if not image.is_file() or image.is_symlink() or image.resolve().parent != (root / 'images').resolve():
            raise ValueError('Snapshot was not persisted in the existing image archive.')
        receipt = {'source': 'auto_open', 'reason': 'auto-open', 'event_id': state['event_id'],
                   'event_started_at': state['event_started_at'], 'frame_id': identifier,
                   'filename': name, 'captured_at': item['captured_at'],
                   'image_sha256': hashlib.sha256(image.read_bytes()).hexdigest(),
                   'observed_at': iso(stamp), 'observed_state': observed,
                   'observed_door_state': detection['door_state'],
                   'detection_frame_at': detection['frame_timestamp'],
                   'observed_model_id': detection['model']['model_id'],
                   'door_state': 'unreviewed', 'clearance': 'unreviewed', 'review_status': 'unreviewed'}
        # The original JPEG/SQLite entry remains authoritative. Fsync provenance
        # before publishing it as the latest completed receipt.
        append_receipt(root, receipt)
        state.update(saved=True, skipped=None, last_capture_at=item['captured_at'],
                     last_capture_frame_id=identifier, last_receipt=receipt,
                     next_capture_at=iso(finished + timedelta(seconds=INTERVAL_SECONDS)))
        durable_json(path, state)
        return state
    except Exception as exc:
        failed_at = stamp if now is not None else datetime.now(timezone.utc)
        state.update(saved=False, error=(str(exc) or type(exc).__name__)[:500],
                     skipped='Capture/API error; retry delayed.', closed_since=None,
                     retry_after=iso(failed_at + timedelta(seconds=INTERVAL_SECONDS)))
        durable_json(path, state)
        return state


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--data-dir', type=Path, default=Path('/var/lib/garage-capture'))
    parser.add_argument('--base-url', default='http://127.0.0.1:8080')
    args = parser.parse_args()
    args.data_dir.mkdir(parents=True, exist_ok=True)
    with (args.data_dir / 'open-door-snapshot.lock').open('a') as lock:
        if os.name == 'posix':
            import fcntl
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                print(json.dumps({'saved': False, 'skipped': 'Another capture helper is running.'}))
                return
        print(json.dumps(capture_open(args.data_dir, args.base_url), allow_nan=False))


if __name__ == '__main__':
    main()
