"""Real JPEG preview encoding with synthetic images and local HTTP only."""
import concurrent.futures
import http.client
from io import BytesIO
from pathlib import Path
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch

from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parent))
from collector import CaptureManager
from preview import PreviewCache
from server import CaptureServer
from test_service import FakeCamera


def jpeg(size):
    output = BytesIO()
    Image.new('RGB', size, (30, 80, 140)).save(output, format='JPEG', quality=95)
    return output.getvalue()


class PreviewTests(unittest.TestCase):
    def test_portrait_landscape_and_small_images_keep_all_pixels_and_aspect(self):
        for size, expected in (((720, 1280), (480, 854)), ((1280, 720), (854, 480)),
                               ((320, 240), (320, 240))):
            with self.subTest(size=size):
                small = PreviewCache().get(jpeg(size), 1.0)
                with Image.open(BytesIO(small)) as image:
                    self.assertEqual(image.format, 'JPEG')
                    self.assertEqual(image.size, expected)

    def test_same_frame_is_encoded_once_even_with_concurrent_clients(self):
        source = jpeg((720, 1280))
        cache = PreviewCache()
        with patch('preview.Image.open', wraps=Image.open) as encoder:
            with concurrent.futures.ThreadPoolExecutor(max_workers=8) as pool:
                results = list(pool.map(lambda _: cache.get(source, 10.0), range(8)))
            self.assertTrue(all(result is results[0] for result in results))
            self.assertEqual(encoder.call_count, 1)
            cache.get(source, 11.0)
            self.assertEqual(encoder.call_count, 2)

    def test_invalid_and_oversized_jpegs_are_rejected_before_decode(self):
        cache = PreviewCache()
        self.assertIsNone(cache.get(b'not JPEG', 1.0))
        source = jpeg((4000, 2001))
        with patch('preview.Image.Image.load', side_effect=AssertionError('Oversized image must not decode')):
            self.assertIsNone(cache.get(source, 2.0))
        self.assertIsNotNone(cache.get(jpeg((128, 72)), 3.0))

    def test_http_small_preview_leaves_original_bytes_and_dimensions_unchanged(self):
        with tempfile.TemporaryDirectory(prefix='garage-small-preview-') as folder:
            camera = FakeCamera()
            full = jpeg((720, 1280))
            camera._frame = full, 1.0e10  # A synthetic fresh frame; no hardware involved.
            manager = CaptureManager(camera, folder)
            server = CaptureServer(('127.0.0.1', 0), camera, manager)
            thread = threading.Thread(target=server.serve_forever,
                                      kwargs={'poll_interval': .01}, daemon=True)
            thread.start()
            def request(path):
                connection = http.client.HTTPConnection('127.0.0.1', server.server_port, timeout=3)
                try:
                    connection.request('GET', path)
                    response = connection.getresponse()
                    return response.status, response.read(), response.getheader('Content-Type')
                finally:
                    connection.close()
            try:
                code, data, kind = request('/preview-small.jpg')
                self.assertEqual((code, kind), (200, 'image/jpeg'))
                with Image.open(BytesIO(data)) as image:
                    self.assertEqual(image.size, (480, 854))
                self.assertEqual(request('/preview.jpg')[1], full)
                camera.disconnect()
                self.assertEqual(request('/preview-small.jpg')[0], 503)
            finally:
                server.shutdown()
                server.server_close()
                thread.join(timeout=2)
                manager.close()


if __name__ == '__main__':
    unittest.main()
