from collections import defaultdict
import hashlib
from pathlib import Path
import tempfile
import unittest

from tools.train_reviewed_clearance import event_class_weights, reviewed_open_rows


class ReviewedClearanceTests(unittest.TestCase):
    def test_current_saved_labels_override_stale_imported_annotation(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory)/'frame.jpg'; path.write_bytes(b'fixture')
            sha = hashlib.sha256(path.read_bytes()).hexdigest()
            common = dict(path=str(path), image_sha256=sha, review_status='reviewed', door_state='open')
            rows = reviewed_open_rows({'items': [
                dict(common, id='user-corrected', clearance='blocked', imported_label={'clearance':'clear'}),
                dict(common, id='clear', clearance='clear'),
                dict(common, id='pending', clearance='clear', review_status='needs_review'),
                dict(common, id='closed', door_state='closed', clearance='not_applicable')]})
            self.assertEqual([(r['id'], r['expected_state']) for r in rows],
                             [('user-corrected','open_blocked'), ('clear','open_clear')])
            path.write_bytes(b'changed')
            with self.assertRaises(ValueError): reviewed_open_rows({'items':rows})

    def test_augmentation_and_frame_counts_do_not_dominate_event_or_class_weight(self):
        provenance = ([dict(event_id='long-event',label=0)]*30
                      +[dict(event_id='short-event',label=0)]*2
                      +[dict(event_id='blocked-event',label=1)]*3)
        weights = event_class_weights(provenance, [1]*len(provenance))
        totals = defaultdict(float)
        for row, weight in zip(provenance, weights): totals[(row['event_id'],row['label'])] += weight
        self.assertAlmostEqual(totals[('long-event',0)], totals[('short-event',0)])
        self.assertAlmostEqual(totals[('blocked-event',1)], 2*totals[('long-event',0)])


if __name__ == '__main__': unittest.main()
