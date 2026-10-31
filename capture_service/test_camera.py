"""Exercise the real V4L2 capture loop with fake OS/ioctl/clock boundaries.

No video devices are opened, no real timeouts are slept, and no files are written.
"""
import errno
from pathlib import Path
import stat
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import camera


class FakeClock:
    def __init__(self):
        self.now, self.wall_calls = 0.0, 0

    def monotonic(self):
        return self.now

    def wall(self):
        self.wall_calls += 1
        return 1_700_000_000+self.now


class FakeStop:
    def __init__(self, clock, stop_at=None):
        self.clock, self.stop_at = clock, stop_at
        self.waits = []

    def is_set(self):
        return self.stop_at is not None and self.clock.now >= self.stop_at

    def wait(self, duration):
        self.waits.append(duration)
        self.clock.now += duration
        return self.is_set()


class FakeMapping:
    def __init__(self):
        self.data, self.closed = b'', False

    def __len__(self):
        return 64

    def __getitem__(self, item):
        return self.data[item]

    def close(self):
        self.closed = True


class V4L2Harness:
    def __init__(self, scenario):
        self.scenario = scenario
        self.clock = FakeClock()
        self.stop = FakeStop(self.clock, 20 if scenario == 'valid' else None)
        self.stream = camera.CameraStream(fps=3)
        self.stream._stop = self.stop
        self.maps, self.calls = [], []
        self.dequeue_calls = self.ready_calls = self.queue_calls = 0

    def mapping(self, *args, **kwargs):
        mapping = FakeMapping()
        self.maps.append(mapping)
        return mapping

    def select(self, readable, writable, exceptional, timeout):
        self.ready_calls += 1
        if self.ready_calls > 1000:
            raise AssertionError('Capture did not respect its liveness deadline')
        if self.scenario == 'no-data':
            self.clock.now += timeout
            return [], [], []
        # The kernel can keep reporting readiness, including on faulty streams.
        self.clock.now += .1
        return readable, [], []

    def ioctl(self, fd, operation, value):
        self.calls.append((operation, getattr(value, 'count', None)))
        if operation == camera.QUERYCAP:
            value.driver[:8] = b'uvcvideo'
            value.card[:10] = b'Fake NexiG'
            value.capabilities, value.device_caps = 0x80000000, 0x04000001
        elif operation == camera.G_FMT:
            value.fmt.pix.width, value.fmt.pix.height = 640, 480
            value.fmt.pix.pixelformat = camera.MJPG
        elif operation == camera.REQBUFS and value.count:
            value.count = 2
        elif operation == camera.QUERYBUF:
            value.length, value.m.offset = 64, value.index*4096
        elif operation == camera.QBUF:
            self.queue_calls += 1
        elif operation == camera.DQBUF:
            self.dequeue_calls += 1
            if self.scenario == 'eagain':
                raise BlockingIOError(errno.EAGAIN, 'Not ready despite select')
            value.index = (self.dequeue_calls-1) % len(self.maps)
            if self.scenario == 'invalid':
                data = b'not-a-jpeg'
            elif self.scenario == 'error-buffer':
                data = b'\xff\xd8example\xff\xd9'
                value.flags = 0x40
            else:
                data = b'\xff\xd8'+self.dequeue_calls.to_bytes(4, 'big')+b'\xff\xd9'
            value.bytesused = len(data)
            self.maps[value.index].data = data
        return value

    def run(self):
        # Platform constants absent on Windows are fake boundaries, not devices.
        with patch.object(camera.sys, 'platform', 'linux'), \
             patch.object(camera.platform, 'machine', return_value='aarch64'), \
             patch.object(camera.os, 'O_NONBLOCK', 0, create=True), \
             patch.object(camera.os, 'O_CLOEXEC', 0, create=True), \
             patch.object(camera.os, 'open', return_value=101) as opened, \
             patch.object(camera.os, 'fstat', return_value=SimpleNamespace(st_mode=stat.S_IFCHR)), \
             patch.object(camera.os, 'close') as closed, \
             patch.object(camera.mmap, 'MAP_SHARED', 1, create=True), \
             patch.object(camera.mmap, 'PROT_READ', 1, create=True), \
             patch.object(camera.mmap, 'PROT_WRITE', 2, create=True), \
             patch.object(camera.mmap, 'mmap', side_effect=self.mapping), \
             patch.object(camera.select, 'select', side_effect=self.select), \
             patch.object(camera.time, 'monotonic', side_effect=self.clock.monotonic), \
             patch.object(camera.time, 'time', side_effect=self.clock.wall), \
             patch.object(camera, '_ioctl', side_effect=self.ioctl):
            try:
                self.stream._capture()
            finally:
                opened.assert_called_once()
                closed.assert_called_once_with(101)

    def assert_cleaned_up(self, test):
        test.assertEqual(len(self.maps), 2)
        test.assertTrue(all(mapping.closed for mapping in self.maps))
        test.assertIn((camera.STREAMOFF, None), self.calls)
        test.assertIn((camera.REQBUFS, 0), self.calls)
        test.assertEqual(sum(operation == camera.S_FMT for operation, _ in self.calls), 2)
        # All successful dequeues return to the queue, including bad frames.
        successful = 0 if self.scenario == 'eagain' else self.dequeue_calls
        test.assertEqual(self.queue_calls, 2+successful)


class CameraLivenessTests(unittest.TestCase):
    def test_no_readable_data_times_out_and_releases_all_resources(self):
        harness = V4L2Harness('no-data')
        with self.assertRaisesRegex(TimeoutError, 'No camera frames for 8 seconds'):
            harness.run()
        self.assertEqual(harness.dequeue_calls, 0)
        self.assertGreaterEqual(harness.clock.now, 8)
        self.assertLess(harness.clock.now, 9)
        harness.assert_cleaned_up(self)

    def test_perpetually_ready_eagain_is_bounded_and_backs_off(self):
        harness = V4L2Harness('eagain')
        with self.assertRaisesRegex(TimeoutError, 'No camera frames for 8 seconds'):
            harness.run()
        self.assertGreater(harness.dequeue_calls, 10)
        self.assertEqual(len(harness.stop.waits), harness.dequeue_calls)
        self.assertTrue(all(wait == .02 for wait in harness.stop.waits))
        self.assertLess(harness.clock.now, 8.3)
        harness.assert_cleaned_up(self)

    def test_invalid_jpeg_arrivals_do_not_extend_valid_frame_deadline(self):
        harness = V4L2Harness('invalid')
        with self.assertRaisesRegex(TimeoutError, 'No valid camera JPEG frames for 8 seconds'):
            harness.run()
        self.assertGreater(harness.dequeue_calls, 10)
        self.assertIsNone(harness.stream._jpeg)
        self.assertEqual(harness.clock.wall_calls, 0)
        self.assertLess(harness.clock.now, 8.3)
        harness.assert_cleaned_up(self)

    def test_driver_error_buffers_do_not_extend_valid_frame_deadline(self):
        harness = V4L2Harness('error-buffer')
        with self.assertRaisesRegex(TimeoutError, 'No valid camera JPEG frames for 8 seconds'):
            harness.run()
        self.assertIsNone(harness.stream._jpeg)
        self.assertLess(harness.clock.now, 8.3)
        harness.assert_cleaned_up(self)

    def test_healthy_stream_runs_past_watchdog_and_throttles_only_publication(self):
        harness = V4L2Harness('valid')
        harness.run()
        self.assertGreaterEqual(harness.clock.now, 20)
        self.assertGreaterEqual(harness.dequeue_calls, 190)
        self.assertGreater(harness.clock.wall_calls, 40)
        self.assertLess(harness.clock.wall_calls, 65)
        self.assertLess(harness.clock.wall_calls, harness.dequeue_calls/2)
        self.assertTrue(harness.stream._jpeg.startswith(b'\xff\xd8'))
        self.assertTrue(harness.stream._jpeg.endswith(b'\xff\xd9'))
        self.assertEqual(harness.stop.waits, [])
        harness.assert_cleaned_up(self)


if __name__ == '__main__':
    unittest.main()
