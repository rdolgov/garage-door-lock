from io import BytesIO
import unittest

import numpy as np
from PIL import Image

from tools.lighting_augmentation import garage_lighting_variants, encoded_lighting_variants


class LightingTests(unittest.TestCase):
    def test_directional_lighting_changes_exposure_without_moving_obstacle_edges(self):
        pixels = np.full((100, 80, 3), 160, dtype=np.uint8)
        pixels[30:70, 25:45] = 40
        original = Image.fromarray(pixels)
        variants = dict(garage_lighting_variants(original))
        self.assertEqual(len(variants), 10)
        for name, image in variants.items():
            self.assertEqual(image.size, original.size)
            gray = np.asarray(image.convert('L'), dtype=float)
            self.assertLess(gray[50, 35], gray[50, 50], name)
        shadow = np.asarray(variants['shadow_left'])
        self.assertLess(shadow[10, 0, 0], shadow[10, -1, 0])
        buffer = BytesIO();original.save(buffer, 'PNG')
        a = list(encoded_lighting_variants(buffer.getvalue()))
        self.assertEqual(a, list(encoded_lighting_variants(buffer.getvalue())))
        for _, raw in a:
            with Image.open(BytesIO(raw)) as image:
                self.assertEqual(image.size, original.size)


if __name__ == '__main__':
    unittest.main()
