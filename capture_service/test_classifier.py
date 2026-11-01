import copy
from io import BytesIO
import json
from pathlib import Path
import tempfile
import unittest

import numpy as np
from PIL import Image

from classifier import CLASSES, FEATURE_COUNT, FEATURE_SCHEMA, INPUT, LinearSceneClassifier, extract_features


def jpeg(color=(50, 100, 150), size=(720, 1280)):
    stream = BytesIO()
    Image.new('RGB', size, color).save(stream, 'JPEG')
    return stream.getvalue()


def model_payload():
    return {'schema_version': 1, 'feature_schema': FEATURE_SCHEMA, 'classes': list(CLASSES),
            'input': dict(INPUT), 'model_id': 'unit-test', 'trained_at': '2026-11-01T00:00:00Z',
            'scene_id': 'fixture', 'mean': [0.] * FEATURE_COUNT, 'scale': [1.] * FEATURE_COUNT,
            'weights': [[0.] * FEATURE_COUNT for _ in range(3)], 'bias': [0., 8., 0.],
            'references': [extract_features(jpeg()).tolist()],
            'thresholds': {'min_confidence': .8, 'max_reference_rms': .05},
            'training': {'prototype': True}}


class ClassifierTests(unittest.TestCase):
    def test_optional_embedded_head_loads_with_detached_metadata_and_legacy_still_works(self):
        from door_state import FEATURE_SCHEMA as DOOR_SCHEMA, FEATURE_COUNT as DOOR_FEATURES, ROI, extract_door_features
        payload = model_payload()
        self.assertFalse(LinearSceneClassifier.from_dict(payload).metadata()['door_model']['available'])
        reference = extract_door_features(jpeg()).tolist()
        payload['door_model'] = {
            'schema_version': 1, 'feature_schema': DOOR_SCHEMA, 'classes': ['closed', 'open'],
            'input': dict(INPUT), 'roi': list(ROI), 'mean': [0.] * DOOR_FEATURES,
            'scale': [1.] * DOOR_FEATURES, 'weights': [0.] * DOOR_FEATURES, 'bias': -8.,
            'references': [reference, reference], 'reference_labels': [0, 1],
            'thresholds': {'min_confidence': .9, 'max_reference_rms_by_class': {'closed': .1, 'open': .1}},
            'model_id': 'fixture-door', 'trained_at': '2026-11-01T00:00:00Z', 'training': {}}
        classifier = LinearSceneClassifier.from_dict(payload)
        self.assertTrue(classifier.metadata()['door_model']['available'])
        result = classifier.predict(jpeg(), rotation_degrees=90)
        self.assertTrue(result['door_model_available'])
        self.assertEqual(result['door_state'], 'closed')
        self.assertGreater(result['door_confidence'], .99)
        self.assertTrue(result['door_view_match'])

    def test_optional_door_head_gets_only_valid_calibrated_frames(self):
        class FakeDoor:
            min_confidence = .9
            calls = 0
            def predict(self, data, *, rotation_degrees):
                self.calls += 1
                return {'state': 'closed', 'confidence': .99, 'view_match': True}
        classifier = LinearSceneClassifier.from_dict(model_payload())
        classifier.door_model = FakeDoor()
        result = classifier.predict(jpeg(), rotation_degrees=90)
        self.assertEqual(result['door_state'], 'closed')
        self.assertTrue(result['door_view_match'])
        self.assertEqual(result['door_confidence'], .99)
        for data, rotation in [(jpeg(), 270), (jpeg(size=(1280, 720)), 90), (b'invalid', 90)]:
            result = classifier.predict(data, rotation_degrees=rotation)
            self.assertEqual(result['state'], 'unknown')
            self.assertEqual(result['door_state'], 'unknown')
            self.assertIsNone(result['door_confidence'])
        self.assertEqual(classifier.door_model.calls, 1)

    def test_features_deterministic_shape_and_color_gradient_layout(self):
        features = extract_features(jpeg())
        self.assertEqual(features.shape, (FEATURE_COUNT,))
        np.testing.assert_array_equal(features, extract_features(jpeg()))
        np.testing.assert_allclose(features[1344:], 0., atol=1e-12)

    def test_predict_and_safe_abstention_for_changed_view(self):
        classifier = LinearSceneClassifier.from_dict(model_payload())
        result = classifier.predict(jpeg(), rotation_degrees=90)
        self.assertEqual(result['state'], 'open_clear')
        self.assertGreater(result['confidence'], .99)
        self.assertEqual(result['candidate_state'], 'open_clear')
        self.assertIs(result['view_match'], True)
        self.assertIsNone(result['rejection_reason'])
        self.assertAlmostEqual(sum(result['probabilities'].values()), 1.)
        self.assertEqual(classifier.predict(jpeg((255, 0, 0)), rotation_degrees=90)['state'], 'unknown')

    def test_orientation_dimensions_and_corrupt_frame_abstain(self):
        classifier = LinearSceneClassifier.from_dict(model_payload())
        for data, rotation in [(jpeg(), 270), (jpeg(size=(1280, 720)), 90), (b'bad jpeg', 90)]:
            result = classifier.predict(data, rotation_degrees=rotation)
            self.assertEqual(result['state'], 'unknown')
            self.assertIsNone(result['confidence'])
            self.assertTrue(result['error'])
            self.assertIsNone(result['candidate_state'])
            self.assertIs(result['view_match'], False)
            self.assertEqual(result['rejection_reason'], 'invalid_frame')

    def test_unfamiliar_view_retains_candidate_without_accepting_it(self):
        payload = model_payload()
        payload['bias'] = [0., 0., 8.]
        result = LinearSceneClassifier.from_dict(payload).predict(jpeg((255, 0, 0)), rotation_degrees=90)
        self.assertEqual(result['state'], 'unknown')
        self.assertEqual(result['candidate_state'], 'open_blocked')
        self.assertIs(result['view_match'], False)
        self.assertEqual(result['rejection_reason'], 'unfamiliar_view')

    def test_low_confidence_abstains(self):
        payload = model_payload()
        payload['bias'] = [0, 0, 0]
        self.assertEqual(LinearSceneClassifier.from_dict(payload).predict(jpeg(), rotation_degrees=90)['state'], 'unknown')

    def test_model_rejects_mapping_shapes_nonfinite_and_invalid_scale(self):
        changes = [('classes', list(reversed(CLASSES))), ('bias', [0, float('nan'), 0]),
                   ('weights', [[0]]), ('references', []), ('schema_version', True),
                   ('input', {**INPUT, 'rotation_degrees': 270})]
        for key, value in changes:
            with self.subTest(key=key):
                payload = model_payload()
                payload[key] = value
                with self.assertRaises(ValueError):
                    LinearSceneClassifier.from_dict(payload)
        payload = model_payload()
        payload['scale'][0] = 0
        with self.assertRaises(ValueError):
            LinearSceneClassifier.from_dict(payload)

    def test_json_roundtrip_and_metadata_detached_from_caller(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'model.json'
            path.write_text(json.dumps(model_payload()), encoding='utf-8')
            classifier = LinearSceneClassifier.load(path)
            first = classifier.metadata()
            first['training']['prototype'] = False
            self.assertTrue(classifier.metadata()['training']['prototype'])


if __name__ == '__main__':
    unittest.main()
