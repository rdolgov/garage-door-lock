from io import BytesIO
import unittest

import numpy as np
from PIL import Image, ImageDraw

from door_state import DoorStateClassifier, extract_door_features, FEATURE_COUNT, FEATURE_SCHEMA, INPUT, ROI


def jpeg(color=0, size=(720, 1280)):
    output = BytesIO()
    Image.new('RGB', size, (color, color, color)).save(output, 'JPEG')
    return output.getvalue()


def payload():
    weights = np.zeros(FEATURE_COUNT)
    weights[0] = 20.
    return {'schema_version': 1, 'feature_schema': FEATURE_SCHEMA,
            'classes': ['closed', 'open'], 'input': dict(INPUT), 'roi': list(ROI),
            'mean': np.zeros(FEATURE_COUNT).tolist(), 'scale': np.ones(FEATURE_COUNT).tolist(),
            'weights': weights.tolist(), 'bias': -10.,
            'references': [extract_door_features(jpeg(0)).tolist(), extract_door_features(jpeg(255)).tolist()],
            'reference_labels': [0, 1],
            'thresholds': {'min_confidence': .9, 'max_reference_rms_by_class': {'closed': .15, 'open': .15}},
            'model_id': 'test-door', 'trained_at': '2026-11-01T00:00:00Z', 'training': {'prototype': True}}


class DoorStateTests(unittest.TestCase):
    def test_both_door_positions_and_metadata(self):
        model = DoorStateClassifier.from_dict(payload())
        for color, expected in ((0, 'closed'), (255, 'open')):
            result = model.predict(jpeg(color), rotation_degrees=90)
            self.assertEqual(result['state'], expected)
            self.assertTrue(result['view_match'])
            self.assertGreater(result['confidence'], .99)
        metadata = model.metadata()
        metadata['training']['prototype'] = False
        self.assertTrue(model.metadata()['training']['prototype'])

    def test_features_ignore_vehicle_and_floor_outside_roi(self):
        base = Image.new('RGB', (720, 1280), (190, 190, 190))
        changed = base.copy()
        ImageDraw.Draw(changed).rectangle((310, 530, 719, 1279), fill=(0, 20, 200))
        first, second = BytesIO(), BytesIO()
        # PNG removes JPEG block-boundary effects from the ROI independence test.
        base.save(first, 'PNG'); changed.save(second, 'PNG')
        np.testing.assert_array_equal(extract_door_features(first.getvalue()),
                                      extract_door_features(second.getvalue()))

    def test_invalid_orientation_dimensions_and_corrupt_data_abstain(self):
        model = DoorStateClassifier.from_dict(payload())
        for data, rotation in ((jpeg(), 0), (jpeg(size=(1280, 720)), 90), (b'bad', 90)):
            result = model.predict(data, rotation_degrees=rotation)
            self.assertEqual(result['state'], 'unknown')
            self.assertEqual(result['rejection_reason'], 'invalid_frame')
            self.assertIsNone(result['candidate_state'])

    def test_closed_gate_is_not_loosened_by_open_foreground_variation(self):
        data = payload()
        data['references'][1] = extract_door_features(jpeg(50)).tolist()
        data['thresholds']['max_reference_rms_by_class'] = {'closed': .1, 'open': 1.5}
        result = DoorStateClassifier.from_dict(data).predict(jpeg(50))
        self.assertEqual(result['candidate_state'], 'closed')
        self.assertEqual(result['state'], 'unknown')
        self.assertFalse(result['view_match'])
        self.assertGreater(result['reference_rms'], .1)

    def test_strict_model_shapes_classes_labels_scales_and_finite_values(self):
        for key, value in [('classes', ['open', 'closed']), ('weights', [0]),
                           ('reference_labels', [0, 0]), ('bias', float('nan')),
                           ('roi', [.1, .03, .4, .4]),
                           ('input', {**INPUT, 'width': 720.0})]:
            with self.subTest(key=key):
                data = payload(); data[key] = value
                with self.assertRaises(ValueError):
                    DoorStateClassifier.from_dict(data)
        data = payload(); data['scale'][0] = 0
        with self.assertRaises(ValueError):
            DoorStateClassifier.from_dict(data)


if __name__ == '__main__':
    unittest.main()
