"""Check the installed portrait path and preserved captures on the authorized Pi.

sample applies90°and saves one manual frame while paused. restart verifies
persistence after an independently requested service restart. No GPIO/door use.
"""
import argparse
import hashlib
from io import BytesIO
import json
from pathlib import Path
import time
from urllib.request import Request, urlopen
from zipfile import ZipFile

from PIL import Image

BASE = 'http://127.0.0.1:8080'
REPORT = Path('/var/tmp/garage-portrait-result.json')
BEFORE = Path('/var/tmp/garage-portrait-before.json')


def get(path):
    with urlopen(BASE+path, timeout=15) as response:
        return response.read()


def status():
    return json.loads(get('/api/status'))


def post(path, body):
    request = Request(BASE+path, data=json.dumps(body).encode(), method='POST',
                      headers={'Content-Type': 'application/json', 'Origin': BASE,
                               'X-CSRF-Token': status()['csrf_token']})
    with urlopen(request, timeout=15) as response:
        return json.load(response)


def wait_camera():
    deadline = time.monotonic()+20
    while time.monotonic() < deadline:
        try:
            state = status()
            if state['camera']['connected']:
                return state
        except (OSError, json.JSONDecodeError):
            pass  # A normal restart returns before the HTTP listener is ready.
        time.sleep(.5)
    raise AssertionError('Portrait camera did not become ready')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('phase', choices=('sample', 'restart'))
    args = parser.parse_args()
    before = json.loads(BEFORE.read_text())
    state = wait_camera()
    if args.phase == 'sample':
        assert not state['capture']['running'], 'Manual portrait check expects paused collection'
        post('/api/settings', {'rotation_degrees': 90})
        with Image.open(BytesIO(get('/preview.jpg'))) as image:
            image.load()
            assert image.size == (720, 1280), image.size
        saved = post('/api/snapshot', {})
        # The snapshot route returns the saved item and the current status.
        row = saved['item']
        assert (row['width'], row['height'], row['rotation_degrees']) == (720, 1280, 90)
        assert (row['source_width'], row['source_height']) == (1280, 720)
        with Image.open(BytesIO(get(row['url']))) as image:
            image.load()
            assert image.size == (720, 1280)
        with Image.open(BytesIO(get(row['thumbnail_url']))) as image:
            image.load()
            assert image.size == (180, 320), image.size
        with ZipFile(BytesIO(get('/api/export.zip?session_id='+row['session_id']))) as bundle:
            assert bundle.testzip() is None
            rows = [json.loads(line) for line in bundle.read('manifest.jsonl').splitlines()]
            exported = next(item for item in rows if item['filename'] == row['filename'])
            assert exported['rotation_degrees'] == 90
            with Image.open(BytesIO(bundle.read('images/'+row['filename']))) as image:
                image.load()
                assert image.size == (720, 1280)
        report = {'checks': {'real_preview_portrait': True, 'snapshot_and_metadata_portrait': True,
                             'thumbnail_full_portrait': True, 'session_export_portrait': True},
                  'sample_filename': row['filename'], 'initial_images': before['status']['capture']['total_images']}
    else:
        report = json.loads(REPORT.read_text())
        report['checks']['rotation_persisted_after_service_restart'] = state['settings']['rotation_degrees'] == 90
        with Image.open(BytesIO(get('/preview.jpg'))) as image:
            image.load()
            report['checks']['preview_portrait_after_restart'] = image.size == (720, 1280)
    state = wait_camera()
    state.pop('csrf_token', None)
    report['checks']['original_files_unchanged'] = all(
        hashlib.sha256((Path('/var/lib/garage-capture')/name).read_bytes()).hexdigest() == digest
        for name, digest in before['files'].items())
    original_settings = before['status']['settings']
    report['checks']['other_settings_preserved'] = all(state['settings'][key] == value
                                                      for key, value in original_settings.items())
    report['checks']['capture_remains_paused'] = not state['capture']['running']
    report['checks']['new_snapshot_preserved'] = state['capture']['total_images'] >= report['initial_images']+1
    report['status'] = state
    report['all_checks_passed'] = all(report['checks'].values())
    REPORT.write_text(json.dumps(report, indent=2)+'\n')
    print(json.dumps({'all_checks_passed': report['all_checks_passed'], 'checks': report['checks'],
                      'total_images': state['capture']['total_images']}))
    assert report['all_checks_passed']


if __name__ == '__main__':
    main()
