"""Exercise the installed Pi service with its real webcam, keeping saved data.

sample leaves collection on for the controlled service-restart check;
finish verifies that restart and leaves collection paused for mounting.
"""
import argparse
from datetime import datetime, timezone
from io import BytesIO
import json
from pathlib import Path
import time
from urllib.request import Request, urlopen
from zipfile import ZipFile
from PIL import Image

ROOT = Path(__file__).resolve().parent.parent
REPORT = ROOT/'review'/'capture-service-live.json'


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('phase', choices=('sample', 'finish'))
    parser.add_argument('--url', default='http://192.168.1.47:8080')
    args = parser.parse_args()
    report = json.loads(REPORT.read_text()) if REPORT.exists() else {'checks': {}}
    def get(path):
        with urlopen(args.url+path, timeout=12) as response:
            return response.read()
    def status():
        return json.loads(get('/api/status'))
    def post(path, body):
        token = status()['csrf_token']
        request = Request(args.url+path, data=json.dumps(body).encode(),
                          headers={'Content-Type': 'application/json',
                                   'X-CSRF-Token': token, 'Origin': args.url})
        with urlopen(request, timeout=12) as response:
            return json.load(response)
    def wait_camera():
        deadline = time.monotonic()+12
        while True:
            current = status()
            if current['camera']['connected']:
                return current
            if time.monotonic() > deadline:
                raise AssertionError('No live camera after service restart')
            time.sleep(.5)
    current = wait_camera()
    if args.phase == 'sample':
        assert not current['capture']['running']
        report['checks']['manual_stop_survived_real_service_restart'] = True
        initial = current['capture']['total_images']
        with Image.open(BytesIO(get('/preview.jpg'))) as image:
            preview_size = image.size
            image.verify()
        report['checks']['real_preview_matches_reported_dimensions'] = preview_size == (
            current['camera']['width'], current['camera']['height'])
        post('/api/start', {'mode': 'interval', 'interval_seconds': 1})
        time.sleep(3.5)
        stopped = post('/api/stop', {})
        assert stopped['capture']['total_images'] >= initial+3
        saved_count = stopped['capture']['total_images']
        time.sleep(1.3)
        assert status()['capture']['total_images'] == saved_count
        report['checks']['real_interval_collection_and_stop'] = True
        motion = post('/api/start', {'mode': 'motion', 'background_interval_seconds': 5,
                                    'cooldown_seconds': 2, 'motion_threshold': .02})
        time.sleep(6.3)
        rows = json.loads(get('/api/frames?limit=100&session_id='+motion['capture']['session_id']))['items']
        assert any(row['reason'] == 'background' for row in rows), [r['reason'] for r in rows]
        report['checks']['real_motion_mode_periodic_background_saved'] = True
        post('/api/settings', {'mode': 'motion', 'background_interval_seconds': 30,
                              'interval_seconds': 5, 'max_storage_gb': 2})
        download = get('/api/export.zip')
        (ROOT/'review'/'capture-service-export-smoke.zip').write_bytes(download)
        with ZipFile(BytesIO(download)) as bundle:
            assert bundle.testzip() is None
            metadata = [json.loads(line) for line in bundle.read('manifest.jsonl').splitlines()]
            assert len(metadata) >= initial+5
            for row in metadata:
                with Image.open(BytesIO(bundle.read('images/'+row['filename']))) as image:
                    assert image.size == (row['width'], row['height'])
                    image.verify()
            thumbnail = get(metadata[-1]['thumbnail_url'])
            with Image.open(BytesIO(thumbnail)) as image:
                assert image.width <= 320 and image.height <= 320
                image.verify()
        report['checks']['real_export_manifest_jpegs_and_thumbnail'] = True
        report['exported_images'] = len(metadata)
        report['before_running_restart_image_count'] = status()['capture']['total_images']
        report['phase'] = 'awaiting_running_service_restart'
    else:
        assert current['capture']['running']
        assert current['capture']['total_images'] >= report['before_running_restart_image_count']
        assert current['settings']['background_interval_seconds'] == 30
        report['checks']['running_state_settings_images_survived_real_service_restart'] = True
        current = post('/api/stop', {})
        assert not current['capture']['running'] and current['camera']['connected']
        report['checks']['final_collection_paused_preview_available'] = True
        current.pop('csrf_token', None)
        report['final_status'] = current
        report['phase'] = 'complete'
    report['url'] = args.url
    report['checked_at_utc'] = datetime.now(timezone.utc).isoformat()
    report['all_checks_passed'] = all(report['checks'].values())
    REPORT.write_text(json.dumps(report, indent=2)+'\n')
    print(json.dumps({'phase': report['phase'], 'all_checks_passed': report['all_checks_passed'],
                      'checks': report['checks'], 'exported_images': report.get('exported_images')}))


if __name__ == '__main__':
    main()
