from contextlib import closing
import hashlib
from pathlib import Path
import sqlite3
import tempfile
import threading
import time
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from detection_history import DetectionHistory, DetectionHistoryReader


class DetectionHistoryTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.path = Path(temporary.name) / 'detection-history.sqlite3'

    def start(self, **options):
        history = DetectionHistory(self.path, cleanup_interval=.03, min_free_bytes=0, **options)
        self.addCleanup(history.close)
        return history

    def wait_for(self, predicate):
        deadline = time.monotonic() + 4
        while not predicate():
            if time.monotonic() >= deadline:
                self.fail('History writer did not reach the expected state.')
            time.sleep(.01)

    def test_exact_status_and_image_persist_across_restart(self):
        reader = DetectionHistoryReader(self.path)
        self.assertEqual(reader.entries(), [])
        self.assertIsNone(reader.record(1))
        self.assertFalse(self.path.exists())

        history = self.start()
        jpeg = b'\xff\xd8original JPEG bytes\xff\xd9'
        status = {'state': 'open_blocked', 'model': {'model_id': 'fixture'}}
        captured_at = time.time() - .3
        self.assertTrue(history.offer(jpeg, status, captured_at=captured_at))
        status['model']['model_id'] = 'mutated'
        self.assertTrue(history.offer(None, {'state': 'unknown'}))
        self.assertTrue(history.close())

        missing, camera = reader.entries()
        self.assertEqual((missing['has_image'], missing['captured_at'], missing['image_sha256']),
                         (False, None, None))
        self.assertEqual(reader.record(missing['id']), (missing, None))
        self.assertEqual(reader.entries(before_id=missing['id']), [camera])
        self.assertIsNone(reader.record(missing['id'] + 1))
        self.assertEqual(camera['status']['model']['model_id'], 'fixture')
        self.assertGreater(camera['observed_at'], camera['captured_at'])
        self.assertEqual(camera['captured_at'], captured_at)
        self.assertEqual(camera['image_sha256'], hashlib.sha256(jpeg).hexdigest())
        self.assertEqual(reader.record(camera['id']), (camera, jpeg))

        restarted = self.start()
        self.assertTrue(restarted.offer(None, {'state': 'closed'}))
        self.assertTrue(restarted.close())
        self.assertEqual([r['id'] for r in reader.entries()], [missing['id'] + 1, missing['id'], camera['id']])

    def test_logical_bytes_and_metadata_row_budgets_evict_oldest(self):
        history = self.start(max_bytes=128, max_entries=3)
        jpeg = b'x' * 52
        for index in range(4):
            self.assertTrue(history.offer(jpeg, {'i': index}))
        self.wait_for(lambda: history.health()['written'] == 4)
        self.assertEqual([row['status']['i'] for row in history.entries()], [3, 2])
        self.assertEqual(history.health()['stored_bytes'], 118)
        self.assertEqual(history.health()['evicted'], 2)

        for index in range(4, 8):
            self.assertTrue(history.offer(None, {'i': index}))
        self.assertTrue(history.close())
        self.assertEqual([row['status']['i'] for row in history.entries()], [7, 6, 5])
        self.assertEqual(history.health()['stored_rows'], 3)

    def test_age_expiration_runs_while_idle_and_after_restart(self):
        now = [20000.]
        history = self.start(retention_seconds=10, clock=lambda: now[0])
        self.assertTrue(history.offer(b'old', {'i': 1}))
        self.wait_for(lambda: history.health()['stored_rows'] == 1)
        old = history.entries()[0]
        now[0] += 11
        self.assertIsNone(history.record(old['id']))
        self.wait_for(lambda: history.health()['expired'] == 1)
        self.assertEqual(history.health()['stored_bytes'], 0)
        self.assertTrue(history.offer(None, {'i': 2}))
        self.assertTrue(history.close())

        now[0] += 11
        restarted = self.start(retention_seconds=10, clock=lambda: now[0])
        self.wait_for(lambda: restarted.health()['expired'] == 1)
        self.assertEqual(restarted.entries(), [])
        self.assertEqual(restarted.health()['stored_rows'], 0)

    def test_offer_and_bounded_close_do_not_wait_for_the_writer(self):
        worker_entered = threading.Event()
        release_worker = threading.Event()
        original_update = DetectionHistory._update

        def stalled(history, *arguments):
            worker_entered.set()
            if not release_worker.wait(4):
                raise OSError('Temporary test stall.')
            return original_update(history, *arguments)

        with patch.object(DetectionHistory, '_update', stalled):
            history = self.start(queue_capacity=2)
            try:
                self.assertTrue(worker_entered.wait(2))
                self.assertTrue(history.offer(b'first', {'i': 1}))
                self.assertTrue(history.offer(b'second', {'i': 2}))
                self.assertFalse(history.offer(b'overflow', {'i': 3}))
                self.assertEqual(history.health()['queued'], 2)
                self.assertFalse(history.close(timeout=.01))
                self.assertFalse(history.offer(b'closed', {'i': 4}))
            finally:
                release_worker.set()
            self.assertTrue(history.close())
        self.assertEqual([row['status']['i'] for row in history.entries()], [2, 1])
        self.assertEqual(history.health()['dropped'], 2)

    def test_low_space_drops_writes_and_then_recovers(self):
        history = self.start()
        with patch('detection_history.shutil.disk_usage', return_value=SimpleNamespace(free=0)):
            self.assertTrue(history.offer(b'jpeg', {'state': 'open_clear'}))
            self.wait_for(lambda: history.health()['low_space_drops'] == 1)
            self.assertIn('disk space', history.health()['last_error'])
            self.assertEqual(history.entries(), [])
        self.assertTrue(history.offer(b'jpeg', {'state': 'open_clear'}))
        self.wait_for(lambda: history.health()['written'] == 1)
        self.assertIsNone(history.health()['last_error'])

    def test_disk_failure_is_reported_and_writer_retries(self):
        blocker = self.path.parent / 'blocked'
        blocker.write_text('Blocks creation of a directory.', encoding='utf-8')
        self.path = blocker / self.path.name
        history = self.start()
        self.assertTrue(history.offer(None, {'state': 'unknown'}))
        self.wait_for(lambda: history.health()['write_errors'] > 0)
        self.assertTrue(history.health()['writer_alive'])
        self.assertLessEqual(len(history.health()['last_error']), 256)
        blocker.unlink()
        self.wait_for(lambda: history.health()['written'] == 1)
        self.assertTrue(history.health()['ready'])
        self.assertIsNone(history.health()['last_error'])

    def test_failed_insert_rolls_back_its_eviction(self):
        history = self.start(max_entries=1)
        self.assertTrue(history.offer(b'original', {'i': 1}))
        self.assertTrue(history.close())
        reader = DetectionHistoryReader(self.path)
        original, = reader.entries()

        with closing(sqlite3.connect(self.path)) as connection:
            connection.execute(
                "CREATE TRIGGER reject_history BEFORE INSERT ON history "
                "BEGIN SELECT RAISE(ABORT, 'test insert failure'); END"
            )
        restarted = self.start(max_entries=1)
        self.assertTrue(restarted.offer(b'replacement', {'i': 2}))
        self.wait_for(lambda: restarted.health()['write_errors'] > 0)
        self.assertTrue(restarted.close())
        self.assertEqual(reader.entries(), [original])
        self.assertEqual(reader.record(original['id']), (original, b'original'))

    def test_rejects_invalid_input_and_page_limits(self):
        history = self.start()
        self.assertFalse(history.offer(b'', {}))
        self.assertFalse(history.offer(b'jpg', {'bad': float('nan')}))
        self.assertFalse(history.offer(None, {'large': 'x' * (32 * 1024)}))
        with self.assertRaises(ValueError):
            history.entries(limit=201)
        with self.assertRaises(ValueError):
            history.entries(before_id=-1)
        with self.assertRaises(ValueError):
            history.record(True)


if __name__ == '__main__':
    unittest.main()
