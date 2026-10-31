"""Image geometry, persisted orientation and shared preview/capture checks."""
from io import BytesIO
import json
from pathlib import Path
import sqlite3
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import patch
from zipfile import ZipFile

from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_service as service_tests
import orientation
from collector import CaptureManager, validate_settings
from orientation import OrientedCamera

COLORS = ((240, 20, 20), (20, 240, 20), (20, 20, 240), (240, 240, 20))


def quadrants(width=128, height=72):
    image = Image.new('RGB', (width, height))
    for box, color in zip(((0, 0, width//2, height//2), (width//2, 0, width, height//2),
                           (0, height//2, width//2, height), (width//2, height//2, width, height)), COLORS):
        image.paste(color, box)
    output = BytesIO()
    image.save(output, format='JPEG', quality=95)
    return output.getvalue()


def assert_corners(test, jpeg, order, size):
    with Image.open(BytesIO(jpeg)) as image:
        test.assertEqual(image.size, size)
        positions = ((image.width//4, image.height//4), (3*image.width//4, image.height//4),
                     (image.width//4, 3*image.height//4), (3*image.width//4, 3*image.height//4))
        for position, index in zip(positions, order):
            pixel = image.getpixel(position)
            test.assertLessEqual(max(abs(a-b) for a, b in zip(pixel, COLORS[index])), 20)


class ImageOrientationTests(unittest.TestCase):
    def setUp(self):
        self.raw = service_tests.FakeCamera()
        self.raw._frame = quadrants(), time.time()
        self.camera = OrientedCamera(self.raw)

    def test_zero_rotation_preserves_exact_camera_bytes(self):
        self.assertIs(self.camera.latest()[0], self.raw.latest()[0])
        self.assertEqual((self.camera.status()['width'], self.camera.status()['height']), (128, 72))

    def test_clockwise_quarter_turns_preserve_every_corner_without_cropping(self):
        for angle, order, size in [(90, (2, 0, 3, 1), (72, 128)),
                                   (180, (3, 2, 1, 0), (128, 72)),
                                   (270, (1, 3, 0, 2), (72, 128))]:
            with self.subTest(angle=angle):
                self.camera.set_rotation(angle)
                assert_corners(self, self.camera.latest()[0], order, size)
                status = self.camera.status()
                self.assertEqual((status['width'], status['height']), size)
                self.assertEqual((status['source_width'], status['source_height']), (128, 72))
                self.assertEqual(status['rotation_degrees'], angle)

    def test_rotation_is_cached_per_source_frame_and_invalidated_on_change(self):
        self.camera.set_rotation(90)
        with patch.object(orientation.Image, 'open', wraps=Image.open) as opened:
            first = self.camera.latest()[0]
            self.assertIs(self.camera.latest()[0], first)
            self.assertEqual(opened.call_count, 1)
            self.camera.set_rotation(270)
            second = self.camera.latest()[0]
            self.assertNotEqual(second, first)
            self.assertEqual(opened.call_count, 2)
            self.raw._frame = self.raw._frame[0], self.raw._frame[1]+.1
            self.camera.latest()
            self.assertEqual(opened.call_count, 3)
        self.camera.set_rotation(0)
        self.assertIs(self.camera.latest()[0], self.raw.latest()[0])

    def test_disconnection_cannot_serve_cached_rotated_frame(self):
        self.camera.set_rotation(90)
        self.assertTrue(self.camera.latest()[0])
        self.raw.disconnect()
        self.assertIsNone(self.camera.latest()[0])
        self.assertFalse(self.camera.status()['connected'])

    def test_rotation_settings_require_exact_supported_integers(self):
        for bad in (True, False, 90.0, '90', None, -90, 45, 360, [], {}):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                validate_settings({'rotation_degrees': bad})
        for angle in (0, 90, 180, 270):
            self.assertEqual(validate_settings({'rotation_degrees': angle})['rotation_degrees'], angle)


class OrientationHTTPTests(unittest.TestCase):
    setUp = service_tests.CaptureHTTPTests.setUp
    tearDown = service_tests.CaptureHTTPTests.tearDown
    _start_server = service_tests.CaptureHTTPTests._start_server
    _stop_server = service_tests.CaptureHTTPTests._stop_server
    request = service_tests.CaptureHTTPTests.request
    snapshot = service_tests.CaptureHTTPTests.snapshot
    wait_for_count = service_tests.CaptureHTTPTests.wait_for_count

    def test_preview_save_thumbnail_metadata_and_export_share_portrait_image(self):
        self.camera._frame = quadrants(1280, 720), time.time()
        code, _, _ = self.request('/api/settings', 'POST', {'rotation_degrees': 90})
        self.assertEqual(code, 200)
        code, preview, _ = self.request('/preview.jpg')
        self.assertEqual(code, 200)
        assert_corners(self, preview, (2, 0, 3, 1), (720, 1280))
        item = self.snapshot()
        self.assertEqual((item['width'], item['height'], item['rotation_degrees']), (720, 1280, 90))
        self.assertEqual((item['source_width'], item['source_height']), (1280, 720))
        _, saved, _ = self.request(item['url'])
        self.assertEqual(saved, preview)
        _, thumbnail, _ = self.request(item['thumbnail_url'])
        assert_corners(self, thumbnail, (2, 0, 3, 1), (180, 320))
        _, status, _ = self.request('/api/status')
        self.assertEqual((status['camera']['width'], status['camera']['height']), (720, 1280))
        _, exported, _ = self.request('/api/export.zip')
        with ZipFile(BytesIO(exported)) as bundle:
            rows = [json.loads(line) for line in bundle.read('manifest.jsonl').splitlines()]
            self.assertEqual(rows[0]['rotation_degrees'], 90)
            self.assertEqual((rows[0]['width'], rows[0]['height']), (720, 1280))
            self.assertEqual((rows[0]['source_width'], rows[0]['source_height']), (1280, 720))
            image = next(name for name in bundle.namelist() if name.endswith(item['filename']))
            self.assertEqual(bundle.read(image), preview)

    def test_orientation_persists_and_existing_landscape_capture_is_unchanged(self):
        original = self.snapshot()
        original_bytes = self.request(original['url'])[1]
        self.request('/api/settings', 'POST', {'rotation_degrees': 270})
        self._stop_server()
        self._start_server()
        self.assertEqual(self.manager.status()['settings']['rotation_degrees'], 270)
        self.assertEqual(self.server.camera.status()['rotation_degrees'], 270)
        self.assertEqual(self.request(original['url'])[1], original_bytes)
        rows = self.manager.list_frames()['items']
        self.assertEqual(rows[0]['rotation_degrees'], 0)
        self.assertEqual((rows[0]['width'], rows[0]['height']), (128, 72))
        item = self.snapshot()
        self.assertEqual((item['width'], item['height'], item['rotation_degrees']), (72, 128, 270))

    def test_http_rejects_bad_rotation_without_changing_saved_settings(self):
        for bad in (True, 90.0, '90', 45, 360, -90, None):
            with self.subTest(bad=bad):
                code, _, _ = self.request('/api/settings', 'POST', {'rotation_degrees': bad})
                self.assertEqual(code, 400)
                self.assertEqual(self.manager.status()['settings']['rotation_degrees'], 0)

    def test_rotation_change_discards_inflight_old_orientation_analysis(self):
        entered, release = threading.Event(), threading.Event()
        old_analyze = self.manager._motion_frame

        def delayed(jpeg):
            if not entered.is_set():
                entered.set()
                release.wait(3)
            return old_analyze(jpeg)

        self.camera._frame = quadrants(), time.time()
        with patch.object(self.manager, '_motion_frame', side_effect=delayed):
            self.request('/api/start', 'POST', {'rotation_degrees': 90})
            self.assertTrue(entered.wait(2))
            self.request('/api/settings', 'POST', {'rotation_degrees': 270})
            release.set()
            self.wait_for_count(1)
            self.request('/api/stop', 'POST')
        rows = self.manager.list_frames()['items']
        self.assertEqual(len(rows), 1)
        self.assertEqual((rows[0]['rotation_degrees'], rows[0]['reason']), (270, 'baseline'))
        assert_corners(self, self.request(rows[0]['url'])[1], (1, 3, 0, 2), (72, 128))
        self.assertEqual(self.manager._previous.shape, (160, 90))

    def test_corrupt_source_frame_is_skipped_and_collection_recovers(self):
        self.camera._frame = b'\xff\xd8not-a-decodable-jpeg\xff\xd9', time.time()
        self.request('/api/start', 'POST', {'rotation_degrees': 90})
        code, _, _ = self.request('/preview.jpg')
        self.assertEqual(code, 503)
        time.sleep(.2)
        self.assertTrue(self.manager._thread.is_alive())
        self.assertTrue(self.manager.status()['capture']['running'])
        self.assertIsNone(self.manager.status()['capture']['error'])
        self.assertFalse(self.server.camera.status()['connected'])
        self.camera._frame = quadrants(), time.time()
        self.wait_for_count(1)
        self.request('/api/stop', 'POST')
        row = self.manager.list_frames()['items'][0]
        self.assertEqual((row['rotation_degrees'], row['reason']), (90, 'baseline'))
        self.assertTrue(self.server.camera.status()['connected'])
        assert_corners(self, self.request(row['url'])[1], (2, 0, 3, 1), (72, 128))


class LegacyMetadataTests(unittest.TestCase):
    def test_existing_database_without_rotation_column_is_migrated(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'capture.sqlite3'
            connection = sqlite3.connect(path)
            connection.executescript('''CREATE TABLE frames (
                id INTEGER PRIMARY KEY AUTOINCREMENT, filename TEXT NOT NULL UNIQUE,
                captured_at TEXT NOT NULL, reason TEXT NOT NULL, motion_score REAL,
                bytes INTEGER NOT NULL, total_bytes INTEGER NOT NULL,
                width INTEGER NOT NULL, height INTEGER NOT NULL, session_id TEXT NOT NULL);
                INSERT INTO frames VALUES (1,'old.jpg','2026-01-01T00:00:00Z','manual',NULL,1,1,128,72,'old');''')
            connection.close()
            manager = CaptureManager(service_tests.FakeCamera(), folder)
            try:
                row = manager.list_frames()['items'][0]
                self.assertEqual((row['width'], row['height'], row['rotation_degrees']), (128, 72, 0))
                self.assertEqual(manager.status()['settings']['rotation_degrees'], 0)
            finally:
                manager.close()


if __name__ == '__main__':
    unittest.main()
