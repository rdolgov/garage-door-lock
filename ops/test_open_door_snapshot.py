"""Loopback-only sampler tests: no Pi, speaker, model fitting or physical door."""
from copy import deepcopy
from datetime import datetime, timedelta, timezone
import hashlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import patch

from ops.open_door_snapshot import capture_open, STATE_NAME, LOG_NAME


class OpenDoorCaptureTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.root = Path(self.directory.name)
        (self.root / 'images').mkdir()
        self.stamp = datetime(2026, 11, 4, 18, 0, tzinfo=timezone.utc)
        self.calls = []
        self.next_id = 1
        self.api_failure = None
        self.bad_item = None
        self.capture_offset = 0
        self.set_state('open_clear')
        case = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def send(self, data, code=200):
                raw = json.dumps(data).encode()
                self.send_response(code)
                self.send_header('Content-Length', str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

            def do_GET(self):
                case.calls.append(('GET', self.path))
                case.assertEqual(self.path, '/api/status')
                if case.api_failure == 'status':
                    self.send({'error': 'status unavailable'}, 503)
                else:
                    self.send(case.status)

            def do_POST(self):
                case.calls.append(('POST', self.path))
                case.assertEqual(self.path, '/api/snapshot')
                case.assertEqual(self.headers.get('X-CSRF-Token'), 'fixture-token')
                case.assertEqual(self.headers.get('Origin'), case.origin)
                case.assertEqual(json.loads(self.rfile.read(int(self.headers['Content-Length']))), {})
                if case.api_failure == 'snapshot':
                    self.send({'error': 'Storage limit reached.'}, 500)
                    return
                captured = case.stamp + timedelta(seconds=case.capture_offset)
                name = captured.strftime('%Y%m%dT%H%M%S_%fZ') + '_1234abcd.jpg'
                (case.root / 'images' / name).write_bytes(b'original camera bytes')
                item = {'id': case.next_id, 'filename': name, 'captured_at': captured.isoformat()}
                case.next_id += 1
                if case.bad_item:
                    item.update(case.bad_item)
                self.send({'item': item})

        self.server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
        self.origin = f'http://127.0.0.1:{self.server.server_port}'
        self.worker = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.worker.start()

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.worker.join()
        self.directory.cleanup()

    def set_state(self, value, *, advance=0):
        self.stamp += timedelta(seconds=advance)
        self.status = {'csrf_token': 'fixture-token', 'camera': {
            'connected': True, 'error': None, 'rotation_degrees': 90,
            'width': 720, 'height': 1280, 'last_frame_at': self.stamp.isoformat()},
            'detection': {'operation_mode': 'detect', 'state': value,
                          'door_state': 'closed' if value == 'closed' else 'open',
                          'door_view_match': True, 'error': None,
                          'frame_age_seconds': 0, 'frame_timestamp': self.stamp.isoformat(),
                          'model': {'available': True, 'error': None, 'model_id': 'fixture-model',
                                    'input': {'rotation_degrees': 90, 'width': 720, 'height': 1280}}}}

    def capture(self):
        return capture_open(self.root, self.origin, now=self.stamp)

    def receipts(self):
        return [json.loads(line) for line in (self.root / LOG_NAME).read_text().splitlines()]

    def test_open_clear_and_blocked_are_saved_with_unreviewed_hashed_event_provenance(self):
        first = self.capture()
        self.assertTrue(first['saved'])
        self.set_state('open_blocked', advance=60)
        second = self.capture()
        self.assertTrue(second['saved'])
        rows = self.receipts()
        self.assertEqual(len(rows), 2)
        self.assertEqual(rows[0]['event_id'], rows[1]['event_id'])
        self.assertEqual([row['observed_state'] for row in rows], ['open_clear', 'open_blocked'])
        for row in rows:
            self.assertEqual(row['image_sha256'], hashlib.sha256((self.root / 'images' / row['filename']).read_bytes()).hexdigest())
            self.assertEqual(row['door_state'], 'unreviewed')
            self.assertEqual(row['clearance'], 'unreviewed')
            self.assertEqual(row['review_status'], 'unreviewed')
            self.assertEqual(row['observed_model_id'], 'fixture-model')
            self.assertEqual(row['reason'], 'auto-open')
            self.assertNotIn('csrf_token', row)
        self.assertEqual(self.calls, [('GET', '/api/status'), ('POST', '/api/snapshot')] * 2)

    def test_closed_unknown_stale_disconnected_wrong_rotation_and_model_are_skipped(self):
        valid = deepcopy(self.status)
        mutations = [
            ('closed', lambda s: s['detection'].update(state='closed', door_state='closed')),
            ('unknown', lambda s: s['detection'].update(state='unknown')),
            ('error-with-preserved-open', lambda s: s['detection'].update(error='Prediction uncertain.')),
            ('old-age', lambda s: s['detection'].update(frame_age_seconds=4)),
            ('NaN-age', lambda s: s['detection'].update(frame_age_seconds=float('nan'))),
            ('bool-age', lambda s: s['detection'].update(frame_age_seconds=True)),
            ('old-timestamp', lambda s: s['detection'].update(frame_timestamp=(self.stamp-timedelta(seconds=4)).isoformat())),
            ('future-timestamp', lambda s: s['detection'].update(frame_timestamp=(self.stamp+timedelta(seconds=1)).isoformat())),
            ('old-camera', lambda s: s['camera'].update(last_frame_at=(self.stamp-timedelta(seconds=4)).isoformat())),
            ('disconnected', lambda s: s['camera'].update(connected=False)),
            ('camera-error', lambda s: s['camera'].update(error='Disconnected')),
            ('rotation', lambda s: s['camera'].update(rotation_degrees=0)),
            ('input-mismatch', lambda s: s['detection']['model']['input'].update(width=1280)),
            ('model-error', lambda s: s['detection']['model'].update(error='Bad model')),
            ('no-model', lambda s: s['detection']['model'].update(available=False)),
            ('collect-mode', lambda s: s['detection'].update(operation_mode='collect')),
        ]
        for name, mutate in mutations:
            with self.subTest(name=name):
                self.status = deepcopy(valid)
                mutate(self.status)
                self.assertFalse(self.capture()['saved'])
        self.assertTrue(all(method == 'GET' for method, _ in self.calls))

    def test_cadence_survives_flicker_unknown_and_new_helper_invocations(self):
        first = self.capture()
        for value in ('open_blocked', 'unknown', 'open_clear'):
            self.set_state(value, advance=15)
            self.assertFalse(self.capture()['saved'])
        self.set_state('open_blocked', advance=15)
        # Each function call reloads durable state, just like a new timer process.
        second = self.capture()
        self.assertTrue(second['saved'])
        self.assertEqual(first['event_id'], second['event_id'])
        self.assertEqual(sum(method == 'POST' for method, _ in self.calls), 2)

    def test_only_thirty_seconds_confirmed_closed_ends_event_and_global_rate_remains(self):
        first = self.capture()
        self.set_state('closed', advance=5)
        self.capture()
        self.set_state('unknown', advance=15)
        self.capture()
        self.set_state('closed', advance=15)
        self.capture()
        self.set_state('closed', advance=15)
        self.assertEqual(self.capture()['event_id'], first['event_id'])
        self.set_state('closed', advance=15)
        self.assertIsNone(self.capture()['event_id'])
        self.set_state('open_clear', advance=1)
        second = self.capture()
        self.assertTrue(second['saved'])
        self.assertNotEqual(first['event_id'], second['event_id'])

    def test_api_errors_are_persisted_and_throttled_for_sixty_seconds(self):
        for failure in ('status', 'snapshot'):
            with self.subTest(failure=failure):
                (self.root / STATE_NAME).unlink(missing_ok=True)
                self.api_failure = failure
                failed = self.capture()
                self.assertFalse(failed['saved'])
                self.assertTrue(failed['error'])
                self.assertNotIn('fixture-token', json.dumps(failed))
                count = len(self.calls)
                self.set_state('open_clear', advance=59)
                self.assertFalse(self.capture()['saved'])
                self.assertEqual(len(self.calls), count)
                self.api_failure = None
                self.set_state('open_clear', advance=1)
                recovered = self.capture()
                self.assertTrue(recovered['saved'])
                self.assertIsNone(recovered['error'])

    def test_delayed_status_uses_receipt_time_and_success_cadence_uses_completion(self):
        started = self.stamp
        self.set_state('open_clear', advance=12)
        instants = iter([started, self.stamp, self.stamp + timedelta(seconds=2)])

        class Clock(datetime):
            @classmethod
            def now(cls, tz=None):
                return next(instants)

        with patch('ops.open_door_snapshot.datetime', Clock):
            result = capture_open(self.root, self.origin)
        self.assertTrue(result['saved'])
        self.assertEqual(result['last_receipt']['observed_at'], self.stamp.isoformat())
        self.assertEqual(result['next_capture_at'], (started + timedelta(seconds=74)).isoformat())
        self.set_state('open_clear', advance=61)
        self.assertFalse(self.capture()['saved'])
        self.set_state('open_clear', advance=1)
        self.assertTrue(self.capture()['saved'])

    def test_identical_camera_frame_and_duplicate_saved_id_are_not_recorded_again(self):
        first = self.capture()
        self.set_state('open_clear', advance=60)
        # This is rejected before POST even if a malformed report says age zero.
        self.status['detection']['frame_timestamp'] = first['last_capture_at']
        self.assertFalse(self.capture()['saved'])
        self.set_state('open_clear')
        self.bad_item = {'id': first['last_capture_frame_id']}
        duplicate = self.capture()
        self.assertFalse(duplicate['saved'])
        self.assertIn('already recorded frame ID', duplicate['error'])
        self.assertEqual(len(self.receipts()), 1)

    def test_unchanged_closed_polls_avoid_rewriting_durable_state(self):
        self.set_state('closed')
        self.capture()
        original = (self.root / STATE_NAME).read_bytes()
        self.set_state('closed', advance=15)
        with patch('ops.open_door_snapshot.os.replace') as replace:
            result = self.capture()
        self.assertFalse(result['saved'])
        replace.assert_not_called()
        self.assertEqual((self.root / STATE_NAME).read_bytes(), original)

    def test_provenance_log_rotates_with_one_bounded_backup(self):
        with patch('ops.open_door_snapshot.LOG_BYTES', 2500):
            for _ in range(10):
                self.assertTrue(self.capture()['saved'])
                self.set_state('open_clear', advance=60)
        files = list(self.root.glob('open-door-snapshots.jsonl*'))
        self.assertEqual(len(files), 2)
        self.assertTrue(all(path.stat().st_size <= 2500 for path in files))

    def test_snapshot_metadata_path_and_freshness_are_checked(self):
        for bad_item, offset in [({'filename': '../other.jpg'}, 0), ({'id': True}, 0), ({}, -4), ({}, 1)]:
            with self.subTest(bad_item=bad_item, offset=offset):
                (self.root / STATE_NAME).unlink(missing_ok=True)
                self.bad_item, self.capture_offset = bad_item, offset
                result = self.capture()
                self.assertFalse(result['saved'])
                self.assertTrue(result['error'])
        self.assertFalse((self.root / LOG_NAME).exists())

    def test_invalid_loopback_and_corrupt_state_do_not_issue_capture(self):
        for url in ('https://localhost:8080', 'http://192.168.1.47:8080',
                    'http://user:secret@localhost:8080', 'http://localhost:8080/other'):
            with self.subTest(url=url), self.assertRaises(ValueError):
                capture_open(self.root, url, now=self.stamp)
        (self.root / STATE_NAME).write_text('{bad')
        recovered = self.capture()
        self.assertFalse(recovered['saved'])
        self.assertIn('corrupt', recovered['error'])
        self.assertEqual(len(list(self.root.glob(STATE_NAME + '.corrupt-*'))), 1)
        self.assertEqual(self.calls, [])
        self.assertFalse(self.capture()['saved'])
        self.assertEqual(self.calls, [])
        self.set_state('open_clear', advance=60)
        self.assertTrue(self.capture()['saved'])


if __name__ == '__main__':
    unittest.main()
