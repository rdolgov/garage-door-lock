"""Integration gates for the optional localized obstacle model."""
import copy
import unittest

from classifier import LinearSceneClassifier
from spatial_clearance import FEATURE_SCHEMA, FEATURE_COUNT, INPUT
from test_classifier import model_payload, jpeg
from test_door_state_v2 import payload as door_payload


def composite(score):
    payload = model_payload()
    payload['door_model'] = door_payload()
    payload['clearance_model'] = {
        'schema_version': 1, 'feature_schema': FEATURE_SCHEMA, 'input': INPUT,
        'kind': 'forest', 'mean': [0.]*FEATURE_COUNT, 'scale': [1.]*FEATURE_COUNT,
        'trees': [{'feature': [-2], 'left': [-1], 'right': [-1], 'threshold': [0.],
                   'blocked_probability': [score]}],
        'thresholds': {'clear_max': .2, 'blocked_min': .5},
        'model_id': 'integration-fixture', 'trained_at': '2026-11-01', 'training': {}}
    return payload


class SpatialIntegrationTests(unittest.TestCase):
    def test_local_model_replaces_the_legacy_clearance_vote(self):
        for score, expected in [(.1, 'open_clear'), (.9, 'open_blocked'), (.35, 'unknown')]:
            classifier = LinearSceneClassifier.from_dict(composite(score))
            prediction = classifier.predict(jpeg(), rotation_degrees=90)
            self.assertEqual(prediction['state'], expected)
            self.assertEqual(prediction['legacy_scene_state'], 'open_clear')
            self.assertAlmostEqual(prediction['probabilities']['open_blocked'], score)
        self.assertEqual(prediction['rejection_reason'], 'clearance_uncertain')

    def test_new_head_cannot_bypass_disabled_clearance_or_invalid_input(self):
        payload = composite(.1)
        payload.update(clearance_enabled=False, clearance_disabled_reason='Under verification.')
        classifier = LinearSceneClassifier.from_dict(payload)
        self.assertEqual(classifier.predict(jpeg(), rotation_degrees=90)['state'], 'unknown')
        self.assertEqual(classifier.predict(jpeg(), rotation_degrees=90)['raw_scene_state'], 'open_clear')
        for data, rotation in [(jpeg(), 0), (b'bad-jpeg', 90), (jpeg(size=(1280, 720)), 90)]:
            result = classifier.predict(data, rotation_degrees=rotation)
            self.assertEqual(result['state'], 'unknown')
            self.assertEqual(result['rejection_reason'], 'invalid_frame')
            self.assertNotEqual(result['door_state'], 'closed')

    def test_requires_independent_position_and_rejects_broken_tree_or_schema(self):
        payload = composite(.1)
        del payload['door_model']
        with self.assertRaisesRegex(ValueError, 'independent'):
            LinearSceneClassifier.from_dict(payload)
        for change in ['missing', 'cycle', 'schema']:
            payload = composite(.1)
            head = payload['clearance_model']
            if change == 'missing': del head['scale']
            elif change == 'cycle': head['trees'][0].update(feature=[0], left=[0], right=[0])
            else: head['feature_schema'] = 'unrecognized'
            with self.assertRaises(ValueError):
                LinearSceneClassifier.from_dict(payload)


if __name__ == '__main__':
    unittest.main()
