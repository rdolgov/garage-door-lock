import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

import numpy as np

from tools.train_reviewed_door import calibrate_view_gates, event_weights, load_rows, reference_indices


class ReviewedDoorTrainingTests(unittest.TestCase):
    def test_rejection_calibration_preserves_supported_positives_and_never_expands(self):
        positive=[{'expected':'open','candidate_state':'open','reference_rms':.3}]
        negative=[{'candidate_state':'open','confidence':.99,'reference_rms':1.3},
                  {'candidate_state':'open','confidence':.6,'reference_rms':.01}]
        gates,evidence=calibrate_view_gates({'open':1.6,'closed':.7},positive,negative,.95)
        self.assertGreater(gates['open'],.3);self.assertLess(gates['open'],1.3)
        self.assertEqual(gates['closed'],.7);self.assertTrue(evidence['open']['separated'])
        same,_=calibrate_view_gates({'open':.5,'closed':.7},positive,negative,.95)
        self.assertEqual(same['open'],.5)

    def test_overlap_cannot_be_hidden_by_excluding_known_positive(self):
        gates,evidence=calibrate_view_gates({'open':1.6,'closed':.7},
            [{'expected':'open','candidate_state':'open','reference_rms':1.4}],
            [{'candidate_state':'open','confidence':.99,'reference_rms':1.3}],.95)
        self.assertEqual(gates['open'],1.6);self.assertFalse(evidence['open']['separated'])

    def test_wrong_preprocessing_profile_fails_before_data_or_output_access(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            result = subprocess.run([sys.executable, str(Path(__file__).with_name('train_reviewed_door.py')),
                '--manifest', str(root/'does-not-exist.json'), '--output', str(root/'output'),
                '--expected-pillow', '0.0-incompatible'], text=True, capture_output=True, timeout=10)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn('Preprocessing Pillow differs', result.stderr)
            self.assertFalse((root/'output').exists())

    def test_quality_probe_calibration_requires_explicit_gate_calibration(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory)
            result=subprocess.run([sys.executable,str(Path(__file__).with_name('train_reviewed_door.py')),
                '--manifest',str(root/'missing.json'),'--output',str(root/'output'),'--quality-rejection-probes'],
                text=True,capture_output=True,timeout=10)
            self.assertNotEqual(result.returncode,0)
            self.assertIn('requires --calibrate-view-gates',result.stderr)
            self.assertFalse((root/'output').exists())

    def test_static_frame_count_cannot_dominate_appearance_events(self):
        rows = ([{'label':'closed', 'event_id':'static135'}]*135
                + [{'label':'closed', 'event_id':'dusk4'}]*4
                + [{'label':'open', 'event_id':'open9'}]*9)
        weights = event_weights(rows)
        self.assertAlmostEqual(float(weights[:135].sum()), float(weights[135:139].sum()))
        self.assertAlmostEqual(float(weights[:139].sum()), float(weights[139:].sum()))

    def test_current_review_overrides_old_seed_and_checks_image_integrity(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory); image = root/'frame.jpg'; image.write_bytes(b'fixture')
            row = {'path':str(image), 'image_sha256':hashlib.sha256(image.read_bytes()).hexdigest(),
                   'event_id':'event', 'door_state':'closed', 'review_status':'reviewed',
                   'imported_label':{'door_state':'open'}, 'training_eligible':False}
            manifest = root/'manifest.json'; manifest.write_text(json.dumps({'items':[row]}))
            _, rows = load_rows(manifest)
            self.assertEqual(rows[0]['label'], 'closed'); self.assertTrue(rows[0]['eligible'])
            image.write_bytes(b'changed')
            with self.assertRaisesRegex(ValueError, 'checksum'):
                load_rows(manifest)

    def test_reference_budget_covers_both_classes_and_every_event(self):
        rows = [{'label':'open' if i % 2 else 'closed', 'event_id':str(i//10)} for i in range(60)]
        features = np.arange(60*3).reshape(60, 3)/100
        indices = reference_indices(features, rows, maximum=24, per_event=8)
        self.assertLessEqual(len(indices), 24)
        self.assertEqual({(rows[i]['label'],rows[i]['event_id']) for i in indices},
                         {(r['label'],r['event_id']) for r in rows})


if __name__ == '__main__':
    unittest.main()
