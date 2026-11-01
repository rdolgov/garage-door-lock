import base64
import copy
from io import BytesIO
import unittest

import numpy as np
from PIL import Image, ImageDraw

from clearance_guard import ClearanceGuard, FEATURE_SCHEMA, INPUT, ROI, PHYSICAL_PROFILES, PHOTOMETRY, TILE, extract_rgb


def fixture(exposure=1.):
    y, x = np.mgrid[:1280, :720]
    pixels = np.stack([80+x/10, 65+y/20, 90+(x+y)/30], axis=2)
    return Image.fromarray(np.uint8(np.clip(pixels*exposure, 0, 255)))


def jpeg(image):
    stream = BytesIO()
    image.save(stream, 'JPEG', quality=95)
    return stream.getvalue()


def payload():
    return {'schema_version': 1, 'feature_schema': FEATURE_SCHEMA, 'input': copy.deepcopy(INPUT),
            'physical_profile': 'broad', 'roi': copy.deepcopy(ROI), 'photometry': copy.deepcopy(PHOTOMETRY),
            'tile_size': TILE, 'model_id': 'unit-test',
            'trained_at': '2026-11-01T00:00:00Z', 'threshold': .03,
            'reference_rgb_base64': [base64.b64encode(extract_rgb(jpeg(fixture())).tobytes()).decode('ascii')],
            'training': {'prototype': True}}


class ClearanceGuardTests(unittest.TestCase):
    def test_reference_and_exposure_change_match(self):
        guard = ClearanceGuard.from_dict(payload())
        self.assertTrue(guard.predict(jpeg(fixture()))['matched_clear'])
        self.assertTrue(guard.predict(jpeg(fixture(.8)))['matched_clear'])

    def test_local_change_is_not_diluted_by_unchanged_image(self):
        guard = ClearanceGuard.from_dict(payload())
        image = fixture()
        ImageDraw.Draw(image).rectangle((310, 950, 350, 1000), fill='red')
        self.assertFalse(guard.predict(jpeg(image))['matched_clear'])

    def test_outside_band_and_exposure_fit_does_not_change_score(self):
        guard = ClearanceGuard.from_dict(payload())
        image = fixture()
        ImageDraw.Draw(image).rectangle((30, 900, 100, 1050), fill='red')
        self.assertTrue(guard.predict(jpeg(image))['matched_clear'])

    def test_physical_profiles_have_distinct_explicit_margins(self):
        broad = ClearanceGuard.from_dict(payload())
        narrow_payload = payload()
        narrow_payload.update(physical_profile='doorplane', roi=copy.deepcopy(PHYSICAL_PROFILES['doorplane']))
        narrow = ClearanceGuard.from_dict(narrow_payload)
        image = fixture()
        ImageDraw.Draw(image).rectangle((235, 980, 260, 1020), fill='red')
        self.assertFalse(broad.predict(jpeg(image))['matched_clear'])
        self.assertTrue(narrow.predict(jpeg(image))['matched_clear'])
        narrow_payload['roi']['outside_margin_px'] = 100
        with self.assertRaises(ValueError):
            ClearanceGuard.from_dict(narrow_payload)

    def test_invalid_frame_abstains(self):
        guard = ClearanceGuard.from_dict(payload())
        for data in (b'not an image', jpeg(Image.new('RGB', (1280, 720)))):
            result = guard.predict(data)
            self.assertFalse(result['matched_clear'])
            self.assertIsNone(result['score'])

    def test_invalid_models_rejected(self):
        base = payload()
        for key, bad in [('threshold', float('nan')), ('threshold', True),
                         ('threshold', -.1), ('tile_size', 8),
                         ('reference_rgb_base64', []), ('reference_rgb_base64', ['%'*114688]),
                         ('roi', {}), ('physical_profile', 'invented'), ('physical_profile', []), ('photometry', {}),
                         ('model_id', ''), ('training', {'bad': float('inf')})]:
            changed = copy.deepcopy(base)
            changed[key] = bad
            with self.subTest(key=key, bad=str(bad)[:40]), self.assertRaises(ValueError):
                ClearanceGuard.from_dict(changed)

    def test_metadata_is_detached(self):
        guard = ClearanceGuard.from_dict(payload())
        metadata = guard.metadata()
        metadata['training']['prototype'] = False
        self.assertTrue(guard.metadata()['training']['prototype'])


if __name__ == '__main__':
    unittest.main()
