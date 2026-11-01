"""Local advisory detection lifecycle; deliberately contains no door controls."""
from datetime import datetime, timezone
import json
import logging
import math
import os
from pathlib import Path
import threading
import time

from classifier import LinearSceneClassifier, INPUT

LOG = logging.getLogger(__name__)
MAX_FRAME_AGE = 3.0
CLEAR_SAMPLES = 3


class DetectionManager:
    def __init__(self, manager, data_dir, cues=None, announcements=None, *,
                 clock=None, classifier_loader=None):
        self.manager, self.camera = manager, manager.camera
        self.data_dir = Path(data_dir)
        self._settings_path = self.data_dir / 'detection-settings.json'
        self.model_path = self.data_dir / 'models' / 'active.json'
        self.cues, self.announcements = cues, announcements
        self._clock = clock or time.time
        self._loader = classifier_loader or LinearSceneClassifier.load
        self._lock = threading.RLock()
        self._stop = threading.Event()
        self._thread = None
        self._mode = 'collect'
        self._audio_enabled = True
        self._resume_collection = False
        self._state = 'unknown'
        self._error = None
        self._confidence = self._reference_rms = self._inference_ms = None
        self._probabilities = {}
        self._frame_timestamp = self._last_processed = None
        self._clear_count = 0
        self._generation = 0
        self._model = None
        self._model_signature = None
        self._model_error = 'No trained model is installed.'
        self._next_model_check = 0
        self._read_settings()
        if self._mode == 'detect':
            self.manager.stop()
        self._sync_audio()
        self._reload_model(force=True)

    def _read_settings(self):
        try:
            data = json.loads(self._settings_path.read_text(encoding='utf-8'))
            if (not isinstance(data, dict) or data.get('operation_mode') not in ('collect', 'detect')
                    or type(data.get('audio_enabled')) is not bool
                    or type(data.get('resume_collection')) is not bool):
                raise ValueError('Invalid detection preferences.')
            self._mode = data['operation_mode']
            self._audio_enabled = data['audio_enabled']
            self._resume_collection = data['resume_collection']
        except FileNotFoundError:
            pass
        except (OSError, ValueError, TypeError):
            LOG.warning('Invalid detection preferences; using collection mode.', exc_info=True)

    def _persist_locked(self, *, mode=None, audio_enabled=None, resume_collection=None):
        self.data_dir.mkdir(parents=True, exist_ok=True)
        temporary = self._settings_path.with_suffix('.tmp')
        payload = {'operation_mode': self._mode if mode is None else mode,
                   'audio_enabled': self._audio_enabled if audio_enabled is None else audio_enabled,
                   'resume_collection': self._resume_collection if resume_collection is None else resume_collection}
        with temporary.open('w', encoding='utf-8') as stream:
            json.dump(payload, stream, allow_nan=False)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, self._settings_path)
        if hasattr(os, 'O_DIRECTORY'):
            directory = os.open(self.data_dir, os.O_RDONLY | os.O_DIRECTORY)
            try:
                os.fsync(directory)
            finally:
                os.close(directory)

    def _sync_audio(self):
        if self.cues is not None:
            self.cues.set_enabled(self._audio_enabled)
            self.cues.set_active(self._mode == 'detect')
            self.cues.set_state(self._state)
        if self.announcements is not None:
            self.announcements.set_suspended(self._mode == 'detect')

    def start(self):
        with self._lock:
            if self._thread is None:
                self._thread = threading.Thread(target=self._run, name='scene-detector', daemon=True)
                self._thread.start()

    def close(self):
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=10)
        if self.cues is not None:
            self.cues.close()

    def _unknown_locked(self, message=None):
        self._clear_count = 0
        self._state = 'unknown'
        self._error = message
        if self.cues is not None:
            self.cues.set_state('unknown')

    def set_mode(self, mode):
        if mode not in ('collect', 'detect'):
            raise ValueError('Operating mode must be collect or detect.')
        with self._lock:
            if mode == self._mode:
                return self.status()
            prior_running = self.manager.status()['capture']['running']
            resume_collection = prior_running if mode == 'detect' else self._resume_collection
            try:
                # Save the target before touching collection, audio or runtime
                # state. A failed write must leave the current operation intact.
                self._persist_locked(mode=mode, resume_collection=resume_collection)
            except OSError as exc:
                raise RuntimeError('Could not save operating mode: '+str(exc)[:250]) from None
            try:
                if mode == 'detect':
                    self.manager.stop()
                elif resume_collection:
                    self.manager.start()
            except Exception as exc:
                # The collection action can fail independently of preference IO.
                # Restore the old intent and best-effort restore its running state.
                try:
                    self._persist_locked()
                    if prior_running:
                        self.manager.start()
                    else:
                        self.manager.stop()
                except Exception:
                    LOG.exception('Could not fully restore operating mode after a failed collection action')
                self._generation += 1
                self._unknown_locked('Operating mode change failed; check collection status.')
                raise RuntimeError('Could not change operating mode: '+str(exc)[:250]) from None
            if mode == 'detect':
                self._resume_collection = resume_collection
            self._mode = mode
            self._generation += 1
            self._last_processed = self._frame_timestamp = None
            self._confidence = self._reference_rms = self._inference_ms = None
            self._probabilities = {}
            self._unknown_locked(None)
            self._sync_audio()
        return self.status()

    def set_audio_enabled(self, enabled):
        if type(enabled) is not bool:
            raise ValueError('Detection sound requires an audio_enabled boolean.')
        with self._lock:
            try:
                self._persist_locked(audio_enabled=enabled)
            except OSError as exc:
                raise RuntimeError('Could not save detection sound setting: '+str(exc)[:250]) from None
            self._audio_enabled = enabled
            if self.cues is not None:
                self.cues.set_enabled(enabled)
        return self.status()

    def require_collection(self):
        with self._lock:
            if self._mode != 'collect':
                raise RuntimeError('Switch to collection mode before changing image collection.')

    def start_collection(self, settings):
        # Keep a concurrent operating-mode POST from racing Start/Stop.
        with self._lock:
            self.require_collection()
            return self.manager.start(settings)

    def stop_collection(self):
        with self._lock:
            self.require_collection()
            return self.manager.stop()

    def update_capture_settings(self, settings):
        with self._lock:
            # Cancel a clear cue before orientation/other capture settings can
            # change; discard any concurrently computed old-view prediction.
            self.invalidate()
            return self.manager.update_settings(settings)

    def invalidate(self, message='Camera settings changed; checking the calibrated view.'):
        with self._lock:
            self._generation += 1
            self._unknown_locked(message if self._mode == 'detect' else None)

    def _reload_model(self, force=False):
        now = self._clock()
        if not force and now < self._next_model_check:
            return
        self._next_model_check = now + 2
        try:
            info = self.model_path.stat()
            signature = (info.st_mtime_ns, info.st_size)
        except OSError:
            signature = None
        with self._lock:
            if not force and signature == self._model_signature:
                return
        try:
            if signature is None:
                raise ValueError('No trained model is installed.')
            model = self._loader(self.model_path)
            error = None
        except (OSError, ValueError, TypeError, OverflowError) as exc:
            model = None
            error = str(exc)[:300] or 'Model could not be loaded.'
        with self._lock:
            self._model, self._model_error = model, error
            self._model_signature = signature
            self._generation += 1
            self._last_processed = None
            self._unknown_locked(error if self._mode == 'detect' else None)

    def _observe_once(self):
        self._reload_model()
        with self._lock:
            if self._mode != 'detect':
                return
            model, generation = self._model, self._generation
        if model is None:
            with self._lock:
                self._unknown_locked(self._model_error)
            return
        before_status = self.camera.status()
        before = before_status.get('rotation_degrees')
        jpeg, timestamp = self.camera.latest()
        after_status = self.camera.status()
        after = after_status.get('rotation_degrees')
        now = self._clock()
        valid_timestamp = (not isinstance(timestamp, bool) and isinstance(timestamp, (int, float))
                           and math.isfinite(timestamp) and -.5 <= now - timestamp <= MAX_FRAME_AGE)
        if (not jpeg or not valid_timestamp or before_status.get('connected') is False
                or after_status.get('connected') is False):
            with self._lock:
                self._unknown_locked('Waiting for a fresh camera frame.')
            return
        if before != after or after != INPUT['rotation_degrees']:
            with self._lock:
                self._unknown_locked('Camera rotation differs from model calibration.')
            return
        with self._lock:
            if timestamp == self._last_processed:
                return
        started = time.monotonic()
        prediction = model.predict(jpeg, rotation_degrees=after)
        elapsed = (time.monotonic() - started) * 1000
        with self._lock:
            if generation != self._generation or self._mode != 'detect':
                return
            self._last_processed = self._frame_timestamp = timestamp
            self._inference_ms = elapsed
            self._confidence = prediction['confidence']
            self._probabilities = dict(prediction['probabilities'])
            self._reference_rms = prediction['reference_rms']
            state = prediction['state']
            if self._clock() - timestamp > MAX_FRAME_AGE:
                self._unknown_locked('Camera frame became stale during inference.')
                return
            if state == 'open_clear':
                self._clear_count += 1
                if self._clear_count < CLEAR_SAMPLES:
                    self._state = 'unknown'
                    self._error = 'Confirming a clear doorway with fresh frames.'
                else:
                    self._state, self._error = state, None
            elif state in ('closed', 'open_blocked'):
                self._clear_count = 0
                self._state, self._error = state, None
            else:
                self._unknown_locked(prediction.get('error') or 'Model could not determine the doorway state.')
            if self.cues is not None:
                self.cues.set_state(self._state)

    def _run(self):
        while not self._stop.is_set():
            try:
                self._observe_once()
            except Exception:
                LOG.exception('Scene detection failed')
                with self._lock:
                    self._unknown_locked('Detection failed; check the service log.')
            self._stop.wait(.5)

    def status(self):
        now = self._clock()
        camera = self.camera.status()
        rotation = camera.get('rotation_degrees')
        with self._lock:
            age = max(0.0, now - self._frame_timestamp) if self._frame_timestamp is not None else None
            if self._mode == 'detect':
                if camera.get('connected') is False:
                    self._unknown_locked('Waiting for a fresh camera frame.')
                elif rotation != INPUT['rotation_degrees']:
                    self._unknown_locked('Camera rotation differs from model calibration.')
                elif age is not None and age > MAX_FRAME_AGE:
                    self._unknown_locked('Waiting for a fresh camera frame.')
            model = self._model.metadata() if self._model is not None else {
                'available': False, 'error': self._model_error}
            return {'operation_mode': self._mode, 'state': self._state,
                    'can_close': True if self._state == 'open_clear' else
                                 False if self._state == 'open_blocked' else None,
                    'confidence': self._confidence, 'probabilities': dict(self._probabilities),
                    'reference_rms': self._reference_rms, 'frame_age_seconds': age,
                    'frame_timestamp': datetime.fromtimestamp(self._frame_timestamp, timezone.utc).isoformat()
                    if self._frame_timestamp is not None else None,
                    'inference_ms': self._inference_ms, 'model': model, 'error': self._error,
                    'audio_enabled': self._audio_enabled,
                    'audio': self.cues.status() if self.cues is not None else {'available': False}}
