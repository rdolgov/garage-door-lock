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
from decoded_frame import DecodedFrame
from door_motion import DoorMotion

LOG = logging.getLogger(__name__)
MAX_FRAME_AGE = 3.0
CLEAR_SAMPLES = 3
CLEAR_RECOVERY_SECONDS = 2.0
HISTORY_SAMPLE_SECONDS = 60.0


class DetectionManager:
    def __init__(self, manager, data_dir, cues=None, announcements=None, *,
                 clock=None, classifier_loader=None, history=None):
        self.manager, self.camera = manager, manager.camera
        self.data_dir = Path(data_dir)
        self._settings_path = self.data_dir / 'detection-settings.json'
        self.model_path = self.data_dir / 'models' / 'active.json'
        self.cues, self.announcements = cues, announcements
        self._history = history
        self._history_last = self._history_sample_at = self._history_model = None
        self._history_error_logged = False
        self._clock = clock or time.time
        self._loader = classifier_loader or LinearSceneClassifier.load
        self._lock = threading.RLock()
        self._stop = threading.Event()
        self._thread = None
        self._motion_thread = None
        self._mode = 'collect'
        self._audio_enabled = True
        self._resume_collection = False
        self._state = 'unknown'
        self._error = None
        self._confidence = self._reference_rms = self._inference_ms = None
        self._raw_confidence = None
        self._probabilities = {}
        self._raw_model_state = self._candidate_state = self._view_match = None
        self._assessment_note = self._decision_basis = None
        self._door_state = self._door_confidence = self._door_view_match = None
        self._pipeline_stage = self._clearance_evaluated = self._clearance_assessment = None
        self._clearance_score = self._clearance_threshold = self._clearance_score_kind = None
        self._frame_timestamp = self._last_processed = None
        self._clear_count = 0
        self._clear_started = None
        self._recovering_clear = False
        self._generation = 0
        self._model = None
        self._motion = None
        self._decoded = None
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
                if self._history is None:
                    from detection_history import DetectionHistory
                    self._history = DetectionHistory(self.data_dir/'detection-history.sqlite3')
                    self._record_history_model_locked()
                self._thread = threading.Thread(target=self._run, name='scene-detector', daemon=True)
                self._thread.start()
                self._motion_thread = threading.Thread(target=self._watch_motion, name='door-motion', daemon=True)
                self._motion_thread.start()

    def close(self):
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=10)
        if self._motion_thread is not None:
            self._motion_thread.join(timeout=3)
        try:
            if self.cues is not None:
                self.cues.close()
        finally:
            if self._history is not None and not self._history.close():
                LOG.warning('Detection history did not finish draining during shutdown')

    def _unknown_locked(self, message=None, *, preserve_prediction=False):
        self._clear_count = 0
        self._clear_started = None
        self._state = 'unknown'
        self._error = message
        self._assessment_note = self._decision_basis = None
        if not preserve_prediction:
            self._raw_model_state = self._candidate_state = self._view_match = None
            self._door_state = self._door_confidence = self._door_view_match = None
            self._raw_confidence = self._confidence = None
            self._pipeline_stage = self._clearance_evaluated = self._clearance_assessment = None
            self._clearance_score = self._clearance_threshold = self._clearance_score_kind = None
        if self.cues is not None:
            self.cues.set_state('unknown')

    def _motion_unknown_locked(self):
        self._unknown_locked('Door motion detected. Waiting for the view to settle.', preserve_prediction=True)
        self._door_view_match = False
        self._decision_basis = 'door_motion'

    def _record_history_locked(self, source, jpeg=None, timestamp=None, prediction=None):
        if self._history is None:
            return
        motion = self._motion
        moving = None if motion is None else motion.moving
        key = (self._mode, self._state, self._raw_model_state, self._door_state,
               self._decision_basis, self._pipeline_stage, self._error, moving, self._history_model)
        prior = self._history_last
        now = self._clock()
        sample = (source == 'classification' and (self._history_sample_at is None
                  or not 0 <= now - self._history_sample_at < HISTORY_SAMPLE_SECONDS))
        if key == prior and not sample:
            return
        prediction = prediction or {}
        details = {
            'kind': 'change' if key != prior else 'sample', 'source': source,
            'frame_role': ('motion' if source == 'motion' else 'classifier') if jpeg is not None else None,
            'rotation_degrees': INPUT['rotation_degrees'] if jpeg is not None else None,
            'operation_mode': self._mode, 'previous_state': prior[1] if prior is not None else None,
            'previous_raw_model_state': prior[2] if prior is not None else None,
            'state': self._state, 'door_state': self._door_state, 'raw_model_state': self._raw_model_state,
            'candidate_state': self._candidate_state, 'can_close': {'open_clear': True, 'open_blocked': False}.get(self._state),
            'confidence': self._confidence, 'raw_confidence': self._raw_confidence,
            'probabilities': dict(self._probabilities), 'classification_frame_at': self._frame_timestamp,
            'decision_basis': self._decision_basis, 'pipeline_stage': self._pipeline_stage,
            'assessment_note': self._assessment_note, 'error': self._error,
            'door_motion': None if motion is None else {'active': moving, 'score': motion.score},
            'prediction_state': prediction.get('state'), 'rejection_reason': prediction.get('rejection_reason'),
            'clearance_adjusted': prediction.get('clearance_adjusted'), 'clearance_score': self._clearance_score,
            'clearance_threshold': self._clearance_threshold, 'inference_ms': self._inference_ms,
            'model': self._history_model,
        }
        try:
            if self._history.offer(jpeg, details, captured_at=timestamp):
                self._history_last = key
                if jpeg is not None:
                    self._history_sample_at = now
        except Exception:
            # Diagnostics cannot interrupt a safety-status update or audio cue.
            if not self._history_error_logged:
                LOG.exception('Could not queue detection history')
                self._history_error_logged = True

    def _unavailable_locked(self, message):
        self._unknown_locked(message)
        self._record_history_locked('unavailable')

    def _record_history_model_locked(self):
        metadata = self._model.metadata() if self._model is not None else {}
        self._history_model = {name: metadata[name] for name in ('model_id', 'onnx_sha256', 'runtime_sha256')
                               if name in metadata}
        self._record_history_locked('model_loaded')

    def _decoded_frame(self, generation, timestamp, jpeg):
        key = generation, timestamp
        with self._lock:
            entry = self._decoded
            if entry is not None and entry[0] == key and entry[1].jpeg == jpeg:
                return entry[1]
            frame = DecodedFrame(jpeg)
            if generation == self._generation and (entry is None or entry[0] <= key):
                self._decoded = key, frame
            return frame

    def _update_motion(self, motion, generation, jpeg, timestamp, *, frame=None):
        with self._lock:
            if motion.last_observed is not None and timestamp <= motion.last_observed:
                return
            shared = callable(getattr(self._model, 'predict_frame', None))
        if shared and frame is None:
            frame = self._decoded_frame(generation, timestamp, jpeg)
        features = motion.frame_features(frame) if frame is not None else motion.features(jpeg)
        with self._lock:
            if generation != self._generation or self._mode != 'detect':
                return
            if motion.observe(timestamp, features) and self._state in ('open_clear', 'closed'):
                self._motion_unknown_locked()
                self._record_history_locked('motion', jpeg, timestamp)

    def _watch_motion(self):
        while not self._stop.wait(.25):
            try:
                with self._lock:
                    if self._mode != 'detect' or self._motion is None:
                        continue
                    motion, generation = self._motion, self._generation
                camera = self.camera.status()
                if not camera.get('connected') or camera.get('rotation_degrees') != INPUT['rotation_degrees']:
                    continue
                jpeg, timestamp = self.camera.latest()
                if jpeg and isinstance(timestamp, (int, float)) and -.5 <= self._clock() - timestamp <= MAX_FRAME_AGE:
                    self._update_motion(motion, generation, jpeg, timestamp)
            except Exception:
                LOG.exception('Door motion observation failed')

    def set_mode(self, mode, *, return_status=True):
        # Persistence and collector mutation still perform their own synchronous
        # IO. HTTP callers skip only the unrelated post-mutation device reads.
        if mode not in ('collect', 'detect'):
            raise ValueError('Operating mode must be collect or detect.')
        with self._lock:
            if mode == self._mode:
                return self.status() if return_status else None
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
            if self._motion is not None:
                self._motion.reset_history()
            self._last_processed = self._frame_timestamp = None
            self._recovering_clear = False
            self._confidence = self._reference_rms = self._inference_ms = None
            self._probabilities = {}
            self._unknown_locked(None)
            self._sync_audio()
            self._record_history_locked('mode_change')
        return self.status() if return_status else None

    def set_audio_enabled(self, enabled, *, return_status=True):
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
        return self.status() if return_status else None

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
            self._recovering_clear = False
            if self._motion is not None:
                self._motion.reset_history()
            self._unknown_locked(message if self._mode == 'detect' else None)
            self._record_history_locked('settings_changed')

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
            motion = getattr(model, 'motion_guard', None)
            self._motion = DoorMotion(motion['threshold']) if motion is not None else None
            self._model_signature = signature
            self._generation += 1
            self._last_processed = None
            self._recovering_clear = False
            self._unknown_locked(error if self._mode == 'detect' else None)
            if self._history is not None:
                self._record_history_model_locked()

    def _observe_once(self):
        self._reload_model()
        with self._lock:
            if self._mode != 'detect':
                return
            model, motion, generation = self._model, self._motion, self._generation
        if model is None:
            with self._lock:
                self._unavailable_locked(self._model_error)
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
                self._unavailable_locked('Waiting for a fresh camera frame.')
            return
        if before != after or after != INPUT['rotation_degrees']:
            with self._lock:
                self._unavailable_locked('Camera rotation differs from model calibration.')
            return
        with self._lock:
            if timestamp == self._last_processed:
                return
        started = time.monotonic()
        predict_frame = getattr(model, 'predict_frame', None)
        frame = self._decoded_frame(generation, timestamp, jpeg) if motion is not None and callable(predict_frame) else None
        if motion is not None:
            self._update_motion(motion, generation, jpeg, timestamp, frame=frame)
        prediction = (predict_frame(frame, rotation_degrees=after) if frame is not None
                      else model.predict(jpeg, rotation_degrees=after))
        elapsed = (time.monotonic() - started) * 1000
        with self._lock:
            if generation != self._generation or self._mode != 'detect':
                return
            self._last_processed = self._frame_timestamp = timestamp
            self._inference_ms = elapsed
            self._confidence = prediction['confidence']
            self._raw_confidence = self._confidence
            self._probabilities = dict(prediction['probabilities'])
            self._reference_rms = prediction['reference_rms']
            state = prediction['state']
            self._raw_model_state = prediction.get('raw_scene_state', state)
            self._candidate_state = prediction.get('candidate_state')
            self._view_match = prediction.get('view_match')
            self._door_state = prediction.get('door_state')
            self._door_confidence = prediction.get('door_confidence')
            self._door_view_match = prediction.get('door_view_match')
            self._pipeline_stage = prediction.get('pipeline_stage')
            self._clearance_evaluated = prediction.get('clearance_evaluated')
            self._clearance_assessment = prediction.get('clearance_assessment')
            self._clearance_score = prediction.get('clearance_score')
            self._clearance_threshold = prediction.get('clearance_threshold')
            self._clearance_score_kind = prediction.get('clearance_score_kind')
            self._assessment_note = self._decision_basis = None
            if self._clock() - timestamp > MAX_FRAME_AGE:
                self._unknown_locked('Camera frame became stale during inference.')
                self._record_history_locked('classification', jpeg, timestamp, prediction)
                return
            # An unfamiliar open-door view can contain a person or other novel
            # obstruction even when the candidate class is clear. Warn that
            # clearance is unconfirmed; never bypass the clear acceptance gate.
            # Keep the raw model rejection visible in status.
            threshold = getattr(model, 'min_confidence', None)
            conservative_block = (state == 'unknown'
                                  and prediction.get('rejection_reason') == 'unfamiliar_view'
                                  and prediction.get('candidate_state') in ('open_clear', 'open_blocked')
                                  and prediction.get('view_match') is False
                                  and isinstance(threshold, (int, float)) and not isinstance(threshold, bool)
                                  and math.isfinite(threshold) and .5 <= threshold <= 1
                                  and isinstance(self._confidence, (int, float))
                                  and not isinstance(self._confidence, bool)
                                  and math.isfinite(self._confidence)
                                  and threshold <= self._confidence <= 1)
            model_error = prediction.get('error')
            has_door_model = prediction.get('door_model_available') is True
            door_threshold = prediction.get('door_min_confidence')
            door_valid = (has_door_model and self._door_state in ('open', 'closed')
                          and self._door_view_match is True
                          and prediction.get('rejection_reason') != 'invalid_frame'
                          and isinstance(door_threshold, (int, float)) and not isinstance(door_threshold, bool)
                          and math.isfinite(door_threshold) and .5 <= door_threshold <= 1
                          and isinstance(self._door_confidence, (int, float))
                          and not isinstance(self._door_confidence, bool)
                          and math.isfinite(self._door_confidence)
                          and door_threshold <= self._door_confidence <= 1)
            if getattr(model, 'clearance_enabled', True) is False:
                conservative_block = False
                if not (door_valid and self._door_state == 'closed'):
                    reason = getattr(model, 'clearance_disabled_reason', None) or 'Obstacle detection is disabled pending verification.'
                    self._unknown_locked(reason,
                                         preserve_prediction=prediction.get('rejection_reason') != 'invalid_frame')
                    self._confidence = None
                    self._assessment_note = reason
                    self._decision_basis = 'clearance_disabled'
                    self._record_history_locked('classification', jpeg, timestamp, prediction)
                    return
            if has_door_model:
                if door_valid and self._door_state == 'closed':
                    # Door position is independent of parked-vehicle appearance.
                    state, conservative_block = 'closed', False
                    self._confidence = self._door_confidence
                    self._decision_basis = 'door_model'
                elif door_valid and self._door_state == 'open':
                    if state not in ('open_clear', 'open_blocked') or self._view_match is not True:
                        state, conservative_block = 'open_blocked', True
                elif not conservative_block:
                    state = 'unknown'
                    model_error = 'Door position could not be confirmed.'
            if conservative_block:
                state = 'open_blocked'
                if prediction.get('rejection_reason') == 'clearance_error':
                    self._assessment_note = ('Door is open, but the clear-path check failed. '
                                             'Clearance is not confirmed. Check the live view.')
                elif prediction.get('rejection_reason') == 'not_clear':
                    self._assessment_note = ('Door is open, but the view does not match a learned clear scene. '
                                             'Clearance is not confirmed. Check the live view.')
                elif door_valid and self._door_state == 'open' and self._view_match is True:
                    self._assessment_note = ('Door is open, but clearance cannot be confirmed. '
                                             'Check the live view.')
                elif prediction.get('candidate_state') == 'open_clear' or (
                        door_valid and self._door_state == 'open'):
                    self._assessment_note = ('Door appears open, but this view differs from training. '
                                             'Clearance cannot be confirmed.')
                else:
                    self._assessment_note = ('Possible obstruction; this view differs from training. '
                                             'Check the live view.')
                self._decision_basis = 'conservative_obstruction'
            motion_blocks_result = motion is not None and (motion.moving or (
                motion.last_movement is not None and timestamp <= motion.last_movement))
            if motion_blocks_result and state in ('open_clear', 'closed'):
                self._motion_unknown_locked()
            elif state == 'open_clear':
                if self._clear_count == 0:
                    self._clear_started = timestamp
                self._clear_count += 1
                recovery_pending = (self._recovering_clear
                                    and timestamp - self._clear_started < CLEAR_RECOVERY_SECONDS)
                if recovery_pending and self._state == 'open_blocked':
                    # Keep withdrawing permission through a short burst of Clear
                    # predictions. A new blocked observation resets the interval.
                    self._error = None
                    self._assessment_note = 'Waiting for a stable clear doorway.'
                    self._decision_basis = 'clear_recovery'
                elif recovery_pending or self._clear_count < CLEAR_SAMPLES:
                    self._state = 'unknown'
                    self._error = 'Confirming a clear doorway with fresh frames.'
                else:
                    self._state, self._error = state, None
                    self._decision_basis = 'model_match'
                    self._recovering_clear = False
            elif state in ('closed', 'open_blocked'):
                if state == 'closed':
                    self._recovering_clear = False
                elif self._state == 'open_clear':
                    self._recovering_clear = True
                self._clear_count = 0
                self._clear_started = None
                self._state, self._error = state, None
                if not conservative_block and self._decision_basis is None:
                    self._decision_basis = 'model_match'
            else:
                self._unknown_locked(model_error or 'Model could not determine the doorway state.',
                                     preserve_prediction=prediction.get('rejection_reason') != 'invalid_frame')
            if self.cues is not None:
                self.cues.set_state(self._state)
            self._record_history_locked('classification', jpeg, timestamp, prediction)

    def _run(self):
        while not self._stop.is_set():
            started = time.monotonic()
            try:
                self._observe_once()
            except Exception:
                LOG.exception('Scene detection failed')
                with self._lock:
                    self._unavailable_locked('Detection failed; check the service log.')
            elapsed = time.monotonic()-started
            # Leave CPU idle time when the measured inference permits it.
            # Budget for two inference durations plus camera publication age;
            # slow backends retain the short pause instead of aging past 3 s.
            nominal = .5 if elapsed >= .5 else .5-elapsed
            fresh_budget = MAX_FRAME_AGE-.6-2*elapsed
            self._stop.wait(max(.05, min(nominal, fresh_budget)))

    def status(self):
        now = self._clock()
        camera = self.camera.status()
        # A delayed external audio read must not retain the mutation lock.
        audio = self.cues.status() if self.cues is not None else {'available': False}
        rotation = camera.get('rotation_degrees')
        with self._lock:
            age = max(0.0, now - self._frame_timestamp) if self._frame_timestamp is not None else None
            if self._mode == 'detect':
                if camera.get('connected') is False:
                    self._unavailable_locked('Waiting for a fresh camera frame.')
                elif rotation != INPUT['rotation_degrees']:
                    self._unavailable_locked('Camera rotation differs from model calibration.')
                elif age is not None and age > MAX_FRAME_AGE:
                    self._unavailable_locked('Waiting for a fresh camera frame.')
            model = self._model.metadata() if self._model is not None else {
                'available': False, 'error': self._model_error}
            clearance_enabled = getattr(self._model, 'clearance_enabled', True) if self._model is not None else False
            disabled_reason = getattr(self._model, 'clearance_disabled_reason', None) if self._model is not None else self._model_error
            if (clearance_enabled is False and self._state != 'unknown'
                    and not (self._state == 'closed' and self._door_state == 'closed'
                             and self._door_view_match is True)):
                self._unknown_locked(disabled_reason or 'Obstacle detection is disabled pending verification.',
                                     preserve_prediction=True)
                self._confidence = None
                self._assessment_note = disabled_reason
                self._decision_basis = 'clearance_disabled'
                self._record_history_locked('clearance_disabled')
            return {'operation_mode': self._mode, 'state': self._state,
                    'clearance_enabled': clearance_enabled, 'clearance_disabled_reason': disabled_reason,
                    'can_close': True if self._state == 'open_clear' else
                                 False if self._state == 'open_blocked' else None,
                    'confidence': self._confidence, 'raw_confidence': self._raw_confidence,
                    'probabilities': dict(self._probabilities),
                    'raw_model_state': self._raw_model_state, 'candidate_state': self._candidate_state,
                    'view_match': self._view_match, 'assessment_note': self._assessment_note,
                    'decision_basis': self._decision_basis,
                    'door_state': self._door_state, 'door_confidence': self._door_confidence,
                    'door_view_match': self._door_view_match,
                    'pipeline_stage': self._pipeline_stage, 'clearance_evaluated': self._clearance_evaluated,
                    'door_motion': None if self._motion is None else
                    {'active': self._motion.moving, 'score': self._motion.score},
                    'clearance_assessment': self._clearance_assessment,
                    'clearance_score': self._clearance_score, 'clearance_threshold': self._clearance_threshold,
                    'clearance_score_kind': self._clearance_score_kind,
                    'reference_rms': self._reference_rms, 'frame_age_seconds': age,
                    'frame_timestamp': datetime.fromtimestamp(self._frame_timestamp, timezone.utc).isoformat()
                    if self._frame_timestamp is not None else None,
                    'inference_ms': self._inference_ms, 'model': model, 'error': self._error,
                    'audio_enabled': self._audio_enabled,
                    'audio': audio}
