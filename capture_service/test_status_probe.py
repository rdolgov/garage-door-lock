"""Bounded status HTTP sampling with real locks and controlled slow callbacks."""
from concurrent.futures import ThreadPoolExecutor
import http.client
import json
from pathlib import Path
import tempfile
import threading
import time
import unittest

from collector import CaptureManager
from server import CaptureServer
from status_probe import StatusProbe, StatusPending
from test_service import FakeAnnouncer, FakeCamera, FakeSpeaker


class StatusProbeTests(unittest.TestCase):
    def test_new_reads_never_reuse_a_completed_sample(self):
        calls = []
        probe = StatusProbe(lambda: calls.append(1) or {'call': len(calls)})
        self.assertEqual(probe.read(), {'call': 1})
        self.assertEqual(probe.read(), {'call': 2})
        probe.close()

    def test_many_timeouts_join_only_one_daemon_callback_then_recover(self):
        entered, release = threading.Event(), threading.Event()
        calls = []
        def callback():
            calls.append(threading.current_thread().daemon)
            entered.set()
            release.wait(2)
            return {'call': len(calls)}
        probe = StatusProbe(callback, timeout=.06)
        def read():
            with self.assertRaises(StatusPending):
                probe.read()
        try:
            with ThreadPoolExecutor(max_workers=12) as pool:
                futures = [pool.submit(read) for _ in range(12)]
                self.assertTrue(entered.wait(.5))
                for future in futures:
                    future.result(timeout=1)
            self.assertEqual(calls, [True])
            release.set()
            self.assertTrue(probe._sample.done.wait(.5))
            self.assertEqual(probe.read(), {'call': 2})
        finally:
            release.set(); probe.close()

    def test_just_completed_old_sample_is_rejected_not_freshened(self):
        count = [0]
        def callback():
            count[0] += 1
            if count[0] == 1:
                time.sleep(.09)
            return {'can_close': True, 'call': count[0]}
        probe = StatusProbe(callback, timeout=.5, max_sample_age=.03)
        try:
            with self.assertRaisesRegex(StatusPending, 'too old'):
                probe.read()
            self.assertEqual(probe.read(), {'can_close': True, 'call': 2})
        finally:
            probe.close()

    def test_invalidated_pre_control_result_never_reaches_later_reader(self):
        entered, release = threading.Event(), threading.Event()
        state = [0]
        def callback():
            value = state[0]
            entered.set(); release.wait(2)
            return {'value': value}
        probe = StatusProbe(callback, timeout=.5)
        try:
            with ThreadPoolExecutor(max_workers=2) as pool:
                first = pool.submit(probe.read)
                self.assertTrue(entered.wait(.5))
                state[0] = 1
                probe.invalidate()
                later = pool.submit(probe.read)
                release.set()
                for result in (first, later):
                    try:
                        self.assertEqual(result.result(timeout=1), {'value': 1})
                    except StatusPending:
                        pass
                self.assertEqual(probe.read(), {'value': 1})
        finally:
            release.set(); probe.close()

    def test_failed_callback_is_not_cached_and_close_does_not_join(self):
        count = [0]
        def callback():
            count[0] += 1
            if count[0] == 1:
                raise ValueError('fixture')
            return {'ok': True}
        probe = StatusProbe(callback)
        with self.assertRaisesRegex(ValueError, 'fixture'):
            probe.read()
        self.assertEqual(probe.read(), {'ok': True})
        probe.close()
        with self.assertRaises(StatusPending):
            probe.read()
        release = threading.Event()
        blocked = StatusProbe(lambda: release.wait(2), timeout=.03)
        try:
            with self.assertRaises(StatusPending):
                blocked.read()
            started = time.monotonic(); blocked.close()
            self.assertLess(time.monotonic()-started, .1)
        finally:
            release.set()

    def test_invalidation_retries_a_fresh_result_inside_the_original_deadline(self):
        entered, release = threading.Event(), threading.Event()
        values, calls = [0], []
        def callback():
            value = values[0]
            calls.append(value)
            if len(calls) == 1:
                entered.set(); release.wait(1)
            return {'value': value}
        probe = StatusProbe(callback, timeout=.5)
        try:
            with ThreadPoolExecutor(max_workers=1) as pool:
                result = pool.submit(probe.read)
                self.assertTrue(entered.wait(.5))
                values[0] = 1
                probe.invalidate()
                release.set()
                self.assertEqual(result.result(timeout=1), {'value': 1})
            self.assertEqual(calls, [0, 1])
        finally:
            release.set(); probe.close()

    def test_retry_uses_remaining_budget_and_never_overlaps_callbacks(self):
        entered, release = threading.Event(), threading.Event()
        active, maximum, calls = [0], [0], []
        def callback():
            active[0] += 1
            maximum[0] = max(maximum[0], active[0])
            calls.append(1)
            try:
                if len(calls) == 1:
                    entered.set(); release.wait(1)
                else:
                    time.sleep(.15)
                return {'value': len(calls)}
            finally:
                active[0] -= 1
        probe = StatusProbe(callback, timeout=.15)
        try:
            with ThreadPoolExecutor(max_workers=1) as pool:
                started = time.monotonic()
                result = pool.submit(probe.read)
                self.assertTrue(entered.wait(.5))
                time.sleep(.08)
                probe.invalidate(); release.set()
                with self.assertRaises(StatusPending):
                    result.result(timeout=.5)
                elapsed = time.monotonic()-started
            self.assertLess(elapsed, .23)
            self.assertGreaterEqual(elapsed, .13)
            self.assertEqual(len(calls), 2)
            self.assertEqual(maximum[0], 1)
        finally:
            release.set(); probe.close()
            if probe._sample is not None:
                probe._sample.done.wait(.5)

    def test_continual_invalidation_allows_only_one_replacement_per_read(self):
        calls, active, maximum = [], [0], [0]
        def callback():
            active[0] += 1
            maximum[0] = max(maximum[0], active[0])
            try:
                calls.append(1)
                probe.invalidate()
                return {'obsolete': True}
            finally:
                active[0] -= 1
        probe = StatusProbe(callback, timeout=.5)
        try:
            started = time.monotonic()
            with self.assertRaisesRegex(StatusPending, 'invalidated'):
                probe.read()
            self.assertLess(time.monotonic()-started, .3)
            self.assertEqual(len(calls), 2)
            self.assertEqual(maximum[0], 1)
        finally:
            probe.close()


class StatusProbeHTTPTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory(prefix='garage-status-probe-')
        self.camera = FakeCamera()
        self.manager = CaptureManager(self.camera, self.directory.name)
        self.announcer = FakeAnnouncer()
        self.server = CaptureServer(('127.0.0.1', 0), self.camera, self.manager,
                                    FakeSpeaker(), self.announcer)
        self.server.status_probe.timeout = .12
        self.thread = threading.Thread(target=self.server.serve_forever,
                                       kwargs={'poll_interval': .01}, daemon=True)
        self.thread.start()
        self.release = None

    def tearDown(self):
        if self.release is not None:
            self.release.set()
        self.server.shutdown(); self.server.server_close(); self.thread.join(timeout=1)
        if self.server.status_probe._sample is not None:
            self.server.status_probe._sample.done.wait(.5)
        self.manager.close(); self.directory.cleanup()

    def request(self, path, body=None):
        connection = http.client.HTTPConnection('127.0.0.1', self.server.server_port, timeout=2)
        headers = {}
        if body is not None:
            headers = {'Content-Type': 'application/json', 'X-CSRF-Token': self.server.csrf_token}
        try:
            connection.request('GET' if body is None else 'POST', path,
                               None if body is None else json.dumps(body), headers)
            response = connection.getresponse()
            return response.status, json.loads(response.read())
        finally:
            connection.close()

    def test_real_collector_lock_leaves_health_responsive_and_status_bounded(self):
        with self.manager._lock:
            started = time.monotonic()
            code, body = self.request('/api/status')
            self.assertEqual(code, 503)
            self.assertLess(time.monotonic()-started, .8)
            self.assertTrue(body['status_pending'])
            self.assertIn('Pi is online', body['error'])
            started = time.monotonic()
            code, health = self.request('/api/health')
            self.assertEqual(code, 200)
            self.assertTrue(health['ok'])
            self.assertEqual(health['status_requests_in_flight'], 1)
            self.assertLess(time.monotonic()-started, .3)
            for _ in range(3):
                self.assertEqual(self.request('/api/status')[0], 503)
            self.assertEqual(self.request('/api/health')[1]['status_requests_in_flight'], 1)
        self.assertTrue(self.server.status_probe._sample.done.wait(.5))
        code, body = self.request('/api/status')
        self.assertEqual(code, 200)
        self.assertIn('capture', body)

    def blocked_sampler(self):
        entered, self.release = threading.Event(), threading.Event()
        calls = []
        def callback():
            value = self.announcer.enabled
            calls.append(value)
            entered.set(); self.release.wait(2)
            return {'announcements': {'enabled': value}}
        self.server.status = callback
        self.assertEqual(self.request('/api/status')[0], 503)
        self.assertTrue(entered.is_set())
        return calls

    def test_successful_post_returns_pending_ack_and_discards_old_status(self):
        calls = self.blocked_sampler()
        code, body = self.request('/api/audio/settings', {'enabled': False})
        self.assertEqual(code, 200)
        self.assertEqual(body, {'ok': True, 'status_pending': True})
        self.assertFalse(self.announcer.enabled)
        self.assertEqual(calls, [True])
        self.release.set()
        self.assertTrue(self.server.status_probe._sample.done.wait(.5))
        code, body = self.request('/api/status')
        self.assertEqual(code, 200)
        self.assertFalse(body['announcements']['enabled'])
        self.assertEqual(calls, [True, False])

    def test_snapshot_keeps_saved_item_when_status_is_pending(self):
        self.blocked_sampler()
        code, body = self.request('/api/snapshot', {})
        self.assertEqual(code, 200)
        self.assertTrue(body['ok'])
        self.assertTrue(body['status_pending'])
        self.assertIn('filename', body['item'])
        self.assertTrue(self.manager.resolve_frame(body['item']['filename']).is_file())

    def test_completed_stale_clear_sample_gets_503_then_next_fresh_sample_recovers(self):
        calls = []
        def callback():
            calls.append(1)
            if len(calls) == 1:
                time.sleep(.16)
            return {'detection': {'state': 'open_clear', 'can_close': True}}
        self.server.status = callback
        self.server.status_probe.timeout = .5
        self.server.status_probe.max_sample_age = .1
        code, body = self.request('/api/status')
        self.assertEqual(code, 503)
        self.assertTrue(body['status_pending'])
        self.assertNotIn('detection', body)
        code, body = self.request('/api/status')
        self.assertEqual(code, 200)
        self.assertTrue(body['detection']['can_close'])
        self.assertEqual(len(calls), 2)


if __name__ == '__main__':
    unittest.main()
