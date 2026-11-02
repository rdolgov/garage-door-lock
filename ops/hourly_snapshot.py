"""Save one fresh hourly snapshot through the existing loopback capture service.

Does not change detection/collection settings, play sound, or infer ground truth.
Installed as a Pi systemd oneshot; originals retain the collector's storage caps.
"""
import argparse
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
from urllib.parse import urlsplit
from urllib.request import Request, build_opener, ProxyHandler

SAFE_NAME = re.compile(r'^\d{8}T\d{6}_\d{6}Z_[a-f0-9]{8}\.jpg$')


def request_json(opener, url, *, payload=None, token=None, origin=None):
    headers = {'Accept': 'application/json'}
    if payload is not None:
        headers.update({'Content-Type': 'application/json', 'X-CSRF-Token': token, 'Origin': origin})
    request = Request(url, data=None if payload is None else json.dumps(payload).encode(), headers=headers)
    with opener.open(request, timeout=12) as response:
        data = response.read(1024*1024+1)
    if len(data) > 1024*1024:
        raise ValueError('Capture response exceeds the expected limit.')
    return json.loads(data)


def capture_hour(data_dir, base_url='http://127.0.0.1:8080', *, now=None, force=False):
    parsed = urlsplit(base_url)
    if (parsed.scheme != 'http' or parsed.hostname not in ('127.0.0.1', 'localhost', '::1')
            or parsed.username or parsed.password or parsed.path or parsed.query or parsed.fragment):
        raise ValueError('Hourly capture requires the existing loopback HTTP service.')
    root = Path(data_dir).resolve()
    stamp = now or datetime.now(timezone.utc)
    slot = stamp.astimezone(timezone.utc).strftime('%Y-%m-%dT%H')
    state_path = root/'hourly-snapshot.json'
    if state_path.exists():
        previous = json.loads(state_path.read_text(encoding='utf-8'))
        if previous.get('utc_hour') == slot and not force:
            return {'saved': False, 'skipped': 'This UTC hour was already captured.', 'last': previous}
    opener = build_opener(ProxyHandler({}))
    status = request_json(opener, base_url+'/api/status')
    camera = status.get('camera', {})
    if camera.get('connected') is not True or camera.get('error'):
        raise RuntimeError('Camera is not ready for an hourly snapshot.')
    item = request_json(opener, base_url+'/api/snapshot', payload={}, token=status['csrf_token'], origin=base_url)['item']
    name = item['filename']
    if not isinstance(name, str) or not SAFE_NAME.fullmatch(name):
        raise ValueError('Capture service returned an invalid snapshot filename.')
    image = root/'images'/name
    if not image.is_file():
        raise RuntimeError('The snapshot was not persisted in the existing archive.')
    captured_at = datetime.fromisoformat(item['captured_at'].replace('Z', '+00:00'))
    # The API also checks freshness; this receipt must not certify a stale frame.
    if not -5 <= (datetime.now(timezone.utc)-captured_at).total_seconds() <= 45:
        raise RuntimeError('Hourly snapshot timestamp is stale.')
    receipt = {'utc_hour': slot, 'captured_at': item['captured_at'], 'filename': name,
               'image_sha256': hashlib.sha256(image.read_bytes()).hexdigest(),
               'source': 'hourly_schedule', 'frame_id': item['id'],
               'door_state': 'unreviewed', 'clearance': 'unreviewed'}
    temporary = state_path.with_suffix('.json.next')
    with temporary.open('w', encoding='utf-8') as stream:
        json.dump(receipt, stream, indent=2);stream.write('\n');stream.flush();os.fsync(stream.fileno())
    os.replace(temporary, state_path)
    # The durable JPEG/SQLite entry is authoritative; the bounded receipt log is provenance.
    log = root/'hourly-snapshots.jsonl'
    if log.exists() and log.stat().st_size > 1024*1024:
        os.replace(log, log.with_suffix('.jsonl.1'))
    with log.open('a', encoding='utf-8') as stream:
        stream.write(json.dumps(receipt, separators=(',', ':'))+'\n')
    return {'saved': True, **receipt}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--data-dir', type=Path, default=Path('/var/lib/garage-capture'))
    parser.add_argument('--base-url', default='http://127.0.0.1:8080')
    parser.add_argument('--force', action='store_true', help='Save a commissioning sample even if this hour already has one.')
    args = parser.parse_args()
    # systemd serializes its service; flock also covers direct/manual invocations.
    args.data_dir.mkdir(parents=True, exist_ok=True)
    with (args.data_dir/'hourly-snapshot.lock').open('a') as lock:
        if os.name == 'posix':
            import fcntl
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        print(json.dumps(capture_hour(args.data_dir, args.base_url, force=args.force)))


if __name__ == '__main__':
    main()
