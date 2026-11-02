"""Pure positive-only matcher tests; no Torch, ONNX runtime or model required."""
from io import BytesIO
import json
from pathlib import Path
import tempfile
import unittest

import numpy as np
from PIL import Image

from clear_embedding import ClearEmbedding, PATCH_COUNT, DIMENSIONS, score_features


def descriptor(axis):
    value = np.zeros((PATCH_COUNT, DIMENSIONS), dtype=np.float32)
    value[:, axis] = 1.
    return value


class ClearEmbeddingTests(unittest.TestCase):
    def head(self):
        head = ClearEmbedding.__new__(ClearEmbedding)
        head.references = descriptor(0)[None]
        head.threshold = .1
        return head

    def test_exact_reference_matches_and_novel_direction_does_not(self):
        head = self.head()
        clear = head.predict_features(descriptor(0))
        self.assertEqual(clear['state'], 'clear')
        self.assertTrue(clear['matched_clear'])
        self.assertEqual(clear['score'], 0.)
        novel = head.predict_features(descriptor(1))
        self.assertEqual(novel['state'], 'not_clear')
        self.assertFalse(novel['matched_clear'])
        self.assertEqual(novel['score'], 1.)

    def test_patches_cannot_match_different_complete_references(self):
        references = np.stack((descriptor(0), descriptor(1)))
        mixed = descriptor(0)
        mixed[PATCH_COUNT//2:] = descriptor(1)[PATCH_COUNT//2:]
        # Every individual patch has an exact match somewhere in the bank,
        # but neither complete reference explains this new combination.
        score, reference = score_features(mixed, references)
        self.assertEqual(score, 1.)
        self.assertIn(reference, (0, 1))

    def test_shape_nonfinite_and_nonunit_descriptors_are_rejected(self):
        current = descriptor(0)
        bank = current[None]
        for bad_current, bad_bank in (
                (current[:-1], bank),
                (current, bank[:0]),
                (current, np.repeat(bank, 257, axis=0)),
                (current*2., bank),
                (current, bank*2.),
                (current*float('nan'), bank),
                (current, np.full_like(bank, float('inf')))):
            with self.subTest(current=bad_current.shape, bank=bad_bank.shape):
                with self.assertRaises(ValueError):
                    score_features(bad_current, bad_bank)

    def test_invalid_rotation_and_backend_failure_abstain(self):
        head = self.head()
        class BrokenBackend:
            def run(self, *args, **kwargs):
                raise RuntimeError('backend fixture unavailable')
        head.session = BrokenBackend()
        stream = BytesIO()
        Image.new('RGB', (720, 1280), (100, 120, 140)).save(stream, 'JPEG')
        for rotation in (0, True):
            result = head.predict(stream.getvalue(), rotation_degrees=rotation)
            self.assertEqual(result['state'], 'unknown')
            self.assertFalse(result['matched_clear'])
        result = head.predict(stream.getvalue())
        self.assertEqual(result['state'], 'unknown')
        self.assertIsNone(result['score'])
        self.assertIn('backend fixture', result['error'])

    def test_invalid_schema_rejected_before_optional_runtime_import(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder)/'model.json'
            path.write_text(json.dumps({'schema_version': True}))
            with self.assertRaises(ValueError):
                ClearEmbedding(path)


if __name__ == '__main__':
    unittest.main()
