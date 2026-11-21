from io import BytesIO
from types import SimpleNamespace
import unittest

import numpy as np
from PIL import Image

from joint_scene import ASSUMED_CLOSED, JointSceneClassifier


def jpeg(image):
    stream = BytesIO()
    image.save(stream, format='JPEG')
    return stream.getvalue()


class JointSceneQualityTests(unittest.TestCase):
    def test_nonfinite_optional_correction_keeps_valid_blocked_assessment(self):
        image = Image.new('RGB', (720, 1280), 'black')
        image.paste('white', (0, 200, 720, 1280))
        classifier = JointSceneClassifier()
        classifier.gates = {'closed': .95, 'open': .85, 'clear': .9999}
        classifier.minimum_shift = 3.5
        classifier.output_names = ['logits', 'baseline_logits']
        invalid = np.array([[-35.5, np.nan, np.nan]])
        baseline = np.array([[-35.5, -63.2, 68.]])
        classifier.session = SimpleNamespace(run=lambda names, inputs: [invalid, baseline])
        result = classifier.predict(jpeg(image), rotation_degrees=90)
        self.assertEqual(result['state'], 'open_blocked')
        self.assertTrue(result['view_match'])
        self.assertTrue(result['clearance_evaluated'])
        self.assertFalse(result['clearance_adjusted'])
        self.assertIsNone(result['error'])
        classifier.session = SimpleNamespace(run=lambda names, inputs: [baseline, invalid])
        result = classifier.predict(jpeg(image), rotation_degrees=90)
        self.assertEqual(result['state'], 'unknown')
        self.assertEqual(result['error'], 'Invalid three-state MobileNet output.')

    def test_low_contrast_assumes_closed_without_a_model_or_confirmed_door_match(self):
        image = Image.new('RGB', (720, 1280), (3, 3, 3))
        image.paste((10, 10, 10), (540, 500, 660, 950))
        result = JointSceneClassifier().predict(jpeg(image), rotation_degrees=90)
        self.assertEqual(result['state'], 'closed')
        self.assertEqual(result['pipeline_stage'], ASSUMED_CLOSED)
        self.assertIsNone(result['confidence'])
        self.assertFalse(result['clearance_evaluated'])
        self.assertFalse(result['door_view_match'])

    def test_blank_and_uncalibrated_frames_stay_unknown(self):
        image = Image.new('RGB', (720, 1280))
        classifier = JointSceneClassifier()
        for pixels, rotation in [(image, 90), (image, 0), (image.crop((0, 0, 64, 64)), 90)]:
            with self.subTest(size=pixels.size, rotation=rotation):
                result = classifier.predict(jpeg(pixels), rotation_degrees=rotation)
                self.assertEqual(result['state'], 'unknown')
                self.assertEqual(result['pipeline_stage'], 'visibility_filter')
