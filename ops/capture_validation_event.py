"""Collect a short, unlabeled validation sequence from the existing Pi preview."""

import argparse
from datetime import datetime, timezone
import hashlib
from http.client import HTTPException
from io import BytesIO
import json
from pathlib import Path
import re
import time
from urllib.request import ProxyHandler, build_opener
from uuid import uuid4

from PIL import Image


ROOT = Path(__file__).resolve().parents[1]
MAX_JPEG = 2 * 1024 * 1024
INTERVAL = 0.5


def capture(base, event_name, duration, destination):
    opener = build_opener(ProxyHandler({}))
    started = datetime.now(timezone.utc)
    event_id = f"{event_name}-{started:%Y%m%dT%H%M%S%fZ}-{uuid4().hex[:8]}"
    folder = destination / event_id
    images = folder / 'images'
    images.mkdir(parents=True, exist_ok=False)
    rows, failures, seen = [], [], set()
    duplicate_count = 0
    deadline = time.monotonic() + duration
    print(f'Recording {event_id} for {duration} seconds.', flush=True)
    try:
        while time.monotonic() < deadline:
            tick = time.monotonic()
            requested = datetime.now(timezone.utc)
            try:
                with opener.open(base.rstrip('/') + '/preview.jpg', timeout=2) as response:
                    jpeg = response.read(MAX_JPEG + 1)
                received = datetime.now(timezone.utc)
                if len(jpeg) > MAX_JPEG:
                    raise ValueError('Preview exceeded the JPEG size limit.')
                digest = hashlib.sha256(jpeg).hexdigest()
                if digest in seen:
                    duplicate_count += 1
                else:
                    with Image.open(BytesIO(jpeg)) as image:
                        if image.format != 'JPEG' or image.size != (720, 1280):
                            raise ValueError('Expected the existing 720 x 1280 portrait JPEG.')
                        image.load()
            except (OSError, HTTPException, ValueError) as error:
                failures.append({'requested_at': requested.isoformat(), 'error': str(error)})
            else:
                if digest not in seen:
                    filename = f'{received:%Y%m%dT%H%M%S_%fZ}_{digest[:8]}.jpg'
                    path = images / filename
                    with path.open('xb') as file:
                        file.write(jpeg)
                    seen.add(digest)
                    rows.append({'id': digest, 'image_sha256': digest,
                                 'image': path.relative_to(folder).as_posix(),
                                 'event_id': event_id, 'requested_at': requested.isoformat(),
                                 'received_at': received.isoformat(), 'review_status': 'unreviewed'})
            time.sleep(max(0.0, min(deadline, tick + INTERVAL) - time.monotonic()))
    finally:
        manifest = {'event_id': event_id, 'source': 'Pi full-resolution preview',
                    'timestamp_basis': 'Desktop request and receipt UTC, approximate observation time',
                    'fitting_allowed': False, 'duplicate_previews': duplicate_count,
                    'errors': failures, 'items': rows}
        with (folder / 'manifest.json').open('x', encoding='utf8') as file:
            json.dump(manifest, file, indent=2)
            file.write('\n')
    return folder, len(rows), len(failures)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('event', help='A short event name, such as dusk-clear-close')
    parser.add_argument('--base', default='http://192.168.1.47:8080')
    parser.add_argument('--seconds', type=int, default=45)
    args = parser.parse_args()
    if not re.fullmatch('[a-z][a-z0-9-]{1,59}', args.event):
        parser.error('Use 2 to 60 lowercase letters, digits and hyphens for the event name.')
    if not 3 <= args.seconds <= 90:
        parser.error('Use a duration from 3 to 90 seconds.')
    folder, frames, failures = capture(args.base, args.event, args.seconds, ROOT / 'data/validation-events')
    print(f'{frames} distinct frames and {failures} read errors saved in {folder}')
    if frames < 2:
        raise SystemExit(1)


if __name__ == '__main__':
    main()
