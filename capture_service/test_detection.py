import json
from pathlib import Path
import tempfile
import threading
import time
import unittest
from unittest.mock import Mock, patch
from urllib.error import HTTPError
from urllib.request import Request, urlopen

import numpy as np

from detection import DetectionManager, MAX_FRAME_AGE


class DetectionCadenceTests(unittest.TestCase):
    def test_readable_fp32_inference_leaves_cpu_idle_within_freshness_budget(self):
        for elapsed, expected in [(.9,.5),(1.,.4),(1.1,.2)]:
            detector = object.__new__(DetectionManager)
            detector._stop = Mock()
            detector._stop.is_set.side_effect = [False,True]
            detector._observe_once = lambda: None
            with patch('detection.time.monotonic',side_effect=[0.,elapsed]):
                detector._run()
            pause = detector._stop.wait.call_args.args[0]
            self.assertAlmostEqual(pause,expected)
            self.assertLess(2*elapsed+pause+1/3,MAX_FRAME_AGE)

    def test_slow_inference_does_not_add_half_second_of_result_age(self):
        detector = object.__new__(DetectionManager)
        clock = [0.]
        detector._stop = Mock()
        detector._stop.is_set.side_effect = [False, True]
        def observe():
            clock[0] += 1.4
        detector._observe_once = observe
        with patch('detection.time.monotonic', side_effect=lambda: clock[0]):
            detector._run()
        detector._stop.wait.assert_called_once_with(.05)
        # A prior 1.4-second result stays within the existing three-second
        # cutoff until the next result, including the bounded idle wait.
        self.assertLess(2*1.4+detector._stop.wait.call_args.args[0], 3.)

    def test_fast_observation_keeps_a_bounded_polling_interval(self):
        detector = object.__new__(DetectionManager)
        clock = [0.]
        detector._stop = Mock()
        detector._stop.is_set.side_effect = [False, True]
        def observe():
            clock[0] += .1
        detector._observe_once = observe
        with patch('detection.time.monotonic', side_effect=lambda: clock[0]):
            detector._run()
        detector._stop.wait.assert_called_once_with(.4)


class FakeCamera:
    rotation = 90
    timestamp = 1000.
    data = b'fixture'
    connected = True

    def latest(self):
        return self.data, self.timestamp

    def status(self):
        return {'rotation_degrees': self.rotation, 'connected': self.connected}


class FakeManager:
    def __init__(self, running=True):
        self.camera, self.running = FakeCamera(), running

    def status(self):
        return {'capture': {'running': self.running}}

    def start(self, settings=None):
        self.running = True

    def stop(self):
        self.running = False


class FakeCues:
    def __init__(self):
        self.states = []

    def set_state(self, state):
        self.states.append(state)

    def set_enabled(self, value):
        self.enabled = value

    def set_active(self, value):
        self.active = value

    def status(self):
        return {'available': True}

    def close(self):
        pass


class FakeModel:
    state = 'open_clear'
    callback = None
    min_confidence = .8
    confidence = .99
    candidate_state = None
    view_match = True
    rejection_reason = None
    door_model_available = False
    door_state = None
    door_confidence = None
    door_view_match = False
    door_min_confidence = .9
    clearance_enabled = True
    clearance_disabled_reason = None

    def predict(self, data, *, rotation_degrees):
        if self.callback:
            self.callback()
        return {'state': self.state, 'confidence': self.confidence,
                'probabilities': {self.state: self.confidence},
                'reference_rms': .01, 'error': 'Uncertain view' if self.state == 'unknown' else None,
                'candidate_state': self.candidate_state or self.state,
                'view_match': self.view_match, 'rejection_reason': self.rejection_reason,
                'door_model_available': self.door_model_available, 'door_state': self.door_state,
                'door_confidence': self.door_confidence, 'door_view_match': self.door_view_match,
                'door_min_confidence': self.door_min_confidence}

    def metadata(self):
        return {'available': True, 'model_id': 'fixture', 'clearance_enabled': self.clearance_enabled,
                'clearance_disabled_reason': self.clearance_disabled_reason}


class DetectionTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.path = Path(self.directory.name)
        (self.path / 'models').mkdir()
        (self.path / 'models' / 'active.json').write_text('{}')
        self.manager, self.cues, self.model = FakeManager(), FakeCues(), FakeModel()
        self.now = 1000.
        self.detector = DetectionManager(self.manager, self.path, self.cues,
                                        clock=lambda: self.now, classifier_loader=lambda _: self.model)

    def tearDown(self):
        self.detector.close()
        self.directory.cleanup()

    def fresh(self):
        self.now += .5
        self.manager.camera.timestamp = self.now
        self.detector._observe_once()
        return self.detector.status()

    def test_installing_model_does_not_enable_detection(self):
        self.assertEqual(self.detector.status()['operation_mode'], 'collect')
        self.assertTrue(self.manager.running)
        self.assertFalse(self.cues.active)

    def enable_history(self):
        history = Mock()
        history.offer.return_value = True
        self.detector._history = history
        self.detector._reload_model(force=True)
        self.detector.set_mode('detect')
        history.reset_mock()
        return history

    def test_history_pairs_a_decision_with_the_processed_jpeg_and_records_closed(self):
        history = self.enable_history()
        camera = self.manager.camera
        camera.data = b'processed open view'
        self.model.state = 'open_blocked'
        self.model.callback = lambda: setattr(camera, 'data', b'newer unseen view')
        self.fresh()
        args, kwargs = history.offer.call_args
        self.assertEqual(args[0], b'processed open view')
        self.assertEqual(kwargs['captured_at'], self.now)
        self.assertEqual(args[1]['classification_frame_at'], self.now)
        self.assertEqual(args[1]['state'], 'open_blocked')
        self.assertEqual(args[1]['previous_state'], 'unknown')
        self.assertEqual(args[1]['model']['model_id'], 'fixture')

        self.model.callback = None
        self.model.state = 'closed'
        camera.data = b'actual closed view'
        self.fresh()
        args, kwargs = history.offer.call_args
        self.assertEqual(args[0], camera.data)
        self.assertEqual(args[1]['state'], 'closed')
        self.assertEqual(args[1]['previous_state'], 'open_blocked')
        self.assertEqual(args[1]['frame_role'], 'classifier')
        self.assertEqual(kwargs['captured_at'], self.now)

    def test_history_samples_steady_frames_and_records_disconnect_without_an_image(self):
        history = self.enable_history()
        self.model.state = 'closed'
        self.fresh()
        history.reset_mock()
        self.fresh()
        self.fresh()
        history.offer.assert_not_called()
        self.now += 61
        self.fresh()
        self.assertEqual(history.offer.call_args.args[1]['kind'], 'sample')

        self.manager.camera.connected = False
        self.detector.status()
        args, kwargs = history.offer.call_args
        self.assertIsNone(args[0])
        self.assertIsNone(kwargs['captured_at'])
        self.assertEqual(args[1]['state'], 'unknown')
        self.assertEqual(args[1]['previous_state'], 'closed')
        self.assertIn('fresh camera frame', args[1]['error'])
        history.reset_mock()
        self.detector.status()
        history.offer.assert_not_called()

    def test_history_labels_a_motion_only_frame_separately_from_classifier_evidence(self):
        history = self.enable_history()
        self.model.motion_guard = {'threshold': .19}
        self.detector._reload_model(force=True)
        self.model.state = 'closed'
        with patch('detection.DoorMotion.features', return_value=np.zeros(425)) as features:
            self.fresh()
            prior_at = self.now
            history.reset_mock()
            self.now += .5
            features.return_value = np.ones(425)
            self.detector._update_motion(self.detector._motion, self.detector._generation, b'motion view', self.now)
        args, kwargs = history.offer.call_args
        self.assertEqual(args[0], b'motion view')
        self.assertEqual(args[1]['previous_state'], 'closed')
        self.assertEqual(args[1]['state'], 'unknown')
        self.assertEqual(args[1]['frame_role'], 'motion')
        self.assertEqual(args[1]['classification_frame_at'], prior_at)
        self.assertEqual(kwargs['captured_at'], self.now)

    def test_history_sink_failure_does_not_change_the_detection_result(self):
        history = self.enable_history()
        history.offer.side_effect = OSError('injected history failure')
        self.model.state = 'open_blocked'
        with self.assertLogs('detection', level='ERROR') as messages:
            self.assertEqual(self.fresh()['state'], 'open_blocked')
            self.assertEqual(self.fresh()['state'], 'open_blocked')
        self.assertEqual(len(messages.records), 1)

    def test_motion_withdraws_clear_before_inference_and_requires_reconfirmation(self):
        self.model.motion_guard = {'threshold': .19}
        self.detector._reload_model(force=True)
        self.detector.set_mode('detect')
        with patch('detection.DoorMotion.features', return_value=np.zeros(425)) as features:
            self.fresh()
            self.fresh()
            self.assertTrue(self.fresh()['can_close'])
            features.return_value = np.ones(425)
            self.model.callback = lambda: self.assertIsNone(self.detector.status()['can_close'])
            moving = self.fresh()
            self.model.callback = None
            self.assertEqual(moving['decision_basis'], 'door_motion')
            self.assertTrue(moving['door_motion']['active'])
            self.assertEqual(self.cues.states[-1], 'unknown')
            for _ in range(5):
                self.assertIsNone(self.fresh()['can_close'])
            self.assertTrue(self.fresh()['can_close'])

    def test_motion_seen_during_inference_blocks_older_clear_result(self):
        self.model.motion_guard = {'threshold': .19}
        self.detector._reload_model(force=True)
        self.detector.set_mode('detect')
        with patch('detection.DoorMotion.features', return_value=np.zeros(425)) as features:
            self.fresh()
            self.fresh()
            self.assertTrue(self.fresh()['can_close'])

            def next_camera_frame():
                features.return_value = np.ones(425)
                self.now += .25
                self.detector._update_motion(self.detector._motion, self.detector._generation, b'new', self.now)
                self.assertIsNone(self.detector.status()['can_close'])

            self.model.callback = next_camera_frame
            status = self.fresh()
            self.assertIsNone(status['can_close'])
            self.assertEqual(status['decision_basis'], 'door_motion')

    def test_watcher_and_classifier_share_only_the_matching_frame(self):
        self.model.motion_guard = {'threshold': .19}
        self.model.predict_frame = Mock(side_effect=lambda frame, rotation_degrees: self.model.predict(
            frame.jpeg, rotation_degrees=rotation_degrees))
        self.detector._reload_model(force=True)
        self.detector.set_mode('detect')

        def watch(jpeg, timestamp):
            self.detector._update_motion(self.detector._motion, self.detector._generation, jpeg, timestamp)

        with patch('detection.DoorMotion.frame_features', return_value=np.zeros(425)) as features:
            for _ in range(3):
                self.now += .5
                self.manager.camera.timestamp = self.now
                watch(self.manager.camera.data, self.now)
                self.detector._observe_once()
                self.assertIs(features.call_args.args[0], self.model.predict_frame.call_args.args[0])
            self.assertIs(self.detector.status()['can_close'], True)

            def newer_motion():
                features.return_value = np.ones(425)
                self.now += .25
                watch(b'motion on next frame', self.now)

            self.model.callback = newer_motion
            status = self.fresh()
            self.assertIsNot(features.call_args.args[0], self.model.predict_frame.call_args.args[0])
            self.assertIsNone(status['can_close'])
            self.assertEqual(status['decision_basis'], 'door_motion')

    def test_three_distinct_clear_frames_required_and_repeat_does_not_count(self):
        self.detector.set_mode('detect')
        self.assertIsNone(self.fresh()['can_close'])
        for _ in range(10):
            self.detector._observe_once()
        self.assertEqual(self.detector.status()['state'], 'unknown')
        self.assertIsNone(self.fresh()['can_close'])
        self.assertIs(self.fresh()['can_close'], True)

    def test_blocked_immediately_closed_silent_and_unknown_cancel_clear(self):
        self.detector.set_mode('detect')
        self.model.state = 'open_blocked'
        self.assertIs(self.fresh()['can_close'], False)
        self.model.state = 'closed'
        status = self.fresh()
        self.assertEqual(status['state'], 'closed')
        self.assertIsNone(status['can_close'])
        self.model.state = 'unknown'
        self.assertEqual(self.fresh()['state'], 'unknown')
        self.assertEqual(self.cues.states[-1], 'unknown')

    def test_classifier_flicker_withdraws_clear_and_waits_for_stable_recovery(self):
        self.detector.set_mode('detect')
        self.fresh()
        self.fresh()
        self.assertIs(self.fresh()['can_close'], True)

        for _ in range(2):
            self.model.state = 'open_blocked'
            self.assertIs(self.fresh()['can_close'], False)
            self.model.state = 'open_clear'
            for _ in range(4):
                reading = self.fresh()
                self.assertIs(reading['can_close'], False)
                self.assertEqual(reading['decision_basis'], 'clear_recovery')
        self.assertIs(self.fresh()['can_close'], True)

    def test_closed_starts_next_opening_with_normal_clear_confirmation(self):
        self.detector.set_mode('detect')
        for _ in range(3):
            self.fresh()
        self.model.state = 'open_blocked'
        self.assertIs(self.fresh()['can_close'], False)
        self.model.state = 'closed'
        self.assertEqual(self.fresh()['state'], 'closed')
        self.model.state = 'open_clear'
        self.assertIsNone(self.fresh()['can_close'])
        self.assertIsNone(self.fresh()['can_close'])
        self.assertIs(self.fresh()['can_close'], True)

    def test_camera_stale_or_rotation_changed_immediately_invalidates_clear(self):
        self.detector.set_mode('detect')
        for _ in range(3):
            self.fresh()
        self.assertTrue(self.detector.status()['can_close'])
        self.now += 4
        self.assertIsNone(self.detector.status()['can_close'])
        for _ in range(3):
            self.fresh()
        self.assertTrue(self.detector.status()['can_close'])
        self.manager.camera.rotation = 270
        self.assertIsNone(self.detector.status()['can_close'])
        self.assertIn('rotation', self.detector.status()['error'])

    def test_disconnected_camera_cannot_keep_a_recent_clear_state(self):
        self.detector.set_mode('detect')
        for _ in range(3):
            self.fresh()
        self.manager.camera.connected = False
        self.assertIsNone(self.detector.status()['can_close'])
        self.assertEqual(self.cues.states[-1], 'unknown')

    def test_missing_model_never_claims_clear(self):
        self.detector.model_path.unlink()
        self.detector.set_mode('detect')
        status = self.fresh()
        # Model changes are polled every two seconds.
        self.now += 3
        self.detector._observe_once()
        status = self.detector.status()
        self.assertEqual(status['state'], 'unknown')
        self.assertFalse(status['model']['available'])
        self.assertIsNone(status['can_close'])

    def test_switch_restores_prior_collection_state_and_persists_muted_detection(self):
        self.detector.set_mode('detect')
        self.assertFalse(self.manager.running)
        with self.assertRaises(RuntimeError):
            self.detector.require_collection()
        self.detector.set_audio_enabled(False)
        restored = DetectionManager(self.manager, self.path, clock=lambda: self.now,
                                    classifier_loader=lambda _: self.model)
        self.assertEqual(restored.status()['operation_mode'], 'detect')
        self.assertFalse(restored.status()['audio_enabled'])
        restored.close()
        self.detector.set_mode('collect')
        self.assertTrue(self.manager.running)
        self.manager.running = False
        self.detector.set_mode('detect')
        self.detector.set_mode('collect')
        self.assertFalse(self.manager.running)

    def test_setting_change_during_inference_discards_old_prediction(self):
        self.detector.set_mode('detect')
        self.model.state = 'open_blocked'
        self.model.callback = self.detector.invalidate
        self.assertEqual(self.fresh()['state'], 'unknown')

    def test_invalid_preference_and_input_are_rejected(self):
        with self.assertRaises(ValueError):
            self.detector.set_mode('bogus')
        with self.assertRaises(ValueError):
            self.detector.set_audio_enabled(1)

    def test_controls_can_skip_status_reads_including_unchanged_mode(self):
        with patch.object(self.detector, 'status', side_effect=AssertionError('Status must not be sampled')):
            self.assertIsNone(self.detector.set_mode('collect', return_status=False))
            self.assertIsNone(self.detector.set_mode('detect', return_status=False))
            self.assertIsNone(self.detector.set_mode('detect', return_status=False))
            self.assertIsNone(self.detector.set_audio_enabled(False, return_status=False))
        self.assertEqual(self.detector.set_mode('collect')['operation_mode'], 'collect')
        self.assertTrue(self.detector.set_audio_enabled(True)['audio_enabled'])

    def test_failed_mode_preference_write_preserves_runtime_collection_and_audio(self):
        with patch.object(self.detector, '_persist_locked', side_effect=OSError('disk full')):
            with self.assertRaisesRegex(RuntimeError, 'Could not save operating mode'):
                self.detector.set_mode('detect')
        self.assertEqual(self.detector.status()['operation_mode'], 'collect')
        self.assertTrue(self.manager.running)
        self.assertFalse(self.cues.active)
        self.assertFalse(self.detector._resume_collection)
        self.detector.set_mode('detect')
        with patch.object(self.detector, '_persist_locked', side_effect=OSError('disk full')):
            with self.assertRaises(RuntimeError):
                self.detector.set_mode('collect')
        self.assertEqual(self.detector.status()['operation_mode'], 'detect')
        self.assertFalse(self.manager.running)
        self.assertTrue(self.cues.active)

    def test_failed_audio_preference_write_preserves_enabled_state(self):
        with patch.object(self.detector, '_persist_locked', side_effect=OSError('disk full')):
            with self.assertRaisesRegex(RuntimeError, 'Could not save detection sound'):
                self.detector.set_audio_enabled(False)
        self.assertTrue(self.detector.status()['audio_enabled'])
        self.assertTrue(self.cues.enabled)

    def test_collection_action_failure_restores_previous_mode_intent(self):
        original_stop = self.manager.stop
        def fail_after_stop():
            original_stop()
            raise OSError('simulated collection error')
        with patch.object(self.manager, 'stop', side_effect=fail_after_stop):
            with self.assertRaisesRegex(RuntimeError, 'Could not change operating mode'):
                self.detector.set_mode('detect')
        self.assertTrue(self.manager.running)
        self.assertEqual(self.detector.status()['operation_mode'], 'collect')
        preferences = json.loads((self.path / 'detection-settings.json').read_text())
        self.assertEqual(preferences['operation_mode'], 'collect')

    def test_mode_change_during_inference_discards_prediction_and_resumes_collection(self):
        self.detector.set_mode('detect')
        self.model.state = 'open_blocked'
        self.model.callback = lambda: self.detector.set_mode('collect')
        status = self.fresh()
        self.assertEqual(status['operation_mode'], 'collect')
        self.assertEqual(status['state'], 'unknown')
        self.assertTrue(self.manager.running)

    def test_high_confidence_unfamiliar_blocked_candidate_warns_with_explicit_uncertainty(self):
        self.detector.set_mode('detect')
        self.model.state, self.model.candidate_state = 'unknown', 'open_blocked'
        self.model.view_match, self.model.rejection_reason = False, 'unfamiliar_view'
        status = self.fresh()
        self.assertEqual(status['state'], 'open_blocked')
        self.assertIs(status['can_close'], False)
        self.assertEqual(status['raw_model_state'], 'unknown')
        self.assertEqual(status['candidate_state'], 'open_blocked')
        self.assertIs(status['view_match'], False)
        self.assertEqual(status['decision_basis'], 'conservative_obstruction')
        self.assertIn('Possible obstruction', status['assessment_note'])
        self.assertEqual(self.cues.states[-1], 'open_blocked')
        self.now += 4
        stale = self.detector.status()
        for field in ('assessment_note', 'decision_basis', 'candidate_state', 'raw_model_state', 'view_match'):
            self.assertIsNone(stale[field])
        self.assertIsNone(stale['can_close'])

    def test_unfamiliar_clear_candidate_warns_clearance_unconfirmed_and_never_plays_happy(self):
        self.detector.set_mode('detect')
        self.model.state, self.model.candidate_state = 'unknown', 'open_clear'
        self.model.view_match, self.model.rejection_reason = False, 'unfamiliar_view'
        for _ in range(3):
            status = self.fresh()
        self.assertEqual(status['state'], 'open_blocked')
        self.assertIs(status['can_close'], False)
        self.assertEqual(status['raw_model_state'], 'unknown')
        self.assertEqual(status['candidate_state'], 'open_clear')
        self.assertIs(status['view_match'], False)
        self.assertEqual(status['decision_basis'], 'conservative_obstruction')
        self.assertIn('Clearance cannot be confirmed.', status['assessment_note'])
        self.assertEqual(self.cues.states[-1], 'open_blocked')
        self.assertNotIn('open_clear', self.cues.states)

    def test_unfamiliar_closed_candidate_remains_unknown_silent(self):
        self.detector.set_mode('detect')
        self.model.state, self.model.candidate_state = 'unknown', 'closed'
        self.model.view_match, self.model.rejection_reason = False, 'unfamiliar_view'
        status = self.fresh()
        self.assertEqual(status['state'], 'unknown')
        self.assertIsNone(status['can_close'])
        self.assertIsNone(status['assessment_note'])
        self.assertNotIn('open_blocked', self.cues.states)
        self.assertNotIn('closed', self.cues.states)

    def test_low_confidence_unfamiliar_blocked_and_invalid_frames_stay_unknown(self):
        self.detector.set_mode('detect')
        self.model.state, self.model.candidate_state = 'unknown', 'open_blocked'
        self.model.view_match, self.model.rejection_reason = False, 'unfamiliar_view'
        self.model.confidence = .79
        for candidate in ('open_clear', 'open_blocked'):
            self.model.candidate_state = candidate
            self.assertEqual(self.fresh()['state'], 'unknown')
        self.model.confidence, self.model.rejection_reason = .99, 'invalid_frame'
        status = self.fresh()
        self.assertEqual(status['state'], 'unknown')
        self.assertIsNone(status['candidate_state'])
        self.assertIsNone(status['can_close'])
        self.assertNotIn('open_blocked', self.cues.states)

    def test_matched_closed_stays_silent_and_normal_blocked_has_no_uncertainty_note(self):
        self.detector.set_mode('detect')
        for state in ('open_blocked', 'closed'):
            self.model.state = state
            status = self.fresh()
            self.assertEqual(status['state'], state)
            self.assertEqual(status['decision_basis'], 'model_match')
            self.assertIsNone(status['assessment_note'])
        self.assertEqual(self.cues.states[-1], 'closed')

    def enable_door_head(self, state):
        self.model.door_model_available = True
        self.model.door_state = state
        self.model.door_confidence = .99
        self.model.door_view_match = True

    def test_independent_closed_head_overrides_full_scene_ood_empty_garage(self):
        self.detector.set_mode('detect')
        self.enable_door_head('closed')
        self.model.state, self.model.candidate_state = 'unknown', 'closed'
        self.model.view_match, self.model.rejection_reason = False, 'unfamiliar_view'
        self.model.confidence = .61
        status = self.fresh()
        self.assertEqual(status['state'], 'closed')
        self.assertEqual(status['raw_model_state'], 'unknown')
        self.assertEqual(status['door_state'], 'closed')
        self.assertEqual(status['decision_basis'], 'door_model')
        self.assertEqual(status['confidence'], .99)
        self.assertEqual(status['raw_confidence'], .61)
        self.assertIsNone(status['can_close'])
        self.assertIsNone(status['assessment_note'])
        self.assertEqual(self.cues.states[-1], 'closed')

    def test_independent_open_head_prevents_false_silent_full_scene_closed(self):
        self.detector.set_mode('detect')
        self.enable_door_head('open')
        self.model.state = 'closed'
        status = self.fresh()
        self.assertEqual(status['state'], 'open_blocked')
        self.assertEqual(status['raw_model_state'], 'closed')
        self.assertEqual(status['door_state'], 'open')
        self.assertIs(status['can_close'], False)
        self.assertEqual(status['decision_basis'], 'conservative_obstruction')
        self.assertIn('clearance cannot be confirmed', status['assessment_note'])
        self.assertNotIn('closed', self.cues.states)

    def test_open_head_warns_when_clearance_is_low_confidence_or_unfamiliar(self):
        self.detector.set_mode('detect')
        self.enable_door_head('open')
        self.model.state, self.model.candidate_state, self.model.confidence = 'unknown', 'closed', .6
        for reason, matched in [('low_confidence', True), ('unfamiliar_view', False)]:
            self.model.rejection_reason, self.model.view_match = reason, matched
            status = self.fresh()
            self.assertEqual(status['state'], 'open_blocked')
            self.assertIs(status['can_close'], False)
            self.assertEqual(status['decision_basis'], 'conservative_obstruction')

    def test_unknown_or_unmatched_head_never_accepts_full_scene_clear(self):
        self.detector.set_mode('detect')
        self.enable_door_head('unknown')
        for _ in range(3):
            self.assertIsNone(self.fresh()['can_close'])
        self.model.door_state, self.model.door_confidence = 'open', .8
        self.assertEqual(self.fresh()['state'], 'unknown')
        self.model.door_confidence, self.model.door_view_match = .99, False
        self.assertEqual(self.fresh()['state'], 'unknown')
        self.assertNotIn('open_clear', self.cues.states)

    def test_open_head_matched_clear_still_requires_three_and_stale_clears_head(self):
        self.detector.set_mode('detect')
        self.enable_door_head('open')
        for _ in range(2):
            self.assertEqual(self.fresh()['state'], 'unknown')
        self.assertTrue(self.fresh()['can_close'])
        self.now += 4
        status = self.detector.status()
        self.assertEqual(status['state'], 'unknown')
        for field in ('door_state', 'door_confidence', 'door_view_match'):
            self.assertIsNone(status[field])

    def test_invalid_frame_cannot_be_overridden_by_open_or_closed_head(self):
        self.detector.set_mode('detect')
        self.model.state, self.model.candidate_state = 'unknown', 'closed'
        self.model.rejection_reason = 'invalid_frame'
        for state in ('open', 'closed'):
            self.enable_door_head(state)
            status = self.fresh()
            self.assertEqual(status['state'], 'unknown')
            self.assertIsNone(status['can_close'])
            self.assertIsNone(status['door_state'])

    def disable_clearance(self):
        self.model.clearance_enabled = False
        self.model.clearance_disabled_reason = 'Obstacle detection failed verification; collecting more data.'

    def test_disabled_clearance_never_clears_or_warns_after_repeated_confident_predictions_and_mode_changes(self):
        self.disable_clearance()
        self.enable_door_head('open')
        for _ in range(2):
            self.detector.set_mode('detect')
            for state in ('open_clear', 'open_blocked'):
                self.model.state = state
                for _ in range(4):
                    status = self.fresh()
                    self.assertEqual(status['state'], 'unknown')
                    self.assertIsNone(status['can_close'])
                    self.assertIsNone(status['confidence'])
                    self.assertEqual(status['door_state'], 'open')
                    self.assertEqual(status['decision_basis'], 'clearance_disabled')
                    self.assertEqual(status['assessment_note'], self.model.clearance_disabled_reason)
            self.detector.set_mode('collect')
            self.assertFalse(self.detector.status()['clearance_enabled'])
            self.assertEqual(self.detector.status()['clearance_disabled_reason'], self.model.clearance_disabled_reason)
        self.assertNotIn('open_clear', self.cues.states)
        self.assertNotIn('open_blocked', self.cues.states)

    def test_disabled_clearance_still_allows_independent_validated_closed_door_silently(self):
        self.disable_clearance()
        self.enable_door_head('closed')
        self.model.state, self.model.candidate_state = 'unknown', 'open_clear'
        self.model.rejection_reason, self.model.view_match = 'unfamiliar_view', False
        self.detector.set_mode('detect')
        status = self.fresh()
        self.assertEqual(status['state'], 'closed')
        self.assertEqual(status['decision_basis'], 'door_model')
        self.assertFalse(status['clearance_enabled'])
        self.assertIsNone(status['can_close'])
        self.assertIsNone(status['assessment_note'])
        self.assertEqual(self.cues.states[-1], 'closed')

    def test_disabled_clearance_does_not_allow_legacy_closed_without_independent_head(self):
        self.disable_clearance()
        self.model.state = 'closed'
        self.detector.set_mode('detect')
        status = self.fresh()
        self.assertEqual(status['state'], 'unknown')
        self.assertEqual(status['decision_basis'], 'clearance_disabled')
        self.assertNotIn('closed', self.cues.states)

    def test_status_immediately_cancels_previous_clear_if_model_is_disabled(self):
        self.enable_door_head('open')
        self.detector.set_mode('detect')
        for _ in range(3):
            self.fresh()
        self.assertTrue(self.detector.status()['can_close'])
        self.disable_clearance()
        status = self.detector.status()
        self.assertEqual(status['state'], 'unknown')
        self.assertIsNone(status['can_close'])
        self.assertEqual(self.cues.states[-1], 'unknown')


class DetectionHTTPTests(unittest.TestCase):
    def setUp(self):
        from server import CaptureServer
        self.directory = tempfile.TemporaryDirectory()
        self.manager = FakeManager()
        self.detector = DetectionManager(self.manager, self.directory.name, clock=lambda: 1000.)
        self.server = CaptureServer(('127.0.0.1', 0), self.manager.camera, self.manager,
                                    detector=self.detector)
        self.base = 'http://127.0.0.1:' + str(self.server.server_port)
        self.thread = threading.Thread(target=self.server.serve_forever,
                                       kwargs={'poll_interval': .01}, daemon=True)
        self.thread.start()

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=2)
        self.detector.close()
        self.directory.cleanup()

    def post(self, route, payload, token=True):
        headers = {'Content-Type': 'application/json'}
        if token:
            headers['X-CSRF-Token'] = self.server.csrf_token
        request = Request(self.base + route, data=json.dumps(payload).encode(), method='POST', headers=headers)
        try:
            response = urlopen(request, timeout=3)
        except HTTPError as exc:
            response = exc
        with response:
            return response.status, json.loads(response.read())

    def test_mode_settings_and_collection_guard_through_http(self):
        code, body = self.post('/api/operation', {'mode': 'detect'})
        self.assertEqual(code, 200)
        self.assertEqual(body['detection']['state'], 'unknown')
        self.assertEqual(body['detection']['operation_mode'], 'detect')
        self.assertFalse(self.manager.running)
        code, body = self.post('/api/start', {})
        self.assertEqual(code, 409)
        self.assertIn('collection mode', body['error'])
        code, body = self.post('/api/detection/settings', {'audio_enabled': False})
        self.assertEqual(code, 200)
        self.assertFalse(body['detection']['audio_enabled'])
        code, body = self.post('/api/operation', {'mode': 'collect'})
        self.assertEqual(code, 200)
        self.assertTrue(self.manager.running)

    def test_detection_controls_reject_invalid_payload_and_missing_csrf(self):
        for route, payload in [('/api/operation', {'mode': 'detect', 'extra': True}),
                               ('/api/operation', {'mode': 'invalid'}),
                               ('/api/detection/settings', {'audio_enabled': 1})]:
            self.assertEqual(self.post(route, payload)[0], 400)
        self.assertEqual(self.post('/api/operation', {'mode': 'detect'}, token=False)[0], 403)

    def test_mode_post_and_unchanged_mode_acknowledge_persisted_change_while_camera_status_waits(self):
        entered, release = threading.Event(), threading.Event()
        original = self.manager.camera.status
        self.server.status_probe.timeout = .06
        def delayed_status():
            entered.set()
            release.wait(2)
            return original()
        try:
            with patch.object(self.manager.camera, 'status', side_effect=delayed_status):
                for mode in ('detect', 'detect'):
                    started = time.monotonic()
                    code, body = self.post('/api/operation', {'mode': mode})
                    self.assertEqual(code, 200)
                    self.assertEqual(body, {'ok': True, 'status_pending': True})
                    self.assertLess(time.monotonic()-started, .7)
                    preferences = json.loads((Path(self.directory.name)/'detection-settings.json').read_text())
                    self.assertEqual(preferences['operation_mode'], 'detect')
                    self.assertFalse(self.manager.running)
                self.assertTrue(entered.is_set())
                release.set()
                self.assertTrue(self.server.status_probe._sample.done.wait(.5))
            self.assertEqual(self.server.poll_status(timeout=.5)['detection']['operation_mode'], 'detect')
        finally:
            release.set()

    def test_audio_posts_acknowledge_persisted_changes_while_cue_status_waits(self):
        entered, release = threading.Event(), threading.Event()
        cues = FakeCues()
        def delayed_status():
            entered.set()
            release.wait(2)
            return {'available': True}
        self.detector.cues = cues
        self.server.status_probe.timeout = .06
        try:
            with patch.object(cues, 'status', side_effect=delayed_status):
                for enabled in (False, True):
                    started = time.monotonic()
                    code, body = self.post('/api/detection/settings', {'audio_enabled': enabled})
                    self.assertEqual(code, 200)
                    self.assertEqual(body, {'ok': True, 'status_pending': True})
                    self.assertLess(time.monotonic()-started, .7)
                    preferences = json.loads((Path(self.directory.name)/'detection-settings.json').read_text())
                    self.assertEqual(preferences['audio_enabled'], enabled)
                    self.assertEqual(cues.enabled, enabled)
                self.assertTrue(entered.is_set())
                release.set()
                self.assertTrue(self.server.status_probe._sample.done.wait(.5))
            self.assertTrue(self.server.poll_status(timeout=.5)['detection']['audio_enabled'])
        finally:
            release.set()


if __name__ == '__main__':
    unittest.main()
