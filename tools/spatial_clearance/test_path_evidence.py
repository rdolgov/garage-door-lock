"""Regression checks for paired references and silhouette attribution in the sweep."""
from dataclasses import replace
from hashlib import sha256
from io import BytesIO
import unittest

import numpy as np
from PIL import Image, ImageDraw

from tools.spatial_clearance.path_evidence import EmptyFrame, EmptyReference, REGISTRATION, assess_path


class PathEvidenceTest(unittest.TestCase):
    def setUp(self):
        y, x = np.ogrid[:1280, :720]
        plane = (110 + 24 * np.sin(x / 6.) + 18 * np.cos(y / 9.)).astype(np.uint8)
        self.clear = Image.fromarray(plane).convert("RGB")
        frames = []
        for i in range(2):
            image = self.clear.copy()
            image.putpixel((715, 1275), (200 * i, 20, 20))
            buffer = BytesIO()
            image.save(buffer, format="PNG")
            data = buffer.getvalue()
            frames.append(EmptyFrame(data, sha256(data).hexdigest(), f"2026-11-29T10:0{i}:00Z",
                                     "opening", REGISTRATION, True))
        self.frames = frames
        self.reference = EmptyReference(frames)

    def assess(self, image, mask=None, when="2026-11-29T10:02:00Z"):
        return assess_path(image, self.reference, opening="opening", captured_at=when,
                           registration=REGISTRATION, exterior_person_mask=mask)

    def test_exterior_attribution_cannot_hide_guarded_floor_box(self):
        self.assertEqual(self.assess(self.clear)["state"], "path_clear_evidence")
        subject = self.clear.copy()
        box = (342, 1030, 390, 1090)
        ImageDraw.Draw(subject).rectangle(box, fill="black")
        overinclusive_mask = Image.new("L", subject.size)
        ImageDraw.Draw(overinclusive_mask).rectangle(box, fill=255)
        evidence = self.assess(subject, overinclusive_mask)
        self.assertEqual(evidence["state"], "path_risk")
        self.assertTrue(evidence["unexplained_components"])
        self.assertGreater(evidence["person_occluded_sweep_fraction"], 0)
        self.assertFalse(evidence["supports_full_sweep"])

    def test_rejects_unverified_and_noncausal_empty_references(self):
        with self.assertRaisesRegex(ValueError, "Unverified"):
            EmptyReference([self.frames[0], replace(self.frames[1], visually_verified_empty=False)])
        for when in ("2026-11-29T10:01:00Z", "2026-11-29T10:12:00Z"):
            with self.subTest(when=when):
                self.assertEqual(self.assess(self.clear, when=when)["state"], "abstain")


if __name__ == "__main__":
    unittest.main()
