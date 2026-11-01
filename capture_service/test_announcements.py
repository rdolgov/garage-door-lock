"""Offline status-transition checks; fake speech never plays a real speaker."""
from collections import deque
from io import BytesIO
from pathlib import Path
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parent))
from announcements import (StatusAnnouncer, STARTED, STOPPED, PAUSED, READY, RESUMED, MOTION,
                           QUIET, CAMERA_READY, CAMERA_LOST, STORAGE_FULL,
                           DISK_LOW, CAPTURE_ERROR)
from collector import CaptureManager


class Clock:
    def __init__(self):
        self.value = 100.0

    def __call__(self):
        return self.value


class FakeCamera:
    def __init__(self):
        self.connected = True
        self._lock = threading.Lock()
        self.push('black')

    def push(self, color):
        output = BytesIO()
        Image.new('RGB', (128, 72), color).save(output, format='JPEG')
        with self._lock:
            self._frame = output.getvalue(), time.time()

    def latest(self):
        with self._lock:
            return self._frame if self.connected else (None, 0)

    def status(self):
        return {'connected': self.connected, 'last_frame_at': None}


class FakeManager:
    def __init__(self, clock):
        self.clock, self.lock = clock, threading.RLock()
        self.capture = {'running': False, 'error': None, 'mode': 'motion'}
        self.events = deque(maxlen=64)

    def event(self, kind, **values):
        with self.lock:
            self.events.append({'kind': kind, 'at': self.clock(), **values})

    def start(self):
        with self.lock:
            if not self.capture['running']:
                self.capture.update(running=True, error=None)
                self.event('collection_started')

    def stop(self):
        with self.lock:
            if self.capture['running']:
                self.capture['running'] = False
                self.event('collection_stopped')

    def error(self, message):
        with self.lock:
            changed = self.capture['running'] or self.capture['error'] != message
            self.capture.update(running=False, error=message)
            if changed:
                self.event('collection_error', error=message)

    def announcement_snapshot(self):
        with self.lock:
            result = {'capture': dict(self.capture)}, list(self.events)
            self.events.clear()
            return result


class FakeSpeaker:
    def __init__(self):
        self.available, self.messages = True, []
        self.failures = deque()
        self.entered = self.release = None

    def status(self):
        return {'speech_available': self.available}

    def speak(self, message):
        if self.failures:
            raise RuntimeError(self.failures.popleft())
        self.messages.append(message)
        if self.entered:
            self.entered.set()
        if self.release:
            self.release.wait(3)


class StatusAnnouncerTests(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory(prefix='garage-announcer-test-')
        self.clock, self.camera, self.speaker = Clock(), FakeCamera(), FakeSpeaker()
        self.manager = FakeManager(self.clock)
        self.announcer = StatusAnnouncer(self.camera, self.manager, self.speaker,
                                         self.folder.name, clock=self.clock)

    def tearDown(self):
        if self.speaker.release:
            self.speaker.release.set()
        self.announcer.close()
        self.folder.cleanup()

    def observe(self, deliver=True):
        self.announcer._observe_once()
        if deliver:
            for _ in range(10):
                if not self.announcer._deliver_one():
                    break

    def running(self):
        self.observe()
        self.manager.start()
        self.observe()

    def sample(self, at, score=.005, threshold=.02, deliver=True):
        self.clock.value = at
        self.manager.event('motion_sample', score=score, threshold=threshold)
        self.observe(deliver)

    def test_start_stop_and_polling_are_idempotent_and_startup_is_brief(self):
        self.observe()
        self.observe()
        self.manager.start()
        self.manager.start()
        self.observe()
        self.observe()
        self.manager.stop()
        self.manager.stop()
        self.observe()
        self.observe()
        self.assertEqual(self.speaker.messages, [READY, STARTED, STOPPED])

    def test_enabled_setting_persists_and_disabled_status_never_speaks(self):
        self.announcer.set_enabled(False)
        self.observe()
        self.manager.start()
        self.observe()
        self.manager.event('motion_saved')
        self.observe()
        self.assertEqual(self.speaker.messages, [])
        reloaded = StatusAnnouncer(self.camera, self.manager, self.speaker, self.folder.name)
        try:
            self.assertFalse(reloaded.status()['enabled'])
        finally:
            reloaded.close()
        for value in (1, 'true', None, {}):
            with self.subTest(value=value), self.assertRaises(ValueError):
                self.announcer.set_enabled(value)
        self.announcer.set_enabled(True)
        self.observe()
        self.assertEqual(self.speaker.messages, [STARTED])
        self.manager.event('motion_saved')
        self.observe()
        self.assertEqual(self.speaker.messages, [STARTED, MOTION])

    def test_failed_setting_write_preserves_previous_enabled_state(self):
        with patch.object(self.announcer, '_persist', side_effect=OSError('Read only')):
            with self.assertRaisesRegex(RuntimeError, 'Could not save'):
                self.announcer.set_enabled(False)
        self.assertTrue(self.announcer.status()['enabled'])

    def test_detection_suspension_discards_collection_speech_without_changing_preference(self):
        self.observe(deliver=False)
        self.announcer.set_suspended(True)
        self.assertFalse(self.announcer._deliver_one())
        self.manager.start()
        self.manager.event('motion_saved')
        self.observe()
        self.camera.connected = False
        self.observe()
        self.manager.stop()
        self.observe()
        self.assertEqual(self.speaker.messages, [])
        self.assertTrue(self.announcer.status()['enabled'])
        self.assertTrue(self.announcer.status()['suspended'])
        self.assertFalse(self.manager.events)
        self.announcer.set_suspended(False)
        self.observe()
        self.assertEqual(self.speaker.messages, [PAUSED])
        with self.assertRaises(ValueError):
            self.announcer.set_suspended(1)

    def test_motion_bursts_require_saved_images_quiet_rearm_and_cooldown(self):
        self.running()
        # Raw threshold crossings without a successful image save are silent.
        self.sample(100, score=.3)
        self.assertNotIn(MOTION, self.speaker.messages)
        self.manager.event('motion_saved')
        self.observe()
        self.manager.event('motion_saved')
        self.observe()
        self.assertEqual(self.speaker.messages.count(MOTION), 1)
        for second in range(101, 107):
            self.sample(second)
        self.assertEqual(self.speaker.messages[-1], QUIET)
        self.clock.value = 107
        self.manager.event('motion_saved')
        self.observe()
        self.assertEqual(self.speaker.messages.count(MOTION), 1)
        for second in range(108, 114):
            self.sample(second)
        self.clock.value = 131
        self.manager.event('motion_saved')
        self.observe()
        self.assertEqual(self.speaker.messages.count(MOTION), 2)

    def test_hysteresis_and_missing_samples_do_not_falsely_end_motion(self):
        self.running()
        self.manager.event('motion_saved')
        self.observe()
        for second in range(101, 108):
            self.sample(second, score=.016)  # Below trigger, above clear threshold.
        self.assertNotIn(QUIET, self.speaker.messages)
        self.sample(108)
        self.sample(118)  # Ten seconds with no fresh analysis is not ten quiet seconds.
        self.assertNotIn(QUIET, self.speaker.messages)
        for second in range(119, 124):
            self.sample(second)
        self.assertEqual(self.speaker.messages[-1], QUIET)

    def test_camera_loss_clears_motion_without_inventing_quiet(self):
        self.running()
        self.manager.event('motion_saved')
        self.observe()
        self.camera.connected = False
        self.clock.value = 110
        self.observe()
        self.assertEqual(self.speaker.messages[-1], CAMERA_LOST)
        self.assertNotIn(QUIET, self.speaker.messages)
        self.camera.connected = True
        self.observe()
        self.assertEqual(self.speaker.messages[-1], CAMERA_READY)

    def test_stale_events_and_interval_mode_have_no_motion_chatter(self):
        self.running()
        self.manager.events.append({'kind': 'motion_saved', 'at': 90})
        self.observe()
        self.assertNotIn(MOTION, self.speaker.messages)
        self.manager.capture['mode'] = 'interval'
        self.manager.event('motion_saved')
        self.observe()
        self.assertNotIn(MOTION, self.speaker.messages)

    def test_latest_stop_error_and_session_replace_stale_queued_motion(self):
        self.observe()
        self.manager.start()
        self.observe(False)
        self.manager.event('motion_saved')
        self.observe(False)
        self.manager.stop()
        self.observe()
        self.assertEqual(self.speaker.messages, [READY, STOPPED])
        self.manager.start()
        self.manager.event('motion_saved')
        self.manager.stop()
        self.manager.start()
        self.observe()
        self.assertNotIn(MOTION, self.speaker.messages)
        self.manager.event('motion_saved')
        self.observe(False)
        self.manager.error('Storage limit reached')
        self.observe()
        self.assertEqual(self.speaker.messages[-1], STORAGE_FULL)
        self.assertNotIn(MOTION, self.speaker.messages)

    def test_storage_error_phrases_are_fixed_and_emitted_once(self):
        self.running()
        for message, expected in [('Storage limit reached', STORAGE_FULL),
                                  ('Less than 512 MB disk reserve remains', DISK_LOW),
                                  ('Secret arbitrary path and unexpected error', CAPTURE_ERROR)]:
            self.manager.error(message)
            self.observe()
            count = len(self.speaker.messages)
            self.manager.error(message)
            self.observe()
            self.assertEqual(len(self.speaker.messages), count)
            self.assertEqual(self.speaker.messages[-1], expected)
        self.assertNotIn('Secret', ' '.join(self.speaker.messages))

    def test_playback_failure_is_visible_and_transient_busy_retries_latest_state(self):
        self.speaker.failures.append('Speaker disconnected')
        with self.assertLogs('announcements', level='WARNING'):
            self.observe()
        self.assertIn('Speaker disconnected', self.announcer.status()['error'])
        self.assertFalse(self.manager.capture['running'])
        self.speaker.failures.append('Audio playback is already running.')
        self.manager.start()
        self.observe(False)
        self.announcer._deliver_one()
        self.manager.stop()
        self.observe()
        self.assertEqual(self.speaker.messages, [STOPPED])
        self.assertIsNone(self.announcer.status()['error'])

    def test_status_reads_and_missing_synthesis_never_play(self):
        self.speaker.available = False
        self.observe()
        for _ in range(3):
            self.assertFalse(self.announcer.status()['available'])
        self.assertEqual(self.speaker.messages, [])

    def test_boot_waits_for_live_camera_and_announces_ready_only_once(self):
        self.camera.connected = False
        self.observe()
        self.clock.value += 60
        self.observe()
        self.assertEqual(self.speaker.messages, [])
        self.assertTrue(self.announcer.status()['startup_pending'])
        self.camera.connected = True
        self.observe()
        for _ in range(12):
            self.clock.value += 30
            self.observe()
        self.assertEqual(self.speaker.messages, [READY])
        self.assertFalse(self.announcer.status()['startup_pending'])
        self.camera.connected = False
        self.observe()
        self.camera.connected = True
        self.observe()
        self.assertEqual(self.speaker.messages, [READY, CAMERA_LOST, CAMERA_READY])

    def test_persisted_running_boot_announces_resumed_after_camera_is_ready(self):
        self.manager.capture['running'] = True  # Restored state, no Start event.
        self.camera.connected = False
        self.observe()
        self.assertEqual(self.speaker.messages, [])
        self.camera.connected = True
        self.observe()
        self.observe()
        self.assertEqual(self.speaker.messages, [RESUMED])
        self.assertNotIn(READY, self.speaker.messages)

    def test_boot_retries_unavailable_speech_with_backoff_and_recovers_once(self):
        self.speaker.available = False
        self.observe()
        self.assertEqual(self.announcer._startup_retry_at, 102)
        self.speaker.available = True
        self.clock.value = 101
        self.observe()
        self.assertEqual(self.speaker.messages, [])
        self.clock.value = 102
        self.observe()
        self.clock.value = 200
        self.observe()
        self.assertEqual(self.speaker.messages, [READY])
        self.assertFalse(self.announcer.status()['startup_pending'])

    def test_boot_retries_disconnected_bluetooth_with_bounded_rate(self):
        for attempt, delay in enumerate((2, 4, 8, 16, 30, 30), 1):
            self.speaker.failures.append('Bluetooth transport not available')
            with self.assertLogs('announcements', level='WARNING'):
                self.observe()
            self.assertEqual(self.announcer._startup_retry_at, self.clock()+delay)
            self.assertEqual(self.announcer._startup_attempts, attempt)
            self.assertFalse(self.announcer.status()['busy'])
            # Polls before the deadline cannot retry the transport.
            self.clock.value += delay-.1
            self.observe()
            self.assertEqual(self.announcer._startup_attempts, attempt)
            self.clock.value += .1
        self.assertIn('Bluetooth transport', self.announcer.status()['error'])
        self.observe()
        self.assertEqual(self.speaker.messages, [READY])
        self.assertIsNone(self.announcer.status()['error'])

    def test_explicit_start_invalidates_queued_boot_ready(self):
        self.observe(False)
        self.assertTrue(any(item['message'] == READY for item in self.announcer._queue))
        self.manager.start()
        self.observe()
        self.clock.value += 60
        self.observe()
        self.assertEqual(self.speaker.messages, [STARTED])
        self.assertFalse(self.announcer.status()['startup_pending'])

    def test_error_invalidates_queued_ready_and_does_not_claim_readiness(self):
        self.observe(False)
        self.manager.error('Storage limit reached')
        self.observe()
        self.clock.value += 60
        self.observe()
        self.assertEqual(self.speaker.messages, [STORAGE_FULL])
        self.assertFalse(self.announcer.status()['startup_pending'])

    def test_camera_loss_invalidates_queued_ready_until_fresh_camera_returns(self):
        self.observe(False)
        self.camera.connected = False
        self.observe()
        self.assertEqual(self.speaker.messages, [CAMERA_LOST])
        self.assertTrue(self.announcer.status()['startup_pending'])
        self.camera.connected = True
        self.observe()
        self.assertEqual(self.speaker.messages, [CAMERA_LOST, READY])

    def test_muting_pending_boot_prevents_delayed_ready_after_unmute(self):
        self.speaker.available = False
        self.observe()
        self.announcer.set_enabled(False)
        self.speaker.available = True
        self.clock.value += 60
        self.observe()
        self.assertEqual(self.speaker.messages, [])
        self.assertFalse(self.announcer.status()['startup_pending'])
        self.announcer.set_enabled(True)
        self.observe()
        self.assertEqual(self.speaker.messages, [PAUSED])


class CollectorAnnouncementIntegrationTests(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory(prefix='garage-announcer-integration-')
        self.camera, self.speaker = FakeCamera(), FakeSpeaker()
        self.manager = CaptureManager(self.camera, self.folder.name)
        self.announcer = None

    def tearDown(self):
        if self.speaker.release:
            self.speaker.release.set()
        if self.announcer:
            self.announcer.close()
        self.manager.close()
        self.folder.cleanup()

    def wait(self, condition, timeout=3):
        deadline = time.monotonic()+timeout
        while time.monotonic() < deadline:
            if condition():
                return
            time.sleep(.02)
        self.fail('Timed out waiting for collection/audio state')

    def test_collector_events_are_committed_bounded_and_only_motion_saves_trigger(self):
        self.manager.start({'mode': 'motion', 'cooldown_seconds': .5})
        self.manager.start()
        self.wait(lambda: self.manager.status()['capture']['total_images'] == 1)
        events = self.manager.drain_events()
        self.assertEqual(sum(e['kind'] == 'collection_started' for e in events), 1)
        self.assertFalse(any(e['kind'] == 'motion_saved' for e in events))
        time.sleep(.55)
        self.camera.push('white')
        self.wait(lambda: self.manager.status()['capture']['total_images'] == 2)
        events = self.manager.drain_events()
        self.assertEqual(sum(e['kind'] == 'motion_saved' for e in events), 1)
        self.manager.snapshot()
        self.assertFalse(any(e['kind'] == 'motion_saved' for e in self.manager.drain_events()))
        with self.manager._lock:
            for index in range(100):
                self.manager._event('motion_sample', score=0, threshold=.02)
        self.assertEqual(len(self.manager.drain_events()), 64)
        self.manager.stop()
        self.manager.stop()
        self.assertEqual([e['kind'] for e in self.manager.drain_events()], ['collection_stopped'])

    def test_failed_motion_write_never_emits_motion_saved(self):
        self.manager.start({'cooldown_seconds': .5})
        self.wait(lambda: self.manager.status()['capture']['total_images'] == 1)
        self.manager.drain_events()
        time.sleep(.55)
        with patch.object(self.manager, '_atomic_write', side_effect=OSError('Disk failed')), \
             self.assertLogs('collector', level='ERROR'):
            self.camera.push('white')
            self.wait(lambda: not self.manager.status()['capture']['running'])
        events = self.manager.drain_events()
        self.assertFalse(any(e['kind'] == 'motion_saved' for e in events))
        self.assertEqual(sum(e['kind'] == 'collection_error' for e in events), 1)
        self.assertEqual(self.manager.status()['capture']['total_images'], 1)

    def test_slow_speech_does_not_block_saving_or_stop_and_stale_start_is_dropped(self):
        self.speaker.entered, self.speaker.release = threading.Event(), threading.Event()
        self.announcer = StatusAnnouncer(self.camera, self.manager, self.speaker, self.folder.name)
        self.announcer.start()
        self.assertTrue(self.speaker.entered.wait(1))
        self.manager.start()
        self.wait(lambda: self.manager.status()['capture']['total_images'] >= 1)
        start = time.monotonic()
        self.manager.stop()
        self.assertLess(time.monotonic()-start, .5)
        self.assertIsNotNone(self.camera.latest()[0])
        self.wait(lambda: self.announcer._capture_signature == (False, None))
        self.speaker.release.set()
        self.wait(lambda: STOPPED in self.speaker.messages)
        self.assertNotIn(STARTED, self.speaker.messages)
        self.assertLessEqual(len(self.announcer._queue), 3)


if __name__ == '__main__':
    unittest.main()
