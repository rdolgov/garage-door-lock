"""Geometry/photometric regression checks for the experimental normalized head."""
from io import BytesIO
import unittest

import numpy as np
from PIL import Image, ImageDraw, ImageEnhance

from door_state_v2 import DoorStateClassifier, extract_door_features, FEATURE_COUNT, FEATURE_SCHEMA, INPUT, ROI


def pattern(vertical=False):
    y, x = np.mgrid[:1280, :720]
    coordinate = x if vertical else y
    values = np.where((coordinate // 55) % 2, 70, 150).astype(np.uint8)
    return Image.fromarray(values).convert('RGB')


def encoded(image, quality=None):
    stream = BytesIO()
    image.save(stream, 'PNG' if quality is None else 'JPEG', **({} if quality is None else {'quality': quality}))
    return stream.getvalue()


def payload():
    closed = extract_door_features(encoded(pattern()))
    opened = extract_door_features(encoded(pattern(True)))
    weights = (opened-closed)*20
    return {'schema_version': 1, 'feature_schema': FEATURE_SCHEMA, 'classes': ['closed', 'open'],
            'input': dict(INPUT), 'roi': list(ROI),
            'mean': np.zeros(FEATURE_COUNT).tolist(), 'scale': np.ones(FEATURE_COUNT).tolist(),
            'weights': weights.tolist(), 'bias': float(-.5*weights@(opened+closed)),
            'references': [closed.tolist(), opened.tolist()], 'reference_labels': [0, 1],
            'thresholds': {'min_confidence': .9, 'max_reference_rms_by_class': {'closed': .15, 'open': .15}},
            'model_id': 'test-v2', 'trained_at': '2026-11-01T00:00:00Z', 'training': {'prototype': True}}


class NormalizedDoorTests(unittest.TestCase):
    def test_affine_illumination_keeps_normalized_structure_and_classification(self):
        model = DoorStateClassifier.from_dict(payload())
        for vertical, expected in ((False, 'closed'), (True, 'open')):
            base = pattern(vertical)
            original = extract_door_features(encoded(base))
            for brightness, contrast in ((.7, 1.), (1.3, 1.), (1., .7), (1., 1.3), (.7, 1.3), (1.3, .7)):
                image = ImageEnhance.Contrast(ImageEnhance.Brightness(base).enhance(brightness)).enhance(contrast)
                features = extract_door_features(encoded(image))
                # Quantization is bounded; exact affine values are normalized away.
                np.testing.assert_allclose(features, original, atol=.035)
                self.assertEqual(model.predict(encoded(image, quality=30))['state'], expected)

    def test_vehicle_floor_change_is_outside_feature_region(self):
        image = pattern()
        changed = image.copy()
        ImageDraw.Draw(changed).rectangle((300, 520, 719, 1279), fill=(0, 200, 0))
        np.testing.assert_array_equal(extract_door_features(encoded(image)), extract_door_features(encoded(changed)))

    def test_opt_in_uniform_guard_is_independent_of_a_permissive_reference_radius(self):
        data = payload()
        data['weights'] = np.zeros(FEATURE_COUNT).tolist()
        data['bias'] = -100.
        data['thresholds']['max_reference_rms_by_class'] = {'closed': 100., 'open': 100.}
        legacy = DoorStateClassifier.from_dict(data)
        data['quality'] = {'reject_uniform_roi': True}
        guarded = DoorStateClassifier.from_dict(data)
        for value in (0, 96, 255):
            raw = encoded(Image.new('RGB', (720, 1280), (value,)*3))
            self.assertEqual(legacy.predict(raw)['state'], 'closed')
            self.assertEqual(guarded.predict(raw)['state'], 'unknown')
        self.assertEqual(guarded.predict(encoded(pattern()))['state'], 'closed')
        np.testing.assert_array_equal(extract_door_features(encoded(pattern())),
                                      extract_door_features(encoded(pattern()), reject_uniform=True))

    def test_uniform_guard_uses_only_the_door_roi_and_validates_its_configuration(self):
        data = payload(); data['quality'] = {'reject_uniform_roi': True}
        image = pattern()
        ImageDraw.Draw(image).rectangle((0, 0, 290, 515), fill=(90, 90, 90))
        self.assertEqual(DoorStateClassifier.from_dict(data).predict(encoded(image))['state'], 'unknown')
        for value in (None, [], {'reject_uniform_roi': 1}, {'extra': True}):
            data['quality'] = value
            with self.assertRaisesRegex(ValueError, 'quality guard'):
                DoorStateClassifier.from_dict(data)

    def test_flat_occluded_region_abstains_instead_of_amplifying_noise(self):
        model = DoorStateClassifier.from_dict(payload())
        for color in (0, 90, 255):
            data = encoded(Image.new('RGB', (720, 1280), (color, color, color)))
            self.assertTrue(np.isfinite(extract_door_features(data)).all())
            result = model.predict(data)
            self.assertEqual(result['state'], 'unknown')
            self.assertFalse(result['view_match'])

    def test_invalid_input_and_legacy_schema_abstain_or_reject(self):
        model = DoorStateClassifier.from_dict(payload())
        for data, rotation in ((b'bad', 90), (encoded(pattern()), 270),
                               (encoded(Image.new('RGB', (1280, 720))), 90)):
            result = model.predict(data, rotation_degrees=rotation)
            self.assertEqual(result['state'], 'unknown')
            self.assertEqual(result['rejection_reason'], 'invalid_frame')
        data = payload(); data['feature_schema'] = 'door-roi-rgb12x18-gradients-v1'
        with self.assertRaises(ValueError):
            DoorStateClassifier.from_dict(data)

    def test_numerical_model_validation_and_detached_metadata(self):
        for field, value in [('weights', [0]), ('bias', float('nan')), ('reference_labels', [1, 1])]:
            data = payload(); data[field] = value
            with self.assertRaises(ValueError):
                DoorStateClassifier.from_dict(data)
        model = DoorStateClassifier.from_dict(payload())
        metadata = model.metadata(); metadata['training']['prototype'] = False
        self.assertTrue(model.metadata()['training']['prototype'])


if __name__ == '__main__':
    unittest.main()
