from io import BytesIO
import unittest

from PIL import Image

from joint_scene import ASSUMED_CLOSED, JointSceneClassifier


def jpeg(image):
    stream = BytesIO()
    image.save(stream, format='JPEG')
    return stream.getvalue()


class JointSceneQualityTests(unittest.TestCase):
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
