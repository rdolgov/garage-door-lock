from io import BytesIO
import unittest

import numpy as np
from PIL import Image, ImageDraw, ImageEnhance

from spatial_clearance import FEATURE_COUNT, FEATURE_SCHEMA, INPUT, SpatialClearanceClassifier, extract_features


def encoded(image):
    stream = BytesIO(); image.save(stream, 'PNG')
    return stream.getvalue()


def pattern():
    image = Image.new('RGB', (720, 1280), (80, 80, 80))
    draw = ImageDraw.Draw(image)
    for x in range(0, 720, 30):
        draw.rectangle((x, 0, x+14, 1279), fill=(160, 160, 160))
    return image


def payload():
    return {'schema_version': 1, 'feature_schema': FEATURE_SCHEMA, 'input': dict(INPUT), 'kind': 'linear',
            'mean': [0.] * FEATURE_COUNT, 'scale': [1.] * FEATURE_COUNT,
            'weights': [0.] * FEATURE_COUNT, 'bias': 0., 'thresholds': {'clear_max': .2, 'blocked_min': .7},
            'model_id': 'fixture', 'trained_at': '2026-11-01T00:00:00Z', 'training': {}}


class SpatialTests(unittest.TestCase):
    def test_local_features_shape_determinism_and_ignored_outside_region(self):
        image = pattern()
        features = extract_features(encoded(image))
        self.assertEqual(features.shape, (FEATURE_COUNT,))
        np.testing.assert_array_equal(features, extract_features(encoded(image)))
        altered = image.copy()
        ImageDraw.Draw(altered).rectangle((0, 0, 180, 450), fill=(255, 0, 0))
        np.testing.assert_array_equal(features, extract_features(encoded(altered)))

    def test_affine_light_transform_preserves_local_structure(self):
        image = pattern()
        base = extract_features(encoded(image))
        for factor in (.7, 1.3):
            transformed = extract_features(encoded(ImageEnhance.Brightness(image).enhance(factor)))
            np.testing.assert_allclose(base, transformed, atol=.025)

    def test_linear_margin_abstains_and_invalid_inputs_never_clear(self):
        data = payload()
        model = SpatialClearanceClassifier.from_dict(data)
        self.assertEqual(model.predict(encoded(pattern()))['state'], 'unknown')
        model.bias = -8
        self.assertEqual(model.predict(encoded(pattern()))['state'], 'open_clear')
        model.bias = 8
        self.assertEqual(model.predict(encoded(pattern()))['state'], 'open_blocked')
        for frame, rotation in [(b'invalid', 90), (encoded(pattern()), 270),
                                (encoded(Image.new('RGB', (1280, 720))), 90)]:
            result = model.predict(frame, rotation_degrees=rotation)
            self.assertEqual(result['state'], 'unknown')
            self.assertIsNone(result['blocked_score'])

    def test_numpy_tree_routes_and_validates_acyclic_children(self):
        data = payload()
        data.update(kind='forest', trees=[{'feature': [0, -2, -2], 'threshold': [.5, -2., -2.],
                                          'left': [1, -1, -1], 'right': [2, -1, -1],
                                          'blocked_probability': [.5, .1, .9]}])
        model = SpatialClearanceClassifier.from_dict(data)
        features = np.zeros(FEATURE_COUNT)
        self.assertAlmostEqual(model.score_features(features), .1)
        features[0] = .8
        self.assertAlmostEqual(model.score_features(features), .9)
        data['trees'][0]['left'][0] = 0
        with self.assertRaises(ValueError):
            SpatialClearanceClassifier.from_dict(data)

    def test_schema_numerics_and_threshold_validation(self):
        for field, value in [('schema_version', True), ('weights', [0]), ('bias', float('nan')),
                             ('thresholds', {'clear_max': .8, 'blocked_min': .7})]:
            data = payload(); data[field] = value
            with self.assertRaises(ValueError):
                SpatialClearanceClassifier.from_dict(data)


if __name__ == '__main__':
    unittest.main()
