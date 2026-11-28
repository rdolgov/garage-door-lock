from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
import hashlib
import json
from pathlib import Path
import sqlite3
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

from desktop_review.catalog import Catalog
from desktop_review.spot_checks import SpotChecks
from desktop_review.test_catalog import Fixture, jpeg


class SpotCheckTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.fixture = Fixture(self.root)
        self.catalog = Catalog(self.root)
        self.manifest = self.fixture.first.parent.parent / 'manifest.json'
        self.rows = []
        self.calls = []
        self.states = ['open_clear', 'open_clear']
        self.allowed = True
        self.models = ['model-one', 'model-two']
        self.first = self.add_row(self.fixture.first, 'yard', 'open_clear')
        self.second = self.add_row(self.fixture.second, 'car', 'open_blocked')
        self.catalog.reindex()
        self.store = self.open_store()

    def open_store(self):
        return SpotChecks(self.catalog, models=self.models, reviewer=self.review, available=lambda: self.allowed)

    def review(self, path, model):
        self.calls.append((path.stem, model))
        state = self.states[self.models.index(model)]
        if isinstance(state, Exception):
            raise state
        return dict(model=model, state=state, reason='Observed in the selected photo.')

    def add_row(self, path, event, state):
        image_id = hashlib.sha256(path.read_bytes()).hexdigest()
        self.rows.append(dict(image_sha256=image_id, filename=path.name, collection_source='auto_open',
                              capture_context=dict(event_id=event, observed_state=state)))
        self.manifest.write_text(json.dumps({'items': self.rows}), encoding='utf-8')
        return image_id

    def new_image(self, number, event, state):
        path = self.fixture.first.with_name(f'20261128T1100{number:02d}_000001Z_00000001.jpg')
        path.write_bytes(jpeg((20 * number, 10, 200)))
        return self.add_row(path, event, state)

    def done(self, image_id):
        until = time.monotonic() + 3
        while time.monotonic() < until:
            item = next(c for c in self.store.status()['checks'] if c['id'] == image_id)
            if item['status'] in ('failed', 'complete'):
                return item
            time.sleep(0.01)
        self.fail('Worker did not finish the synthetic photo.')

    def tearDown(self):
        self.store.close()
        self.catalog.close()
        self.temp.cleanup()

    def test_requests_are_deduplicated_and_disagreement_can_be_dismissed(self):
        info = self.store.status()
        self.assertEqual({c['reported_state'] for c in info['candidates']}, {'open_clear', 'open_blocked'})
        self.assertEqual(self.calls, [])
        with ThreadPoolExecutor(max_workers=4) as pool:
            list(pool.map(self.store.request, [self.first] * 10))
        self.assertEqual(self.done(self.first)['verdict'], 'agree')
        self.assertEqual(self.calls, [(self.first, m) for m in self.models])
        self.states = ['open_clear', 'uncertain']
        self.store.request(self.second)
        self.assertEqual(self.done(self.second)['verdict'], 'review')
        self.assertTrue(self.store.dismiss(self.second)['dismissed'])
        self.store.close()
        self.store = self.open_store()
        self.assertTrue(self.store.request(self.second)['dismissed'])
        self.assertEqual(self.store.status()['candidates'], [])
        self.assertEqual(len(self.calls), 4)

    def test_persisted_partial_opinion_is_reused_on_explicit_retry(self):
        self.states[1] = RuntimeError('Provider unavailable.')
        self.store.request(self.first)
        failed = self.done(self.first)
        self.assertEqual(failed['status'], 'failed')
        self.assertEqual([o['model'] for o in failed['opinions']], self.models[:1])
        self.store.close()
        # Simulate a desktop interrupted after its first response was committed.
        with closing(sqlite3.connect(self.catalog.data_dir / 'spot-checks.sqlite3')) as db, db:
            db.execute("UPDATE checks SET status='running'")
        self.store = self.open_store()
        self.assertEqual(self.store.status()['checks'][0]['status'], 'failed')
        self.assertEqual(len(self.calls), 2)
        self.states[1] = 'open_clear'
        self.store.request(self.first)
        self.assertEqual(self.done(self.first)['verdict'], 'agree')
        self.assertEqual([m for _, m in self.calls], self.models + self.models[1:])

    def test_missing_or_conflicting_pi_state_is_not_taken_from_labels(self):
        # The fixture has a human-verifiable Closed label on the first photo.
        self.rows[0]['capture_context']['image_sha256'] = 'f' * 64
        self.manifest.write_text(json.dumps({'items': self.rows}))
        self.store.after_import()
        self.store.request(self.first)
        item = self.done(self.first)
        self.assertIsNone(item['reported_state'])
        self.assertEqual(item['verdict'], 'review')
        # A later import recovers the receipt. Its cached manual check still prevents a second send.
        self.store.set_sample_on_import(True)
        self.rows[0]['capture_context']['image_sha256'] = self.first
        self.manifest.write_text(json.dumps({'items': self.rows}))
        self.assertIsNone(self.store.after_import())
        self.assertNotIn(self.first, [c['id'] for c in self.store.status()['candidates']])
        self.assertEqual(len(self.calls), 2)
        with self.assertRaises(KeyError):
            self.store.request('f' * 64)
        self.allowed = False
        self.assertFalse(self.store.status()['available'])
        with self.assertRaisesRegex(ValueError, 'unavailable'):
            self.store.request(self.second)

    def test_sampling_is_watermarked_capped_balanced_and_idempotent(self):
        self.assertFalse(self.store.status()['sample_on_import'])
        self.store.set_sample_on_import(True)
        self.assertIsNone(self.store.after_import())
        self.new_image(3, 'yard', 'open_clear')  # Existing event state, even through a new hash.
        first = self.new_image(4, 'next', 'open_clear')
        self.catalog.reindex()
        with ThreadPoolExecutor(max_workers=3) as pool:
            choices = [r for r in pool.map(lambda _: self.store.after_import(), range(3)) if r]
        self.assertEqual([c['id'] for c in choices], [first])
        self.done(first)
        second = self.new_image(5, 'hatch', 'open_blocked')
        self.new_image(6, 'morning', 'open_clear')
        self.catalog.reindex()
        self.assertEqual(self.store.after_import()['id'], second)
        self.done(second)
        self.new_image(7, 'third', 'open_blocked')
        self.catalog.reindex()
        self.assertIsNone(self.store.after_import())
        self.store.close()
        self.store = self.open_store()
        self.assertTrue(self.store.status()['sample_on_import'])
        with patch('desktop_review.spot_checks.pacific_day', return_value='2027-01-02'):
            self.assertIsNone(self.store.after_import())  # No new imports since yesterday.
            self.new_image(8, 'later', 'open_clear')
            self.catalog.reindex()
            job = self.store.after_import()
            self.assertEqual(job['source'], 'import')
            self.done(job['id'])
        self.store.set_sample_on_import(False)
        self.new_image(9, 'newer', 'open_blocked')
        self.catalog.reindex()
        self.assertIsNone(self.store.after_import())
        self.assertEqual(len(self.calls), 6)

    def test_turning_off_sampling_stops_second_upload(self):
        entered, leave = threading.Event(), threading.Event()
        def slow(path, model):
            entered.set()
            leave.wait(timeout=2)
            return self.review(path, model)
        self.store._reviewer = slow
        self.store.set_sample_on_import(True)
        image_id = self.new_image(5, 'new', 'open_clear')
        self.catalog.reindex()
        self.store.after_import()
        self.assertTrue(entered.wait(timeout=2))
        # Another server must not seize the live request.
        other = self.open_store()
        try:
            self.assertEqual(other.status()['checks'][0]['status'], 'running')
        finally:
            other.close()
        self.store.set_sample_on_import(False)
        leave.set()
        self.assertEqual(self.done(image_id)['status'], 'failed')
        self.assertEqual(len(self.calls), 1)
        self.store.request(image_id)
        self.assertEqual(self.done(image_id)['status'], 'complete')
        self.assertEqual(len(self.calls), 2)


if __name__ == '__main__':
    unittest.main()
