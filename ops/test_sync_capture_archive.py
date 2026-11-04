import unittest

from ops.sync_capture_archive import attach_open_capture_context


class OpenCaptureContextTests(unittest.TestCase):
    def test_model_observation_is_provenance_and_never_a_review_label(self):
        row = {'id': 4, 'filename': 'frame.jpg', 'image_sha256': 'abc', 'session_id': 'manual'}
        receipt = {'source': 'auto_open', 'frame_id': 4, 'filename': 'frame.jpg',
                   'image_sha256': 'abc', 'event_id': 'auto-open-20261104T190000Z',
                   'observed_state': 'open_blocked', 'door_state': 'unreviewed'}
        result = attach_open_capture_context([row], [receipt])[0]
        self.assertEqual(result['capture_session_group'], receipt['event_id'])
        self.assertEqual(result['capture_context']['observed_state'], 'open_blocked')
        self.assertNotIn('door_state', result)
        self.assertNotIn('clearance', result)
        self.assertNotIn('review_status', result)

    def test_mismatched_and_malformed_receipts_do_not_reassign_groups(self):
        row = {'id': 4, 'filename': 'frame.jpg', 'image_sha256': 'abc', 'session_id': 'manual'}
        base = {'source': 'auto_open', 'frame_id': 4, 'filename': 'frame.jpg',
                'image_sha256': 'abc', 'event_id': 'auto-open-20261104T190000Z'}
        for bad in (None, [], {**base, 'image_sha256': 'different'},
                    {**base, 'frame_id': 5}, {**base, 'filename': 'different.jpg'},
                    {**base, 'event_id': '../bad'}, {**base, 'filename': []}):
            with self.subTest(receipt=bad):
                self.assertEqual(attach_open_capture_context([dict(row)], [bad]), [row])


if __name__ == '__main__':
    unittest.main()
