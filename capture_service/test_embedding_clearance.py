"""Pure preprocessing/head tests; no torch, ONNX model or hardware required."""
from io import BytesIO
import json
from pathlib import Path
import tempfile
import unittest

import numpy as np
from PIL import Image

from embedding_clearance import EmbeddingClearance, FEATURE_COUNT, preprocess


def jpeg(size=(720,1280)):
    stream=BytesIO();Image.new('RGB',size,(120,140,160)).save(stream,'JPEG');return stream.getvalue()


class EmbeddingTests(unittest.TestCase):
    def head(self):
        head=EmbeddingClearance.__new__(EmbeddingClearance)
        head.indices=np.array([0]);head.mean=np.array([0.]);head.scale=np.array([1.])
        head.weights=np.array([1.]);head.bias=0.
        head.clear_threshold=.1;head.blocked_threshold=.5
        return head

    def test_preprocessor_is_three_fixed_rgb_crops_and_rejects_other_dimensions(self):
        data=preprocess(jpeg())
        self.assertEqual(data.shape,(3,3,320,224))
        self.assertEqual(data.dtype,np.float32)
        self.assertTrue(np.isfinite(data).all())
        with self.assertRaises(ValueError):preprocess(jpeg((1280,720)))

    def test_linear_head_has_an_abstention_interval(self):
        head=self.head()
        for value,expected in ((-3.,'clear'),(-1.,'unknown'),(3.,'blocked')):
            features=np.zeros(FEATURE_COUNT);features[0]=value
            result=head.predict_features(features)
            self.assertEqual(result['state'],expected)
            self.assertAlmostEqual(result['probability_clear']+result['probability_blocked'],1.)
            self.assertTrue(result['experimental'])

    def test_nonfinite_features_and_overflow_do_not_produce_clear(self):
        head=self.head();features=np.zeros(FEATURE_COUNT);features[0]=float('nan')
        with self.assertRaises(ValueError):head.predict_features(features)
        features[0]=np.finfo(float).max;head.weights[0]=np.finfo(float).max
        with self.assertRaises(FloatingPointError):head.predict_features(features)

    def test_invalid_rotation_and_backend_failure_abstain(self):
        head=self.head()
        class BrokenBackend:
            def run(self,*args,**kwargs):raise RuntimeError('backend fixture unavailable')
        head.session=BrokenBackend()
        self.assertEqual(head.predict(jpeg(),rotation_degrees=0)['state'],'unknown')
        result=head.predict(jpeg())
        self.assertEqual(result['state'],'unknown')
        self.assertIsNone(result['probability_clear'])
        self.assertIn('backend fixture',result['error'])

    def test_unsupported_model_is_rejected_before_optional_onnx_runtime_import(self):
        with tempfile.TemporaryDirectory() as folder:
            path=Path(folder)/'head.json';path.write_text(json.dumps({'schema_version':True}))
            with self.assertRaises(ValueError):EmbeddingClearance(path)


if __name__=='__main__':unittest.main()
