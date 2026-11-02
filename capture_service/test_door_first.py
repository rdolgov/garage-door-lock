"""Real door-head routing and skipped clearance work in the two-stage model."""
import unittest
import tempfile
from pathlib import Path

from PIL import Image

from classifier import LinearSceneClassifier
from door_first import FEATURE_SCHEMA, INPUT
from test_door_state_v2 import payload as door_payload, pattern, encoded
from test_spatial_integration import composite


def payload():
    return {'schema_version': 2, 'feature_schema': FEATURE_SCHEMA, 'input': dict(INPUT),
            'model_id': 'door-first-test', 'trained_at': '2026-11-01', 'scene_id': 'fixture',
            'door_model': door_payload(), 'clearance_model': composite(.1)['clearance_model'],
            'clearance_enabled': True, 'training': {}}


class CountingClearance:
    calls = 0
    clear_max = .3
    def predict(self, data, *, rotation_degrees):
        self.calls += 1
        return {'state': 'open_clear', 'blocked_score': .1}


class DoorFirstTests(unittest.TestCase):
    def test_factory_routes_schema_two_without_legacy_global_weights(self):
        model = LinearSceneClassifier.from_dict(payload())
        self.assertEqual(model.__class__.__name__, 'DoorFirstClassifier')
        self.assertFalse(hasattr(model, 'weights'))
        self.assertEqual(model.metadata()['pipeline'], 'door_position_then_clearance')
        bad = payload(); bad['weights'] = []
        with self.assertRaises(ValueError): LinearSceneClassifier.from_dict(bad)

    def test_closed_and_unknown_never_invoke_clearance(self):
        model = LinearSceneClassifier.from_dict(payload())
        spy = CountingClearance(); model.clearance_model = spy
        closed = model.predict(encoded(pattern()), rotation_degrees=90)
        self.assertEqual(closed['state'], 'closed')
        self.assertFalse(closed['clearance_evaluated'])
        self.assertEqual(closed['pipeline_stage'], 'door_position')
        unknown = model.predict(encoded(Image.new('RGB', (720, 1280), 'gray')), rotation_degrees=90)
        self.assertEqual(unknown['state'], 'unknown')
        self.assertFalse(unknown['clearance_evaluated'])
        self.assertEqual(spy.calls, 0)

    def test_only_confirmed_open_runs_clearance_and_returns_its_vote(self):
        model = LinearSceneClassifier.from_dict(payload())
        spy = CountingClearance(); model.clearance_model = spy
        result = model.predict(encoded(pattern(True)), rotation_degrees=90)
        self.assertEqual(result['state'], 'open_clear')
        self.assertTrue(result['clearance_evaluated'])
        self.assertEqual(result['pipeline_stage'], 'clearance')
        self.assertEqual(spy.calls, 1)

    def test_disabled_clearance_keeps_door_position_but_skips_clearance(self):
        data = payload(); data.update(clearance_enabled=False, clearance_disabled_reason='Awaiting verification.')
        model = LinearSceneClassifier.from_dict(data)
        spy = CountingClearance(); model.clearance_model = spy
        self.assertEqual(model.predict(encoded(pattern()), rotation_degrees=90)['state'], 'closed')
        result = model.predict(encoded(pattern(True)), rotation_degrees=90)
        self.assertEqual(result['state'], 'unknown')
        self.assertEqual(result['door_state'], 'open')
        self.assertEqual(result['rejection_reason'], 'clearance_disabled')
        self.assertEqual(spy.calls, 0)

    def test_bad_frames_do_not_reach_either_clearance_or_clear_state(self):
        model = LinearSceneClassifier.from_dict(payload())
        spy = CountingClearance(); model.clearance_model = spy
        for data, rotation in [(b'bad-jpeg', 90), (encoded(pattern()), 0),
                               (encoded(Image.new('RGB', (1280, 720))), 90)]:
            result = model.predict(data, rotation_degrees=rotation)
            self.assertEqual(result['state'], 'unknown')
            self.assertEqual(result['rejection_reason'], 'invalid_frame')
            self.assertFalse(result['clearance_evaluated'])
        self.assertEqual(spy.calls, 0)

    def test_clear_only_mismatch_is_not_an_invented_obstacle_probability(self):
        model = LinearSceneClassifier.from_dict(payload())
        class Normality:
            def predict(self, data, *, rotation_degrees):
                return {'state': 'anomaly', 'is_clear': False, 'similarity_score': .2,
                        'clear_min': .8, 'error': None}
        model.clear_only = True; model.clearance_model = Normality()
        result = model.predict(encoded(pattern(True)), rotation_degrees=90)
        self.assertEqual(result['state'], 'unknown')
        self.assertEqual(result['rejection_reason'], 'not_clear')
        self.assertEqual(result['clearance_assessment'], 'anomaly')
        self.assertIsNone(result['confidence'])
        self.assertEqual(result['probabilities'], {})

    def test_clearance_error_keeps_confirmed_open_position_without_a_clear_vote(self):
        model = LinearSceneClassifier.from_dict(payload())
        class Broken:
            def predict(self, data, *, rotation_degrees): raise RuntimeError('backend unavailable')
        model.clearance_model = Broken()
        result = model.predict(encoded(pattern(True)), rotation_degrees=90)
        self.assertEqual(result['state'], 'unknown')
        self.assertEqual(result['door_state'], 'open')
        self.assertTrue(result['door_view_match'])
        self.assertEqual(result['pipeline_stage'], 'clearance')
        self.assertEqual(result['clearance_assessment'], 'error')
        self.assertEqual(result['rejection_reason'], 'clearance_error')
        self.assertEqual(result['probabilities'], {})

    def test_policy_requires_fresh_clear_samples_and_warns_on_not_clear_without_claiming_an_object(self):
        from detection import DetectionManager
        from test_detection import FakeManager, FakeCues
        class Normality:
            state = 'clear'
            def predict(self, data, *, rotation_degrees):
                return {'state': self.state, 'is_clear': self.state == 'clear',
                        'similarity_score': .9 if self.state == 'clear' else .2, 'clear_min': .8, 'error': None}
        model = LinearSceneClassifier.from_dict(payload())
        head = Normality(); model.clear_only = True; model.clearance_model = head
        # Metadata is frozen at construction; the substituted test head supplies
        # deterministic votes while the real door model and policy still run.
        manager, cues, clock = FakeManager(), FakeCues(), [1000.]
        manager.camera.data = encoded(pattern(True))
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary); (root/'models').mkdir(); (root/'models/active.json').write_text('{}')
            detector = DetectionManager(manager, root, cues, clock=lambda: clock[0], classifier_loader=lambda _: model)
            try:
                detector.set_mode('detect')
                for expected in ('unknown', 'unknown', 'open_clear'):
                    clock[0] += .5; manager.camera.timestamp = clock[0]
                    detector._observe_once()
                    self.assertEqual(detector.status()['state'], expected)
                self.assertIsNone(detector.status()['confidence'])
                head.state = 'anomaly'
                clock[0] += .5; manager.camera.timestamp = clock[0]
                detector._observe_once()
                result = detector.status()
                self.assertEqual(result['state'], 'open_blocked')
                self.assertFalse(result['can_close'])
                self.assertEqual(result['clearance_assessment'], 'anomaly')
                self.assertIn('does not match a learned clear scene', result['assessment_note'])
                self.assertEqual(result['decision_basis'], 'conservative_obstruction')
            finally: detector.close()


if __name__ == '__main__': unittest.main()
