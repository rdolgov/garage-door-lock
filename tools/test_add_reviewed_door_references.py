import hashlib
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/'capture_service'))
from test_door_state_v2 import payload, encoded, pattern
from tools.add_reviewed_door_references import add_references


class ReviewedReferenceTests(unittest.TestCase):
    def test_only_reviewed_hash_matching_closed_views_extend_reference_bank(self):
        with tempfile.TemporaryDirectory() as directory:
            image = Path(directory)/'frame.png';image.write_bytes(encoded(pattern()))
            source = payload();source['quality'] = {'reject_uniform_roi': True}
            row = {'path': str(image), 'image_sha256': hashlib.sha256(image.read_bytes()).hexdigest(),
                   'door_state': 'closed', 'confidence': 'high', 'review_status': 'reviewed'}
            result, _ = add_references(source, [row])
            self.assertEqual(len(result['references']), len(source['references'])+1)
            for key in ('weights', 'bias', 'mean', 'scale', 'thresholds', 'quality'):
                self.assertEqual(result[key], source[key])
            for change in ({'door_state': 'open'}, {'review_status': 'needs_review'},
                           {'image_sha256': '0'*64}, {'confidence': 'low'}):
                with self.subTest(change=change), self.assertRaises(ValueError):
                    add_references(source, [dict(row, **change)])
            image.write_bytes(encoded(pattern(True)))
            row['image_sha256'] = hashlib.sha256(image.read_bytes()).hexdigest()
            with self.assertRaisesRegex(ValueError, 'classifier'):
                add_references(source, [row])


if __name__ == '__main__':
    unittest.main()
