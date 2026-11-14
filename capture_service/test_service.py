"""Loopback integration checks; fake JPEG camera and temporary data only.

Run: python -m unittest discover -s capture_service -p test_service.py -v
No real camera, external network, GPIO or garage opener is accessed.
"""
from io import BytesIO
import json
from pathlib import Path
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import Request, urlopen
from zipfile import ZipFile

from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parent))
from collector import CaptureManager, SNAPSHOT_RETENTION_SECONDS, utc
from server import CaptureServer, MAX_BODY


class FakeCamera:
    def __init__(self):
        self._lock = threading.Lock()
        self.push('black')

    def push(self, color):
        output = BytesIO()
        Image.new('RGB', (128, 72), color).save(output, format='JPEG')
        with self._lock:
            self._frame = output.getvalue(), time.time()

    def disconnect(self):
        with self._lock:
            self._frame = None, 0

    def latest(self):
        with self._lock:
            return self._frame

    def status(self):
        jpeg, timestamp = self.latest()
        return {'connected': bool(jpeg), 'error': None if jpeg else 'Fake camera disconnected',
                'width': 128, 'height': 72, 'last_frame_at': utc(timestamp) if timestamp else None}


class FakeSpeaker:
    def __init__(self):
        self.available, self.busy, self.test_calls = True, False, 0
        self.failure = None
        self.entered = self.release = None

    def status(self):
        return {'configured': True, 'available': self.available, 'busy': self.busy,
                'message': 'Fake speaker configured', 'error': self.failure,
                'last_test_at': None, 'last_test_ok': None}

    def test(self):
        self.test_calls += 1
        if not self.available:
            raise RuntimeError('Speaker output is not configured.')
        if self.busy:
            raise RuntimeError('A speaker test is already running.')
        if self.failure:
            raise RuntimeError(self.failure)
        self.busy = True
        try:
            if self.entered:
                self.entered.set()
            if self.release:
                self.release.wait(3)
        finally:
            self.busy = False
        return self.status()


class FakeAnnouncer:
    def __init__(self):
        self.enabled, self.available, self.busy = True, True, False
        self.set_calls = []
        self.error = None

    def status(self):
        return {'enabled': self.enabled, 'available': self.available, 'busy': self.busy,
                'last_message': 'Camera ready.', 'last_spoken_at': '2026-10-31T20:00:00Z',
                'error': self.error}

    def set_enabled(self, enabled):
        self.set_calls.append(enabled)
        self.enabled = enabled


class CaptureHTTPTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory(prefix='garage-capture-test-')
        self.camera = FakeCamera()
        self.speaker = FakeSpeaker()
        self._start_server()

    def _start_server(self):
        self.manager = CaptureManager(self.camera, self.directory.name)
        self.server = CaptureServer(('127.0.0.1', 0), self.camera, self.manager, self.speaker)
        self.base = 'http://127.0.0.1:'+str(self.server.server_port)
        self.thread = threading.Thread(target=self.server.serve_forever,
                                       kwargs={'poll_interval': .01}, daemon=True)
        self.thread.start()

    def _stop_server(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=2)
        self.manager.close()

    def tearDown(self):
        self._stop_server()
        self.directory.cleanup()

    def test_snapshot_retention_preserves_boundary_and_recordings(self):
        cutoff = int(time.time())-SNAPSHOT_RETENTION_SECONDS
        jpeg, _ = self.camera.latest()
        with self.manager._lock:
            session = self.manager._new_session()
            expired = self.manager._save(jpeg, cutoff-1, 'manual', None, session)
            boundary = self.manager._save(jpeg, cutoff, 'manual', None, session)
            recording = self.manager._save(jpeg, cutoff-2, 'motion', None, session)
            recent = self.manager._save(jpeg, cutoff+1, 'manual', None, session)
        self.assertFalse(self.manager.status()['capture']['running'])
        self.manager._prune_expired_snapshots(utc(cutoff))
        items = self.manager.list_frames()['items']
        self.assertEqual([r['id'] for r in items], [recent['id'], recording['id'], boundary['id']])
        self.assertIsNone(self.manager.resolve_frame(expired['filename']))
        for directory in (self.manager.images_dir, self.manager.thumbs_dir):
            self.assertFalse((directory/expired['filename']).exists())
            self.assertEqual(len(list(directory.iterdir())), 3)
        status = self.manager.status()
        self.assertEqual(status['capture']['total_images'], 3)
        self.assertEqual(status['capture']['last_saved_at'], recent['captured_at'])
        self.assertEqual(status['storage']['used_bytes'], sum(
            p.stat().st_size for d in (self.manager.images_dir, self.manager.thumbs_dir) for p in d.iterdir()))

    def test_snapshot_retention_resumes_pending_file_deletions_after_restart(self):
        cutoff = int(time.time())-SNAPSHOT_RETENTION_SECONDS
        jpeg, _ = self.camera.latest()
        with self.manager._lock:
            expired = self.manager._save(jpeg, cutoff-1, 'manual', None, self.manager._new_session())
        thumbnail = self.manager.thumbs_dir/expired['filename']
        unlink = Path.unlink

        def fail_thumbnail(path, *args, **kwargs):
            if path == thumbnail:
                raise PermissionError('Temporary failure')
            return unlink(path, *args, **kwargs)

        with patch.object(Path, 'unlink', fail_thumbnail), self.assertRaises(PermissionError):
            self.manager._prune_expired_snapshots(utc(cutoff))
        self.assertEqual(self.manager.list_frames()['total'], 0)
        self.assertTrue(thumbnail.is_file())
        self._stop_server()
        self.manager._retention_marker.touch()
        self._start_server()
        deadline = time.monotonic()+3
        while self.manager.status()['storage']['used_bytes'] and time.monotonic() < deadline:
            time.sleep(.05)
        self.assertFalse(thumbnail.exists())
        self.assertEqual(self.manager.status()['storage']['used_bytes'], 0)
        self.assertFalse(self.manager._prune_expired_snapshots(utc(cutoff)))

    def request(self, path, method='GET', payload=None, *, token=True, headers=None, raw=None):
        request_headers = dict(headers or {})
        if method == 'POST':
            if raw is None:
                raw = json.dumps(payload if payload is not None else {}).encode()
            request_headers.setdefault('Content-Type', 'application/json')
            if token:
                request_headers.setdefault('X-CSRF-Token', self.server.csrf_token)
        request = Request(self.base+path, data=raw, method=method, headers=request_headers)
        try:
            response = urlopen(request, timeout=5)
        except HTTPError as exc:
            response = exc
        with response:
            data = response.read()
            parsed = json.loads(data) if 'application/json' in response.headers.get('Content-Type', '') and data else data
            return response.status, parsed, response.headers

    def wait_for_count(self, count):
        deadline = time.monotonic()+3
        while time.monotonic() < deadline:
            if self.manager.status()['capture']['total_images'] >= count:
                return
            time.sleep(.025)
        self.fail('Collector did not save the expected frame')

    def snapshot(self):
        status, result, _ = self.request('/api/snapshot', 'POST')
        self.assertEqual(status, 200, result)
        return result['item']

    def test_status_preview_and_first_install_paused(self):
        status, result, headers = self.request('/api/status')
        self.assertEqual(status, 200)
        self.assertFalse(result['capture']['running'])
        self.assertEqual(result['capture']['total_images'], 0)
        self.assertTrue(result['camera']['connected'])
        self.assertEqual(result['csrf_token'], self.server.csrf_token)
        self.assertEqual(headers['Cache-Control'], 'no-store')
        self.assertEqual(headers['X-Content-Type-Options'], 'nosniff')
        code, jpeg, headers = self.request('/preview.jpg')
        self.assertEqual(code, 200)
        self.assertEqual(headers.get_content_type(), 'image/jpeg')
        self.assertEqual(jpeg, self.camera.latest()[0])
        code, body, _ = self.request('/preview.jpg', method='HEAD')
        self.assertEqual((code, body), (200, b''))

    def test_preview_offline_and_snapshot_without_frame(self):
        self.camera.disconnect()
        status, body, _ = self.request('/preview.jpg')
        self.assertEqual(status, 503)
        self.assertIn('error', body)
        status, body, _ = self.request('/api/snapshot', 'POST')
        self.assertEqual(status, 400)
        self.assertEqual(self.manager.status()['capture']['total_images'], 0)

    def test_start_settings_stop_and_idempotent_start(self):
        status, result, _ = self.request('/api/start', 'POST', {'mode': 'interval', 'interval_seconds': 2})
        self.assertEqual(status, 200, result)
        self.assertTrue(result['capture']['running'])
        self.assertEqual(result['settings']['interval_seconds'], 2)
        self.wait_for_count(1)
        session = self.manager.status()['capture']['session_id']
        status, result, _ = self.request('/api/start', 'POST')
        self.assertEqual(status, 200)
        self.assertEqual(result['capture']['session_id'], session)
        time.sleep(.15)
        self.assertEqual(self.manager.status()['capture']['total_images'], 1)
        status, result, _ = self.request('/api/settings', 'POST', {'mode': 'motion', 'motion_threshold': .1})
        self.assertEqual(status, 200)
        self.assertEqual(result['settings']['motion_threshold'], .1)
        status, result, _ = self.request('/api/stop', 'POST')
        self.assertEqual(status, 200)
        self.assertFalse(result['capture']['running'])

    def test_controls_reject_missing_token_foreign_origin_and_cross_site(self):
        for headers, token in [({}, False), ({'Origin': 'http://evil.example'}, True),
                               ({'Origin': 'http://127.0.0.1:1'}, True),
                               ({'Sec-Fetch-Site': 'cross-site'}, True),
                               ({'X-CSRF-Token': 'wrong-token'}, True)]:
            with self.subTest(headers=headers):
                status, _, _ = self.request('/api/start', 'POST', token=token, headers=headers)
                self.assertEqual(status, 403)
                self.assertFalse(self.manager.status()['capture']['running'])
        status, body, _ = self.request('/api/settings', 'POST', {'interval_seconds': 3},
                                       headers={'Origin': self.base, 'Sec-Fetch-Site': 'same-origin'})
        self.assertEqual(status, 200, body)

    def test_rejects_unrecognized_hosts(self):
        for host in ('evil.example', '8.8.8.8', '0.0.0.0', 'user@localhost'):
            with self.subTest(host=host):
                status, _, _ = self.request('/api/status', headers={'Host': host})
                self.assertEqual(status, 403)

    def test_invalid_setting_values_are_atomic(self):
        before = self.manager.status()['settings']
        for bad in ({'mode': 'invalid'}, {'motion_threshold': float('nan')},
                    {'max_storage_gb': float('inf')}, {'max_storage_gb': .01},
                    {'interval_seconds': True}, {'interval_seconds': 0},
                    {'cooldown_seconds': -1}, {'mode': 'interval', 'extra': 1}):
            with self.subTest(bad=bad):
                code, _, _ = self.request('/api/settings', 'POST', bad)
                self.assertEqual(code, 400)
                self.assertEqual(self.manager.status()['settings'], before)

    def test_body_limits_json_types_and_control_arguments(self):
        for raw, headers, expected in [(b'{broken', {}, 400), (b'[]', {}, 400),
                                       (b'null', {}, 400), (b'{}', {'Content-Type': 'text/plain'}, 415),
                                       (b'x'*(MAX_BODY+1), {}, 413),
                                       (b'{}', {'Transfer-Encoding': 'chunked'}, 400)]:
            with self.subTest(expected=expected, headers=headers):
                code, _, _ = self.request('/api/start', 'POST', raw=raw, headers=headers)
                self.assertEqual(code, expected)
                self.assertFalse(self.manager.status()['capture']['running'])
        for endpoint in ('stop', 'snapshot'):
            code, _, _ = self.request('/api/'+endpoint, 'POST', {'extra': 1})
            self.assertEqual(code, 400)

    def test_frame_snapshot_gallery_thumbnail_and_traversal_protection(self):
        item = self.snapshot()
        self.assertEqual(item['reason'], 'manual')
        self.assertFalse(self.manager.status()['capture']['running'])
        code, result, _ = self.request('/api/frames?limit=1&offset=0')
        self.assertEqual(code, 200)
        self.assertEqual(result['total'], 1)
        self.assertEqual(result['items'][0]['id'], item['id'])
        self.assertEqual((item['width'], item['height']), (128, 72))
        for route in (item['url'], item['thumbnail_url']):
            code, jpeg, headers = self.request(route)
            self.assertEqual(code, 200)
            self.assertEqual(headers.get_content_type(), 'image/jpeg')
            with Image.open(BytesIO(jpeg)) as image:
                self.assertEqual(image.format, 'JPEG')
        code, sessions, _ = self.request('/api/sessions')
        self.assertEqual(code, 200)
        self.assertEqual(sessions['items'][0]['id'], item['session_id'])
        for route in ('/media/../capture.sqlite3', '/thumbs/%2e%2e%2fcapture.sqlite3',
                      '/media/not-a-capture.jpg', '/static/../collector.py'):
            with self.subTest(route=route):
                code, _, _ = self.request(route)
                self.assertEqual(code, 404)

    def test_pagination_and_session_parameter_bounds(self):
        for query in ('limit=201', 'limit=0', 'offset=-1', 'offset=10000001',
                      'limit=1&limit=2', 'limit=abc', 'session_id=../../etc/passwd',
                      'session_id=', 'session_id=x&session_id=y'):
            with self.subTest(query=query):
                status, _, _ = self.request('/api/frames?'+query)
                self.assertEqual(status, 400)

    def test_streamed_zip_has_manifest_and_exact_images_with_session_filter(self):
        first = self.snapshot()
        self.camera.push('red')
        second = self.snapshot()
        for session, expected in [(None, [first, second]), (first['session_id'], [first])]:
            query = '?'+urlencode({'session_id': session}) if session else ''
            code, data, headers = self.request('/api/export.zip'+query)
            self.assertEqual(code, 200)
            self.assertIn('attachment;', headers['Content-Disposition'])
            with ZipFile(BytesIO(data)) as bundle:
                self.assertIsNone(bundle.testzip())
                rows = [json.loads(line) for line in bundle.read('manifest.jsonl').splitlines()]
                self.assertEqual([row['id'] for row in rows], [row['id'] for row in expected])
                self.assertIn('README.txt', bundle.namelist())
                for row in expected:
                    self.assertEqual(bundle.read('images/'+row['filename']),
                                     self.manager.resolve_frame(row['filename']).read_bytes())

    def test_second_export_is_rejected_while_busy(self):
        self.server.export_lock.acquire()
        try:
            code, _, _ = self.request('/api/export.zip')
            self.assertEqual(code, 409)
        finally:
            self.server.export_lock.release()

    def test_capture_resume_and_manual_stop_survive_service_restart(self):
        code, _, _ = self.request('/api/start', 'POST')
        self.assertEqual(code, 200)
        self.wait_for_count(1)
        session = self.manager.status()['capture']['session_id']
        self._stop_server()
        self.camera.push('blue')
        self._start_server()
        status = self.manager.status()
        self.assertTrue(status['capture']['running'])
        self.assertEqual(status['capture']['session_id'], session)
        self.request('/api/stop', 'POST')
        self._stop_server()
        self._start_server()
        self.assertFalse(self.manager.status()['capture']['running'])
        self.assertGreaterEqual(self.manager.status()['capture']['total_images'], 1)

    def test_storage_limit_pauses_preserves_images_and_remains_paused_after_restart(self):
        frame = self.snapshot()
        original = self.manager.resolve_frame(frame['filename']).read_bytes()
        self.request('/api/settings', 'POST', {'max_storage_gb': .1})
        with self.manager._lock:
            self.manager._used_bytes = int(.1*1024**3)
        # The real collector's cap guard is exercised, without filling a disk.
        code, _, _ = self.request('/api/snapshot', 'POST')
        self.assertGreaterEqual(code, 400)
        status = self.manager.status()
        self.assertFalse(status['capture']['running'])
        self.assertIn('Storage limit', status['capture']['error'])
        self.assertEqual(status['capture']['total_images'], 1)
        self.assertEqual(self.manager.resolve_frame(frame['filename']).read_bytes(), original)
        self._stop_server()
        self._start_server()
        self.assertFalse(self.manager.status()['capture']['running'])
        self.assertIn('Storage limit', self.manager.status()['capture']['error'])
        self.assertEqual(self.manager.status()['capture']['total_images'], 1)

    def test_speaker_status_and_get_routes_never_play(self):
        code, result, _ = self.request('/api/status')
        self.assertEqual(code, 200)
        self.assertTrue(result['speaker']['available'])
        self.assertEqual(self.speaker.test_calls, 0)
        code, _, _ = self.request('/api/speaker/test')
        self.assertEqual(code, 404)
        self.assertEqual(self.speaker.test_calls, 0)

    def test_manual_speaker_test_works_without_camera_or_collection(self):
        self.camera.disconnect()
        code, result, _ = self.request('/api/speaker/test', 'POST')
        self.assertEqual(code, 200, result)
        self.assertEqual(self.speaker.test_calls, 1)
        self.assertFalse(result['capture']['running'])
        self.assertEqual(result['capture']['total_images'], 0)

    def test_speaker_requires_csrf_origin_and_empty_body(self):
        for payload, headers, token, expected in [({}, {}, False, 403),
                ({}, {'Origin': 'http://other.example'}, True, 403),
                ({}, {'Sec-Fetch-Site': 'cross-site'}, True, 403),
                ({'device': 'other-output'}, {}, True, 400),
                ({'command': 'arbitrary-program'}, {}, True, 400)]:
            with self.subTest(payload=payload, headers=headers):
                code, _, _ = self.request('/api/speaker/test', 'POST', payload, token=token, headers=headers)
                self.assertEqual(code, expected)
        self.assertEqual(self.speaker.test_calls, 0)

    def test_unavailable_busy_and_failed_speaker_tests_return_conflict(self):
        for available, busy, error in [(False, False, None), (True, True, None),
                                      (True, False, 'Speaker playback failed')]:
            with self.subTest(available=available, busy=busy, error=error):
                self.speaker.available, self.speaker.busy, self.speaker.failure = available, busy, error
                code, body, _ = self.request('/api/speaker/test', 'POST')
                self.assertEqual(code, 409)
                self.assertIn('error', body)
                self.assertFalse(self.manager.status()['capture']['running'])

    def test_capture_stop_and_preview_remain_available_during_speaker_test(self):
        self.request('/api/start', 'POST')
        self.wait_for_count(1)
        self.speaker.entered, self.speaker.release = threading.Event(), threading.Event()
        result = []
        worker = threading.Thread(target=lambda: result.append(self.request('/api/speaker/test', 'POST')),
                                  daemon=True)
        worker.start()
        try:
            self.assertTrue(self.speaker.entered.wait(2))
            code, status, _ = self.request('/api/stop', 'POST')
            self.assertEqual(code, 200)
            self.assertFalse(status['capture']['running'])
            code, _, _ = self.request('/preview.jpg')
            self.assertEqual(code, 200)
        finally:
            self.speaker.release.set()
            worker.join(timeout=3)
        self.assertFalse(worker.is_alive())
        self.assertEqual(result[0][0], 200)

    def test_spoken_status_get_and_toggle_do_not_change_capture_or_test_speaker(self):
        announcer = self.server.announcements = FakeAnnouncer()
        code, result, _ = self.request('/api/status')
        self.assertEqual(code, 200)
        self.assertEqual(result['announcements'], announcer.status())
        self.assertEqual(announcer.set_calls, [])
        for enabled in (False, True):
            code, result, _ = self.request('/api/audio/settings', 'POST', {'enabled': enabled})
            self.assertEqual(code, 200, result)
            self.assertIs(result['announcements']['enabled'], enabled)
            self.assertFalse(result['capture']['running'])
            self.assertEqual(result['capture']['total_images'], 0)
        self.assertEqual(announcer.set_calls, [False, True])
        self.assertEqual(self.speaker.test_calls, 0)
        code, _, _ = self.request('/api/audio/settings')
        self.assertEqual(code, 404)
        self.assertEqual(announcer.set_calls, [False, True])

    def test_spoken_status_settings_require_csrf_origin_and_exact_boolean(self):
        announcer = self.server.announcements = FakeAnnouncer()
        for payload, headers, token, expected in [({'enabled': False}, {}, False, 403),
                ({'enabled': False}, {'Origin': 'http://other.example'}, True, 403),
                ({'enabled': False}, {'Sec-Fetch-Site': 'cross-site'}, True, 403),
                ({}, {}, True, 400), ({'enabled': 1}, {}, True, 400),
                ({'enabled': 0}, {}, True, 400), ({'enabled': 'false'}, {}, True, 400),
                ({'enabled': None}, {}, True, 400),
                ({'enabled': False, 'text': 'arbitrary speech'}, {}, True, 400),
                ({'enabled': False, 'device': 'other-output'}, {}, True, 400)]:
            with self.subTest(payload=payload, headers=headers):
                code, _, _ = self.request('/api/audio/settings', 'POST', payload, headers=headers, token=token)
                self.assertEqual(code, expected)
        self.assertEqual(announcer.set_calls, [])

    def test_spoken_status_optional_or_unavailable_and_can_always_be_muted(self):
        code, result, _ = self.request('/api/status')
        self.assertEqual(code, 200)
        self.assertFalse(result['announcements']['available'])
        code, _, _ = self.request('/api/audio/settings', 'POST', {'enabled': False})
        self.assertEqual(code, 409)
        announcer = self.server.announcements = FakeAnnouncer()
        announcer.available, announcer.error = False, 'Speech tool unavailable'
        code, _, _ = self.request('/api/audio/settings', 'POST', {'enabled': True})
        self.assertEqual(code, 409)
        self.assertEqual(announcer.set_calls, [])
        code, result, _ = self.request('/api/audio/settings', 'POST', {'enabled': False})
        self.assertEqual(code, 200, result)
        self.assertFalse(result['announcements']['enabled'])
        self.assertEqual(announcer.set_calls, [False])

    def test_spoken_status_busy_does_not_block_capture_stop_or_mute(self):
        announcer = self.server.announcements = FakeAnnouncer()
        announcer.busy = True
        self.request('/api/start', 'POST')
        self.wait_for_count(1)
        code, result, _ = self.request('/api/stop', 'POST')
        self.assertEqual(code, 200)
        self.assertFalse(result['capture']['running'])
        code, result, _ = self.request('/api/audio/settings', 'POST', {'enabled': False})
        self.assertEqual(code, 200)
        self.assertFalse(result['announcements']['enabled'])
        code, _, _ = self.request('/preview.jpg')
        self.assertEqual(code, 200)


if __name__ == '__main__':
    unittest.main()
