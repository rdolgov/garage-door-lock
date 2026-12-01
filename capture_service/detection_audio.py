"""State speech, repeating blocked warnings and one clear chime."""
from datetime import datetime, timezone
import threading
import time

from audio import DETECTION_MESSAGES


STATES = frozenset(('closed', 'open_clear', 'open_blocked', 'unknown'))
WARNING_STATES = frozenset(('open_blocked',))
CUE_STATES = WARNING_STATES | {'open_clear'}
WARNING_REPEAT_SECONDS = 1.0  # Pause after each bounded three-beep warning.
WARNING_RETRY_SECONDS = 5.0  # A failed/disconnected speaker must not busy-loop.
CLEAR_RECENT_SECONDS = 30.0
CLEAR_INTERRUPTION_SECONDS = 5.0


class DetectionAudio:
    """Keep only the newest state; never hold inference up for a speaker."""
    def __init__(self, speaker, *, autostart=True, clock=None):
        self.speaker = speaker
        self._clock = clock or time.monotonic
        self._condition = threading.Condition(threading.RLock())
        self._stop = threading.Event()
        self._enabled, self._active = True, False
        self._state = None  # Wait for an observed state, including unknown.
        self._generation = 0
        self._pending = self._playing = None
        self._busy = False
        self._last_cue = self._last_played_at = self._error = None
        self._last_message = self._last_spoken_at = self._speech_error = None
        self._last_clear_audio_at = self._left_clear_at = None
        self._worker = None
        if autostart:
            self._worker = threading.Thread(target=self._loop, name='detection-audio', daemon=True)
            self._worker.start()

    def _cancel_locked(self):
        self._generation += 1
        self._pending = None
        if self._playing is not None:
            self._playing['cancel'].set()

    def _queue_locked(self, delay=0, *, announce=True):
        if self._active and self._enabled and self._state in DETECTION_MESSAGES and not self._stop.is_set():
            now = self._clock()
            # A short interruption can be canceled before its audio completes.
            # Keep the previous Clear announcement in that case.
            if (self._state == 'open_clear' and self._last_clear_audio_at is not None
                    and self._left_clear_at is not None
                    and now - self._last_clear_audio_at < CLEAR_RECENT_SECONDS
                    and now - self._left_clear_at < CLEAR_INTERRUPTION_SECONDS):
                return
            self._pending = {'state': self._state, 'generation': self._generation,
                             'cancel': threading.Event(), 'at': now, 'due': now+delay,
                             'announce': announce}
            self._condition.notify_all()

    def set_active(self, active):
        if type(active) is not bool:
            raise ValueError('Detection audio active must be true or false')
        with self._condition:
            if active != self._active:
                self._cancel_locked()
                self._active = active
                # Re-entering detection needs a new observed state. Never play
                # an old clear cue from a previous detection session.
                self._state = None
                self._last_clear_audio_at = self._left_clear_at = None

    def set_enabled(self, enabled):
        if type(enabled) is not bool:
            raise ValueError('Detection audio enabled must be true or false')
        with self._condition:
            if enabled != self._enabled:
                self._cancel_locked()
                self._enabled = enabled
                self._last_clear_audio_at = self._left_clear_at = None
                self._queue_locked()

    def set_state(self, state):
        if state not in STATES:
            raise ValueError('Unknown detection state')
        with self._condition:
            if state == self._state:
                return
            if self._state == 'open_clear':
                self._left_clear_at = self._clock()
            if state == 'closed':
                self._last_clear_audio_at = None
            self._cancel_locked()
            self._state = state
            self._queue_locked()

    def status(self):
        try:
            available = bool(self.speaker.status().get('available'))
        except Exception:
            available = False
        with self._condition:
            return {'enabled': self._enabled, 'active': self._active,
                    'available': available, 'busy': self._busy,
                    'pending': self._pending['state'] if self._pending else None,
                    'warning_repeating': (self._active and self._enabled
                                          and self._state in WARNING_STATES and not self._stop.is_set()),
                    'next_cue_in_seconds': (round(max(0, self._pending['due']-self._clock()), 2)
                                            if self._pending else None),
                    'last_cue': self._last_cue, 'last_played_at': self._last_played_at,
                    'last_message': self._last_message, 'last_spoken_at': self._last_spoken_at,
                    'speech_error': self._speech_error,
                    'error': self._error}

    def close(self):
        self._stop.set()
        with self._condition:
            self._cancel_locked()
            self._condition.notify_all()
        if self._worker:
            self._worker.join(timeout=2)

    def _valid_locked(self, item):
        return (not self._stop.is_set() and self._enabled and self._active
                and item['generation'] == self._generation
                and item['state'] == self._state and not item['cancel'].is_set())

    def _deliver_one(self):
        with self._condition:
            item = self._pending
            if item is not None and item['due'] > self._clock():
                return False
            self._pending = None
            if item is None or not self._valid_locked(item):
                return False
            self._playing, self._busy = item, True
        try:
            if item['announce']:
                try:
                    spoken = self.speaker.play_detection_status(item['state'], item['cancel'])
                except Exception as exc:
                    if 'already running' in str(exc).lower():
                        raise
                    # Losing TTS must not silence the obstruction beeps.
                    with self._condition:
                        if self._valid_locked(item):
                            self._speech_error = (str(exc) or type(exc).__name__)[:400]
                else:
                    if not spoken:
                        return True
                    with self._condition:
                        if self._valid_locked(item):
                            self._last_message = DETECTION_MESSAGES[item['state']]
                            self._last_spoken_at = datetime.now(timezone.utc).isoformat().replace('+00:00', 'Z')
                            self._speech_error = None
                            self._last_clear_audio_at = self._clock() if item['state'] == 'open_clear' else None
                item['announce'] = False
            with self._condition:
                valid = self._valid_locked(item)
            completed = (self.speaker.play_detection_cue(item['state'], item['cancel'])
                         if valid and item['state'] in CUE_STATES else valid)
            with self._condition:
                if completed and self._valid_locked(item):
                    if item['state'] in CUE_STATES:
                        self._last_cue = item['state']
                        self._last_played_at = datetime.now(timezone.utc).isoformat().replace('+00:00', 'Z')
                        self._last_clear_audio_at = self._clock() if item['state'] == 'open_clear' else None
                    self._error = None
                    if item['state'] in WARNING_STATES:
                        # Only the current generation may schedule another
                        # warning. State changes and mute cancel it together
                        # with any in-flight playback, without queuing a backlog.
                        self._queue_locked(WARNING_REPEAT_SECONDS, announce=False)
        except Exception as exc:
            message = str(exc) or type(exc).__name__
            with self._condition:
                if self._valid_locked(item):
                    if 'already running' in message.lower() and self._clock()-item['at'] < 8:
                        # A manual test or a final collection phrase owns the
                        # speaker. Retry only while this exact state is current.
                        item['due'] = self._clock()+.25
                        self._pending = item
                    else:
                        self._error = message[:400]
                        if item['state'] in WARNING_STATES:
                            self._queue_locked(WARNING_RETRY_SECONDS, announce=item['announce'])
        finally:
            with self._condition:
                if self._playing is item:
                    self._playing = None
                self._busy = False
        return True

    def _loop(self):
        while not self._stop.is_set():
            if not self._deliver_one():
                with self._condition:
                    self._condition.wait(timeout=.2)
