"""Local diagnostics and HTTP health checks with synthetic devices only."""
import concurrent.futures
import http.client
import json
from io import BytesIO
from pathlib import Path
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
from collector import CaptureManager
from server import CaptureServer
from test_service import FakeCamera, FakeSpeaker
from web_diagnostics import WebDiagnostics, validate_client_events
from PIL import Image


def payload(**changes):
    event = {'event': 'request_failed', 'at': '2026-11-01T12:34:56.123Z',
             'request': '/api/status', 'stage': 'fetch', 'status': None,
             'duration_ms': 15000, 'name': 'AbortError', 'message': 'Request timed out.',
             'visibility': 'visible', 'online': True, 'status_age_ms': 18000,
             'preview_age_ms': None, 'active_requests': 2}
    event.update(changes)
    return {'client_id': 'test_client_123', 'events': [event]}


class DiagnosticValidationTests(unittest.TestCase):
    def test_accepts_page_build_transport_and_read_tags_without_relaxing_validation(self):
        sample = payload(page_id='page_test_123', client_build='20261103-phone-v4', transport='xhr', read_id='page_test_123_a')
        self.assertEqual(validate_client_events(sample)[1], sample['events'])
        for values in ({'transport':'other'}, {'page_id':'bad/id'}, {'client_build':'x'*97}, {'read_id':17}):
            with self.subTest(values=values), self.assertRaises(ValueError):
                validate_client_events(payload(**values))
    def test_accepts_bounded_fields_and_minimal_lifecycle_event(self):
        sample = payload()
        sample['events'].append({'event': 'pageshow', 'at': '2026-11-01T12:34:56+00:00'})
        client, events = validate_client_events(sample)
        self.assertEqual(client, 'test_client_123')
        self.assertEqual(events, sample['events'])

    def test_rejects_unknown_unbounded_and_wrongly_typed_fields(self):
        cases = [{'body': 'secret'}, {'request': '/api/status?token=secret'},
                 {'event': 'arbitrary'}, {'stage': 'arbitrary'}, {'status': True},
                 {'status': 600}, {'online': 1}, {'active_requests': 101},
                 {'active_requests': 1.5}, {'duration_ms': float('nan')},
                 {'duration_ms': float('inf')}, {'duration_ms': -1},
                 {'duration_ms': 86_400_001}, {'duration_ms': 10**1000}, {'duration_ms': None},
                 {'status_age_ms': -1}, {'preview_age_ms': []},
                 {'name': 'n'*81}, {'message': 'm'*201}, {'message': 'line\nbreak'},
                 {'visibility': 'unknown'}, {'at': '2026-11-01'},
                 {'at': '2026-02-30T12:00:00Z'}, {'at': ['2026-11-01T12:00:00Z']}]
        for values in cases:
            with self.subTest(fields=tuple(values)):
                with self.assertRaises(ValueError):
                    validate_client_events(payload(**values))

    def test_rejects_invalid_envelopes(self):
        for sample in (None, [], {}, {'client_id': 'short', 'events': payload()['events']},
                       {'client_id': 'client_123', 'events': []},
                       {'client_id': 'client_123', 'events': payload()['events']*7},
                       {'client_id': 'client_123', 'events': [None]},
                       {**payload(), 'headers': {'X-CSRF-Token': 'secret'}}):
            with self.subTest(sample_type=type(sample).__name__):
                with self.assertRaises(ValueError):
                    validate_client_events(sample)

    def test_redacts_urls_and_credential_fields_in_message(self):
        for text in ('Failed https://example.test/path?token=private X-CSRF-Token=secret',
                     'Failed https://example.test/path Authorization: Bearer secret',
                     'Failed https://example.test/path {"csrf_token":"secret"}'):
            with self.subTest(message=text):
                _, events = validate_client_events(payload(message=text))
                self.assertNotIn('example.test', events[0]['message'])
                self.assertNotIn('secret', events[0]['message'])
                self.assertIn('[URL omitted]', events[0]['message'])


class DiagnosticStateTests(unittest.TestCase):
    def test_health_tracks_pending_status_and_logs_slow_components(self):
        now = [10.0]
        diagnostics = WebDiagnostics(clock=lambda: now[0])
        with self.assertLogs('web_diagnostics', level='WARNING') as logs:
            with diagnostics.status_request():
                def slow_capture():
                    now[0] += .75
                    return {'running': True}
                self.assertEqual(diagnostics.sample('capture', slow_capture), {'running': True})
                health = diagnostics.health()
                self.assertEqual(health['status_requests_in_flight'], 1)
                self.assertEqual(health['oldest_status_request_ms'], 750)
                now[0] += .5
        self.assertEqual(diagnostics.health()['status_requests_in_flight'], 0)
        self.assertEqual(len(logs.output), 2)
        self.assertIn('component capture', logs.output[0])
        self.assertIn('1250 ms', logs.output[1])

    def test_exception_clears_pending_status(self):
        diagnostics = WebDiagnostics()
        with self.assertRaisesRegex(RuntimeError, 'synthetic'):
            with diagnostics.status_request():
                raise RuntimeError('synthetic')
        self.assertEqual(diagnostics.health()['status_requests_in_flight'], 0)

    def test_rotates_only_one_backup_with_bounded_json_lines(self):
        with tempfile.TemporaryDirectory(prefix='garage-diagnostics-log-') as folder:
            diagnostics = WebDiagnostics(folder)
            with patch('web_diagnostics.MAX_LOG_BYTES', 2048):
                for _ in range(30):
                    diagnostics.record_events(payload(), '127.0.0.1', 'test-agent')
            paths = sorted(Path(folder).iterdir())
            self.assertEqual([p.name for p in paths], ['client-events.jsonl', 'client-events.jsonl.1'])
            for path in paths:
                self.assertLessEqual(path.stat().st_size, 2048)
                for line in path.read_text().splitlines():
                    record = json.loads(line)
                    self.assertEqual(record['instance_id'], diagnostics.instance_id)
                    self.assertEqual(record['client_address'], '127.0.0.1')
                    self.assertEqual(record['user_agent'], 'test-agent')

    def test_health_does_not_touch_storage_or_wait_for_event_lock(self):
        with tempfile.TemporaryDirectory(prefix='garage-diagnostics-health-') as folder:
            target = Path(folder)/'not-created'
            diagnostics = WebDiagnostics(target)
            with diagnostics._event_lock:
                self.assertTrue(diagnostics.health()['ok'])
            self.assertFalse(target.exists())

    def test_event_log_io_failure_does_not_break_client_recovery(self):
        with tempfile.TemporaryDirectory(prefix='garage-diagnostics-failure-') as folder:
            diagnostics = WebDiagnostics(folder)
            with patch.object(Path, 'mkdir', side_effect=OSError('synthetic disk full')), \
                    self.assertLogs('web_diagnostics', level='WARNING'):
                diagnostics.record_events(payload(), '127.0.0.1', 'test-agent')
            self.assertTrue(diagnostics.health()['ok'])


class DiagnosticHTTPTests(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory(prefix='garage-diagnostics-http-')
        self.camera = FakeCamera()
        self.manager = CaptureManager(self.camera, self.folder.name)
        self.server = CaptureServer(('127.0.0.1', 0), self.camera, self.manager, FakeSpeaker())
        self.thread = threading.Thread(target=self.server.serve_forever,
                                       kwargs={'poll_interval': .01}, daemon=True)
        self.thread.start()

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=2)
        self.manager.close()
        self.folder.cleanup()

    def request(self, path, body=None, headers=None):
        connection = http.client.HTTPConnection('127.0.0.1', self.server.server_port, timeout=3)
        request_headers = dict(headers or {})
        if body is not None:
            request_headers.setdefault('Content-Type', 'application/json')
            request_headers.setdefault('X-CSRF-Token', self.server.csrf_token)
        try:
            connection.request('GET' if body is None else 'POST', path,
                               None if body is None else json.dumps(body), request_headers)
            response = connection.getresponse()
            return response.status, json.loads(response.read())
        finally:
            connection.close()

    def test_health_responds_while_real_collector_lock_blocks_status(self):
        with concurrent.futures.ThreadPoolExecutor(max_workers=1) as pool:
            with self.manager._lock:
                pending = pool.submit(self.request, '/api/status')
                deadline = time.monotonic()+2
                while True:
                    code, health = self.request('/api/health')
                    if health['status_requests_in_flight'] == 1:
                        break
                    if time.monotonic() >= deadline:
                        self.fail('Status request did not enter the collector lock wait')
                    time.sleep(.01)
                self.assertEqual(code, 200)
                self.assertTrue(health['ok'])
                self.assertGreaterEqual(health['oldest_status_request_ms'], 0)
                self.assertFalse(pending.done())
            self.assertEqual(pending.result(timeout=3)[0], 200)
        self.assertEqual(self.request('/api/health')[1]['status_requests_in_flight'], 0)

    def test_client_events_do_not_sample_status_and_require_csrf_and_origin(self):
        with patch.object(self.server, 'status', side_effect=AssertionError('Must not sample status')):
            self.assertEqual(self.request('/api/client-events', payload()), (200, {'ok': True}))
            self.assertEqual(self.request('/api/client-events', payload(),
                                          {'X-CSRF-Token': ''})[0], 403)
            self.assertEqual(self.request('/api/client-events', payload(),
                                          {'Origin': 'http://foreign.test'})[0], 403)
        saved = (Path(self.folder.name)/'client-events.jsonl').read_text().splitlines()
        self.assertEqual(len(saved), 1)
        self.assertEqual(json.loads(saved[0])['request'], '/api/status')

    def test_invalid_event_is_not_saved_and_health_preserves_host_validation(self):
        self.assertEqual(self.request('/api/client-events', payload(body={'secret': 'data'}))[0], 400)
        self.assertFalse((Path(self.folder.name)/'client-events.jsonl').exists())
        self.assertEqual(self.request('/api/health', headers={'Host': 'foreign.test'})[0], 403)

    def test_native_health_and_bounded_read_trace_are_independent_of_collector(self):
        with self.manager._lock:
            connection = http.client.HTTPConnection('127.0.0.1', self.server.server_port, timeout=3)
            try:
                connection.request('GET', '/api/health.gif?read_id=page_fixture_123_a')
                response = connection.getresponse(); raw = response.read()
                self.assertEqual(response.status, 200)
                self.assertEqual(response.getheader('Cache-Control'), 'no-store')
                with Image.open(BytesIO(raw)) as image:
                    self.assertEqual(image.size, (1, 1)); image.verify()
            finally:
                connection.close()
            deadline = time.monotonic()+1
            while not self.server.web_diagnostics.read_diagnostics()['http_reads']:
                if time.monotonic() >= deadline:
                    self.fail('Native health request did not finish its trace.')
                time.sleep(.005)
            for i in range(300):
                self.server.web_diagnostics.record_read('page_fixture_123_'+str(i), '/api/health', '127.0.0.1', 200, 20, .001, True)
            code, report = self.request('/api/diagnostics')
            self.assertEqual(code, 200); self.assertEqual(len(report['http_reads']), 256)
            self.assertTrue(report['http_reads'][-1]['write_completed'])
            self.assertEqual(report['http_reads'][-1]['read_id'], 'page_fixture_123_299')
            self.assertNotIn('csrf_token', report)
            report['http_reads'][0]['code'] = 999
            self.assertNotEqual(self.server.web_diagnostics.read_diagnostics()['http_reads'][0]['code'], 999)
        self.assertEqual(self.request('/api/diagnostics', headers={'Host':'foreign.test'})[0], 403)

    def test_tagged_status_is_recorded_without_query_tokens_or_response_contents(self):
        self.assertEqual(self.request('/api/status?read_id=page_fixture_123_status&token=private')[0], 200)
        report = self.request('/api/diagnostics')[1]
        self.assertEqual(report['http_reads'][-1]['path'], '/api/status')
        self.assertTrue(report['http_reads'][-1]['write_completed'])
        self.assertNotIn('private', json.dumps(report))
        self.assertNotIn(self.server.csrf_token, json.dumps(report))


if __name__ == '__main__':
    unittest.main()
