"""Native browser navigation/form tests, synthetic camera and loopback only."""
import http.client
import json
from pathlib import Path
import sys
import tempfile
import threading
import time
import unittest
from urllib.parse import urlencode

sys.path.insert(0, str(Path(__file__).resolve().parent))
from collector import CaptureManager, utc
from server import CaptureServer
from test_service import FakeCamera, FakeSpeaker


class Detector:
    state = 'open_clear'
    def status(self):
        return {'operation_mode': 'detect', 'state': self.state,
                'frame_age_seconds': 0, 'frame_timestamp': utc(),
                'model': {'model_id': 'fixture <script>alert(1)</script>'}}


class SimpleViewTests(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory(prefix='garage-simple-view-')
        self.camera = FakeCamera()
        self.manager = CaptureManager(self.camera, self.folder.name)
        self.detector = Detector()
        self.server = CaptureServer(('127.0.0.1', 0), self.camera, self.manager,
                                    FakeSpeaker(), detector=self.detector)
        self.thread = threading.Thread(target=self.server.serve_forever,
                                       kwargs={'poll_interval': .01}, daemon=True)
        self.thread.start()
        self.release = None

    def tearDown(self):
        if self.release is not None:
            self.release.set()
        self.server.shutdown(); self.server.server_close(); self.thread.join(timeout=2)
        if self.server.status_probe._sample is not None:
            self.server.status_probe._sample.done.wait(.5)
        self.manager.close(); self.folder.cleanup()

    def request(self, path, *, method='GET', body=None, headers=None):
        connection = http.client.HTTPConnection('127.0.0.1', self.server.server_port, timeout=3)
        try:
            connection.request(method, path, body=body, headers=headers or {})
            response = connection.getresponse()
            return response.status, dict(response.getheaders()), response.read().decode()
        finally:
            connection.close()

    def form(self, token=None, **headers):
        return {'Content-Type': 'application/x-www-form-urlencoded', **headers}, urlencode(
            {'csrf_token': self.server.csrf_token if token is None else token})

    def test_native_page_shows_current_status_without_javascript_or_capture_side_effect(self):
        code, headers, body = self.request('/simple')
        self.assertEqual(code, 200)
        self.assertIn('no-store', headers['Cache-Control'])
        self.assertIn('Door open · Clear', body)
        self.assertIn('http-equiv="refresh" content="4;url=/simple"', body)
        self.assertIn('method="post" action="/simple/snapshot"', body)
        self.assertIn('/preview-small.jpg?t=', body)
        self.assertIn('&lt;script&gt;alert(1)&lt;/script&gt;', body)
        self.assertNotIn('<script', body)
        self.assertNotIn('fetch(', body)
        self.assertEqual(self.manager.status()['capture']['total_images'], 0)
        self.assertIn("form-action 'self'", headers['Content-Security-Policy'])
        reads = self.server.web_diagnostics.read_diagnostics()['http_reads']
        self.assertEqual(reads[-1]['path'], '/simple')
        self.assertTrue(reads[-1]['write_completed'])
        self.assertNotIn(self.server.csrf_token, json.dumps(reads))
        self.assertEqual(self.request('/simple/snapshot')[0], 404)
        self.assertEqual(self.manager.status()['capture']['total_images'], 0)

    def test_native_post_saves_once_and_redirect_get_refresh_does_not_replay(self):
        headers, body = self.form()
        code, response_headers, _ = self.request('/simple/snapshot', method='POST', body=body, headers=headers)
        self.assertEqual(code, 303)
        location = response_headers['Location']
        self.assertRegex(location, r'^/simple\?saved=\d{8}T\d{6}_\d{6}Z_[a-f0-9]{8}\.jpg$')
        for _ in range(2):
            self.assertIn('Snapshot saved.', self.request(location)[2])
        self.assertEqual(self.manager.status()['capture']['total_images'], 1)
        item = self.manager.list_frames()['items'][0]
        self.assertTrue(self.manager.resolve_frame(item['filename']).is_file())
        self.assertFalse(self.manager.status()['capture']['running'])

    def test_model_name_uses_pacific_build_time_and_keeps_the_api_identifier(self):
        original_status = self.detector.status()
        model = {**original_status['model'], 'trained_at': '2026-11-04T08:04:53.991924-08:00'}
        self.detector.status = lambda: {**original_status, 'model': model}
        _, _, payload = self.request('/api/status')
        result = json.loads(payload)['detection']['model']
        self.assertEqual(result['display_name'], '2026-11-04 08:04:53 PST')
        self.assertEqual(result['model_id'], model['model_id'])
        self.assertIn('Model: 2026-11-04 08:04:53 PST', self.request('/simple')[2])
        self.assertNotIn('display_name', model)
        model['trained_at'] = '2026-07-01T06:04:53Z'
        self.assertIn('Model: 2026-06-30 23:04:53 PDT', self.request('/simple')[2])

    def test_form_retains_csrf_origin_and_exact_payload_boundaries(self):
        for token, extra in (('wrong', {}), (None, {'Origin': 'http://foreign.invalid'}),
                             (None, {'Sec-Fetch-Site': 'cross-site'})):
            headers, body = self.form(token, **extra)
            code, _, page = self.request('/simple/snapshot', method='POST', body=body, headers=headers)
            self.assertEqual(code, 403)
            self.assertIn('Simple view', page)
        headers, body = self.form()
        self.assertEqual(self.request('/simple/snapshot', method='POST', body=body+'&other=x', headers=headers)[0], 403)
        self.assertEqual(self.request('/simple/snapshot', method='POST', body=body+'&'+body, headers=headers)[0], 403)
        self.assertEqual(self.request('/simple/snapshot', method='POST', body='{}', headers={'Content-Type':'application/json'})[0], 400)
        self.assertEqual(self.manager.status()['capture']['total_images'], 0)

    def test_delayed_status_keeps_native_page_available_without_stale_clear(self):
        self.assertIn('Door open · Clear', self.request('/simple')[2])
        self.release = threading.Event()
        self.server.status_probe.timeout = .05
        self.server.status = lambda: self.release.wait(2) or {}
        started = time.monotonic()
        code, _, page = self.request('/simple')
        self.assertEqual(code, 200)
        self.assertLess(time.monotonic()-started, .4)
        self.assertIn('Assessment unavailable', page)
        self.assertIn('Pi is online, but status is delayed', page)
        self.assertNotIn('Door open · Clear', page)
        self.assertIn('Save snapshot', page)

    def test_stale_or_disconnected_camera_never_renders_old_clear_assessment(self):
        original = self.detector.status
        for bad_age in (4, float('nan'), True, None):
            self.detector.status = lambda: {**original(), 'frame_age_seconds': bad_age}
            self.assertIn('Assessment unavailable', self.request('/simple')[2])
        self.detector.status = original
        self.camera.disconnect()
        page = self.request('/simple')[2]
        self.assertIn('Assessment unavailable', page)
        self.assertIn('type="submit" disabled', page)

    def test_unavailable_camera_form_errors_remain_readable_and_do_not_save(self):
        self.camera.disconnect()
        headers, body = self.form()
        code, _, page = self.request('/simple/snapshot', method='POST', body=body, headers=headers)
        self.assertEqual(code, 409)
        self.assertIn('No fresh camera frame', page)
        self.assertIn('Refresh now', page)
        self.assertEqual(self.manager.status()['capture']['total_images'], 0)


if __name__ == '__main__':
    unittest.main()
