import json
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from detection import DetectionManager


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

    def predict(self, data, *, rotation_degrees):
        if self.callback:
            self.callback()
        return {'state': self.state, 'confidence': .99, 'probabilities': {self.state: .99},
                'reference_rms': .01, 'error': 'Uncertain view' if self.state == 'unknown' else None}

    def metadata(self):
        return {'available': True, 'model_id': 'fixture'}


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


if __name__ == '__main__':
    unittest.main()
