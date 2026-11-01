"""Bounded, asynchronous English status speech for the local image collector."""
from collections import deque
from datetime import datetime, timezone
import json
import logging
import os
from pathlib import Path
import secrets
import threading
import time

LOG = logging.getLogger(__name__)
QUIET_SECONDS = 5.0
MOTION_COOLDOWN_SECONDS = 30.0
POLL_SECONDS = .25

STARTED = 'Image collection started.'
STOPPED = 'Image collection stopped.'
PAUSED = 'Image collection is paused.'
READY = 'Ready to start collection.'
RESUMED = 'Image collection resumed.'
MOTION = 'Motion detected. Recording images.'
QUIET = 'Motion stopped. Waiting for motion.'
CAMERA_READY = 'Camera ready.'
CAMERA_LOST = 'Camera disconnected.'
STORAGE_FULL = 'Image collection paused. Storage is full.'
DISK_LOW = 'Image collection paused. Disk space is low.'
CAPTURE_ERROR = 'Image collection paused. Check the dashboard.'


class StatusAnnouncer:
    def __init__(self, camera, manager, speaker, data_dir, *, clock=None):
        self.camera, self.manager, self.speaker = camera, manager, speaker
        self._clock = clock or time.monotonic
        self._path = Path(data_dir)/'audio-status.json'
        self._condition = threading.Condition(threading.RLock())
        self._stop = threading.Event()
        self._monitor = self._worker = None
        self._queue = deque(maxlen=6)
        self._enabled, self._busy = True, False
        self._suspended = False
        self._last_message = self._last_spoken_at = self._error = None
        self._initialized = self._reannounce = False
        self._startup_pending, self._startup_in_flight = True, False
        self._startup_attempts, self._startup_retry_at = 0, 0.0
        self._capture_signature = None
        self._capture_generation = self._camera_generation = self._motion_generation = 0
        self._running, self._mode, self._connected = False, 'motion', False
        self._motion_active = self._motion_announced = False
        self._quiet_since = self._last_sample_at = None
        self._last_motion_announcement = float('-inf')
        try:
            if self._path.exists():
                config = json.loads(self._path.read_text())
                if not isinstance(config, dict) or type(config.get('enabled')) is not bool:
                    raise ValueError('Invalid spoken-status setting')
                self._enabled = config['enabled']
            else:
                self._persist(True)
        except (OSError, ValueError, TypeError) as exc:
            self._error = 'Could not load spoken-status setting: '+str(exc)[:250]
            LOG.warning('%s', self._error)

    def _persist(self, enabled):
        self._path.parent.mkdir(parents=True, exist_ok=True)
        temporary = self._path.with_name('.audio-status-'+secrets.token_hex(8))
        try:
            with temporary.open('x', encoding='utf-8') as stream:
                json.dump({'enabled': enabled}, stream)
                stream.write('\n')
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(temporary, self._path)
        finally:
            temporary.unlink(missing_ok=True)

    def set_enabled(self, enabled):
        if type(enabled) is not bool:
            raise ValueError('Spoken status enabled must be true or false')
        with self._condition:
            try:
                self._persist(enabled)
            except OSError as exc:
                raise RuntimeError('Could not save spoken-status setting: '+str(exc)[:250]) from None
            changed = self._enabled != enabled
            self._enabled = enabled
            if changed:
                self._queue.clear()
                self._reset_motion_locked()
                self._reannounce = enabled
                if not enabled:
                    self._startup_pending = False
            self._condition.notify_all()
        return self.status()

    def _available(self):
        try:
            return bool(self.speaker.status().get('speech_available', False))
        except Exception:
            return False

    def set_suspended(self, suspended):
        """Detection mode owns audio; keep the user's saved speech preference."""
        if type(suspended) is not bool:
            raise ValueError('Spoken-status suspension must be true or false')
        with self._condition:
            if suspended != self._suspended:
                self._suspended = suspended
                self._queue.clear()
                self._capture_generation += 1
                self._camera_generation += 1
                self._reset_motion_locked()
                self._startup_pending = False
                self._reannounce = not suspended
                self._condition.notify_all()

    def status(self):
        available = self._available()
        with self._condition:
            return {'enabled': self._enabled, 'available': available, 'busy': self._busy,
                    'last_message': self._last_message, 'last_spoken_at': self._last_spoken_at,
                    'error': self._error, 'startup_pending': self._startup_pending,
                    'suspended': self._suspended}

    def start(self):
        with self._condition:
            if self._monitor and self._monitor.is_alive():
                return
            self._stop.clear()
            self._monitor = threading.Thread(target=self._monitor_loop, name='audio-status-monitor', daemon=True)
            self._worker = threading.Thread(target=self._worker_loop, name='audio-status-playback', daemon=True)
            self._monitor.start()
            self._worker.start()

    def close(self):
        self._stop.set()
        with self._condition:
            self._queue.clear()
            self._condition.notify_all()
        if self._monitor:
            self._monitor.join(timeout=1)
        if self._worker:
            # SpeakerOutput bounds synthesis/playback; an in-flight phrase may
            # finish, but no queued announcement is started after shutdown.
            self._worker.join(timeout=18)

    @staticmethod
    def _capture_message(capture, startup=False):
        error = capture.get('error')
        if error:
            if 'Storage limit' in error:
                return STORAGE_FULL
            if 'disk reserve' in error:
                return DISK_LOW
            return CAPTURE_ERROR
        if capture.get('running'):
            return STARTED
        return PAUSED if startup else STOPPED

    def _reset_motion_locked(self):
        self._motion_generation += 1
        self._motion_active = self._motion_announced = False
        self._quiet_since = self._last_sample_at = None
        self._queue = deque((item for item in self._queue if item['group'] != 'motion'), maxlen=6)

    def _enqueue_locked(self, group, message, *, active=None):
        if not self._enabled or self._suspended or self._stop.is_set():
            return
        item = {'group': group, 'message': message, 'at': self._clock(),
                'capture_generation': self._capture_generation,
                'camera_generation': self._camera_generation,
                'motion_generation': self._motion_generation, 'active': active}
        self._queue = deque((old for old in self._queue if old['group'] != group), maxlen=6)
        self._queue.append(item)
        priorities = {'capture': 0, 'startup': 1, 'camera': 2, 'motion': 3}
        self._queue = deque(sorted(self._queue, key=lambda old: priorities[old['group']]), maxlen=6)
        self._condition.notify_all()

    def _valid_locked(self, item):
        if not self._enabled or self._suspended or self._stop.is_set():
            return False
        if item['group'] == 'capture':
            return item['capture_generation'] == self._capture_generation
        if item['group'] == 'camera':
            return item['camera_generation'] == self._camera_generation
        if item['group'] == 'startup':
            return (self._startup_pending and self._connected
                    and self._capture_signature is not None and not self._capture_signature[1]
                    and item['capture_generation'] == self._capture_generation
                    and item['camera_generation'] == self._camera_generation)
        return (item['capture_generation'] == self._capture_generation
                and item['motion_generation'] == self._motion_generation
                and self._running and self._mode == 'motion' and self._connected
                and item['active'] == self._motion_active
                and self._clock()-item['at'] <= 10)

    def _observe_once(self):
        if hasattr(self.manager, 'announcement_snapshot'):
            state, events = self.manager.announcement_snapshot()
        else:
            events, state = self.manager.drain_events(), self.manager.status()
        camera = self.camera.status()
        capture = state['capture']
        connected = bool(camera.get('connected'))
        signature = (bool(capture.get('running')), capture.get('error'))
        controls = [event for event in events if event['kind'] in
                    ('collection_started', 'collection_stopped', 'collection_error')]
        now = self._clock()
        with self._condition:
            initial = not self._initialized
            old_connected = self._connected
            self._running = signature[0]
            self._mode = capture.get('mode', 'motion')
            self._connected = connected
            # A muted boot or explicit control/error already communicates the
            # current state; never follow it with a stale boot-ready message.
            if (initial and not self._enabled) or controls or capture.get('error'):
                self._startup_pending = False
            if initial or controls or signature != self._capture_signature or self._reannounce:
                self._capture_generation += 1
                self._reset_motion_locked()
                if not initial or not self._startup_pending:
                    self._enqueue_locked('capture', self._capture_message(capture, startup=initial or self._reannounce))
            self._capture_signature = signature
            self._reannounce = False
            if not initial and connected != old_connected:
                self._camera_generation += 1
                self._reset_motion_locked()
                if not (connected and self._startup_pending):
                    self._enqueue_locked('camera', CAMERA_READY if connected else CAMERA_LOST)
            self._initialized = True
            # The listener is bound before this monitor starts. Connected means
            # a recent real camera frame, so the invitation is truthful even
            # when the webcam or Bluetooth is slower than the service at boot.
            if (self._startup_pending and self._enabled and not self._suspended and connected and not capture.get('error')
                    and not self._startup_in_flight and now >= self._startup_retry_at
                    and not any(item['group'] == 'startup' for item in self._queue)):
                self._enqueue_locked('startup', RESUMED if self._running else READY)
            if self._suspended or not self._enabled or not self._running or self._mode != 'motion' or not connected:
                self._reset_motion_locked()
                return
            if initial:
                return
            # Never carry a motion event from a previous collection session
            # across a Stop/Start pair observed in the same monitor tick.
            motion_events = events
            if controls:
                last_control = max(index for index, event in enumerate(events)
                                   if event['kind'] in ('collection_started', 'collection_stopped', 'collection_error'))
                motion_events = events[last_control+1:]
            for event in motion_events:
                kind, at = event['kind'], event.get('at', now)
                if kind not in ('motion_saved', 'motion_sample') or now-at > 5 or at > now+.1:
                    continue
                if kind == 'motion_saved':
                    if not self._motion_active:
                        self._motion_generation += 1
                        self._motion_active, self._motion_announced = True, False
                    self._quiet_since = None
                    if not self._motion_announced and at-self._last_motion_announcement >= MOTION_COOLDOWN_SECONDS:
                        self._enqueue_locked('motion', MOTION, active=True)
                        self._motion_announced = True
                        self._last_motion_announcement = at
                else:
                    # A missing/stale sample is not evidence that motion ended.
                    if self._last_sample_at is not None and at-self._last_sample_at > 1.5:
                        self._quiet_since = None
                    self._last_sample_at = at
                    score, threshold = event.get('score', 0), event.get('threshold', .02)
                    if not self._motion_active:
                        continue
                    if score <= threshold*.7:
                        if self._quiet_since is None:
                            self._quiet_since = at
                        elif at-self._quiet_since >= QUIET_SECONDS:
                            announced = self._motion_announced
                            self._motion_generation += 1
                            self._motion_active, self._motion_announced = False, False
                            self._quiet_since = None
                            if announced:
                                self._enqueue_locked('motion', QUIET, active=False)
                    else:
                        self._quiet_since = None

    def _monitor_loop(self):
        while not self._stop.is_set():
            try:
                self._observe_once()
            except Exception as exc:
                LOG.exception('Spoken-status observation failed')
                with self._condition:
                    self._error = 'Could not read capture status: '+str(exc)[:250]
            self._stop.wait(POLL_SECONDS)

    def _retry_startup_locked(self):
        # Bluetooth commonly becomes ready after the web/camera service. Bound
        # retry frequency, not camera operation or the duration of the outage.
        self._startup_attempts += 1
        self._startup_retry_at = self._clock()+min(30, 2**min(self._startup_attempts, 5))

    def _deliver_one(self):
        with self._condition:
            item = None
            while self._queue:
                candidate = self._queue.popleft()
                if self._valid_locked(candidate):
                    item = candidate
                    break
            if item is None:
                return False
        if not self._available():
            if item['group'] == 'startup':
                with self._condition:
                    if self._valid_locked(item):
                        self._retry_startup_locked()
            return True
        with self._condition:
            if not self._valid_locked(item):
                return True
            self._busy = True
            self._startup_in_flight = item['group'] == 'startup'
        try:
            self.speaker.speak(item['message'])
            with self._condition:
                self._last_message = item['message']
                self._last_spoken_at = datetime.now(timezone.utc).isoformat().replace('+00:00', 'Z')
                self._error = None
                if item['group'] == 'startup':
                    self._startup_pending = False
        except Exception as exc:
            message = str(exc) or type(exc).__name__
            with self._condition:
                if item['group'] == 'startup':
                    if self._valid_locked(item):
                        self._retry_startup_locked()
                    if 'already running' not in message.lower():
                        self._error = 'Spoken status failed: '+message[:300]
                        LOG.warning('%s', self._error)
                elif 'already running' in message.lower():
                    # Manual test playback owns the shared speaker lock. Retry
                    # only if no newer state replaced this announcement.
                    if self._valid_locked(item) and not any(old['group'] == item['group'] for old in self._queue):
                        self._queue.appendleft(item)
                else:
                    self._error = 'Spoken status failed: '+message[:300]
                    LOG.warning('%s', self._error)
            if 'already running' in message.lower():
                self._stop.wait(.25)
        finally:
            with self._condition:
                self._busy = False
                self._startup_in_flight = False
        return True

    def _worker_loop(self):
        while not self._stop.is_set():
            if not self._deliver_one():
                with self._condition:
                    self._condition.wait(timeout=.2)
