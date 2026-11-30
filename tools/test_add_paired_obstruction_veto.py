import unittest

import numpy as np
import onnxruntime as ort
from onnx import TensorProto, helper

from tools.add_paired_obstruction_veto import export_graph


class PairedObstructionVetoTest(unittest.TestCase):
    def test_blocks_direct_or_amended_clear_and_preserves_other_outputs(self):
        inputs = [helper.make_tensor_value_info(name, TensorProto.FLOAT, shape)
                  for name, shape in [('raw_features', [1, 2]), ('raw_logits', [1, 3]), ('raw_base', [1, 3])]]
        outputs = [helper.make_tensor_value_info(name, TensorProto.FLOAT, [1, 3])
                   for name in ('logits', 'baseline_logits')]
        nodes = [helper.make_node('Identity', [value], [key], name=key)
                 for value, key in [('raw_features', 'features'), ('raw_logits', 'logits'), ('raw_base', 'baseline_logits')]]
        model = helper.make_model(helper.make_graph(nodes, 'paired-obstruction', inputs, outputs), ir_version=10,
                                  opset_imports=[helper.make_opsetid('', 18)])
        fit = dict(weights=[1, 1], bias=0., radius=.5, cutoff=3., centers=[[1, 1]],
                   metric=[.1, .1], indices=[0, 1])
        bundle = {'thresholds': {'open': .85, 'clear': .9999}, 'clearance_minimum_log_odds_shift': 3.5}
        model = export_graph(model, bundle, fit, 'features')
        runtime = ort.InferenceSession(model.SerializeToString(), providers=['CPUExecutionProvider'])

        def replay(features, amended, base):
            return runtime.run(None, {'raw_features': np.array([features], dtype=np.float32),
                                      'raw_logits': np.array([amended], dtype=np.float32),
                                      'raw_base': np.array([base], dtype=np.float32)})

        clear = [-12, 12, 0]
        blocked = [-12, 0, 12]
        closed = [12, 0, 0]
        for base in (clear, blocked):
            result, raw = replay([1, 1], clear, base)
            np.testing.assert_array_equal(result, raw)
            self.assertGreater(raw[0, 2], raw[0, 1])
            self.assertEqual(raw[0, 0], base[0])
            self.assertAlmostEqual(float(np.logaddexp(*raw[0, 1:])), float(np.logaddexp(*base[1:])), places=5)
        for feature, amended, base in (([-8, -8], clear, clear), ([2, 2], clear, clear),
                                      ([1, 1], blocked, blocked), ([1, 1], clear, closed)):
            got_amended, got_base = replay(feature, amended, base)
            np.testing.assert_array_equal(got_amended, [amended])
            np.testing.assert_array_equal(got_base, [base])
