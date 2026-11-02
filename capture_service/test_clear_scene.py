from io import BytesIO
import math
import unittest

import numpy as np
from PIL import Image, ImageDraw, ImageEnhance

from clear_scene import ClearSceneClassifier, MODEL_SCHEMA, FEATURE_SCHEMA, DESCRIPTOR_SCHEMA, FEATURE_COUNT, INPUT, extract_features


def encoded(image):
    stream = BytesIO(); image.save(stream, 'PNG')
    return stream.getvalue()


def pattern():
    image = Image.new('RGB', (720, 1280), 'gray')
    draw = ImageDraw.Draw(image)
    for x in range(200, 720, 36):
        draw.rectangle((x, 450, x+16, 1279), fill=(170, 170, 170))
    return image


def payload(reference=None):
    return {'schema_version': 1, 'model_schema': MODEL_SCHEMA, 'feature_schema': FEATURE_SCHEMA,
            'descriptor_schema': DESCRIPTOR_SCHEMA, 'normal_label': 'clear', 'input': dict(INPUT),
            'center': [0.] * FEATURE_COUNT, 'scale': [1.] * FEATURE_COUNT,
            'support_vectors': [(np.zeros(FEATURE_COUNT) if reference is None else reference).tolist()],
            'support_weights': [1.], 'gamma': .001, 'thresholds': {'clear_min': .8, 'anomaly_max': .6},
            'model_id': 'fixture', 'trained_at': '2026-11-01T00:00:00Z', 'training': {'fit_label': 'clear'}}


class ClearSceneTests(unittest.TestCase):
    def test_normality_is_positive_bounded_and_falls_with_feature_distance(self):
        model = ClearSceneClassifier.from_dict(payload())
        reference = np.zeros(FEATURE_COUNT)
        self.assertEqual(model.score_features(reference), 1.)
        near = reference.copy(); near[0] = 10
        far = reference.copy(); far[0] = 30
        self.assertGreater(model.score_features(near), model.score_features(far))
        self.assertAlmostEqual(model.score_features(near), math.exp(-.1))

    def test_clear_anomaly_and_uncertain_band_do_not_claim_a_physical_object(self):
        reference = extract_features(encoded(pattern()))
        model = ClearSceneClassifier.from_dict(payload(reference))
        result = model.predict(encoded(pattern()))
        self.assertEqual(result['state'], 'clear')
        self.assertTrue(result['is_clear'])
        model.clear_min, model.anomaly_max = 1., .8
        changed = pattern(); ImageDraw.Draw(changed).rectangle((240, 800, 400, 1150), fill='black')
        result = model.predict(encoded(changed))
        self.assertIn(result['state'], ('anomaly', 'unconfirmed'))
        self.assertFalse(result['is_clear'])
        self.assertIn('does not identify a physical obstacle', result['assessment_note'])

    def test_invalid_camera_inputs_never_confirm_clear(self):
        model = ClearSceneClassifier.from_dict(payload())
        for data, rotation in [(b'corrupt', 90), (encoded(pattern()), 270),
                                (encoded(Image.new('RGB', (1280, 720))), 90)]:
            result = model.predict(data, rotation_degrees=rotation)
            self.assertEqual(result['state'], 'unconfirmed')
            self.assertFalse(result['is_clear'])
            self.assertIsNone(result['similarity_score'])

    def test_schema_vectors_and_clear_only_label_validation(self):
        for field, value in [('normal_label', 'blocked'), ('schema_version', True),
                             ('support_weights', [-1.]), ('gamma', float('nan')),
                             ('thresholds', {'clear_min': .5, 'anomaly_max': .6})]:
            data = payload(); data[field] = value
            with self.assertRaises(ValueError):
                ClearSceneClassifier.from_dict(data)

    def test_metadata_declares_positive_only_semantics_and_is_detached(self):
        model = ClearSceneClassifier.from_dict(payload())
        metadata = model.metadata()
        self.assertEqual(metadata['approach'], 'clear_only')
        self.assertTrue(metadata['available'])
        self.assertTrue(metadata['requires_confirmed_open'])
        metadata['training']['fit_label'] = 'blocked'
        self.assertEqual(model.metadata()['training']['fit_label'], 'clear')


if __name__ == '__main__':
    unittest.main()
