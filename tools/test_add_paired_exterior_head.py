import unittest

import numpy as np
import onnxruntime as ort
from onnx import TensorProto, helper

from tools.add_paired_exterior_head import export_graph
from tools.add_paired_obstruction_veto import export_graph as add_final_obstruction_veto


class PairedExteriorHeadTest(unittest.TestCase):
    def test_keeps_baseline_and_requires_all_existing_obstruction_vetoes_inactive(self):
        float_type = TensorProto.FLOAT
        boolean_type = TensorProto.BOOL
        inputs = [helper.make_tensor_value_info('raw_features', float_type, [1, 2]),
                  helper.make_tensor_value_info('base_input', float_type, [1, 3]),
                  helper.make_tensor_value_info('older_veto', boolean_type, [1, 1]),
                  helper.make_tensor_value_info('box_veto', boolean_type, [1, 1])]
        outputs = [helper.make_tensor_value_info(name, float_type, [1, 3]) for name in ('logits', 'baseline_logits')]
        pairs = [('raw_features', 'features'), ('base_input', 'logits'), ('base_input', 'baseline_logits'),
                 ('older_veto', 'earlier_obstacle_veto_guard_applies'), ('box_veto', 'head_refit_veto_applies')]
        nodes = [helper.make_node('Identity', [source], [dest], name=dest) for source, dest in pairs]
        graph = helper.make_model(helper.make_graph(nodes, 'test', inputs, outputs), ir_version=10,
                                  opset_imports=[helper.make_opsetid('', 18)])
        fit = dict(weights=[1, 1], bias=0., radius=.5, cutoff=.5, floor=-25., centers=[[1, 1]],
                   metric=[.1, .1], indices=[0, 1])
        bundle = {'thresholds': {'open': .9, 'clear': .9999}}
        compiled = export_graph(graph, bundle, fit, 'features')
        runtime = ort.InferenceSession(compiled.SerializeToString(), providers=['CPUExecutionProvider'])

        def replay(features, old=False, box=False, logits=(0, 5, 20)):
            result, base = runtime.run(None, {'raw_features': np.array([features], dtype=np.float32),
                                              'base_input': np.array([logits], dtype=np.float32),
                                              'older_veto': np.array([[old]]), 'box_veto': np.array([[box]])})
            np.testing.assert_array_equal(base, [logits])
            return result - base

        updated = replay((1, 1))
        self.assertGreater(updated[0, 1], 0.)
        self.assertLess(updated[0, 2], 0.)
        self.assertEqual(updated[0, 0], 0.)
        np.testing.assert_array_equal(replay((1, 1), old=True), 0.)
        np.testing.assert_array_equal(replay((1, 1), box=True), 0.)
        np.testing.assert_array_equal(replay((9, 9)), 0.)
        np.testing.assert_array_equal(replay((1, 1), logits=(40, 0, 0)), 0.)

        second = dict(fit, centers=[[9, 9]], radius=.2)
        updated_graph = export_graph(compiled, bundle, second, 'features', namespace='another_opening_')
        runtime = ort.InferenceSession(updated_graph.SerializeToString(), providers=['CPUExecutionProvider'])
        np.testing.assert_array_equal(replay((1, 1)), updated)
        self.assertGreater(replay((9, 9))[0, 1], 0.)
        np.testing.assert_array_equal(replay((9, 9), old=True), 0.)
        np.testing.assert_array_equal(replay((9, 9), box=True), 0.)

    def test_scoped_floor_review_still_defers_to_other_vetoes(self):
        inputs = [helper.make_tensor_value_info('raw_features', TensorProto.FLOAT, [1, 2]),
                  helper.make_tensor_value_info('base_input', TensorProto.FLOAT, [1, 3]),
                  helper.make_tensor_value_info('pre_floor', TensorProto.FLOAT, [1, 3]),
                  helper.make_tensor_value_info('earlier_veto', TensorProto.BOOL, [1, 1]),
                  helper.make_tensor_value_info('floor_veto', TensorProto.BOOL, [1, 1])]
        outputs = [helper.make_tensor_value_info(name, TensorProto.FLOAT, [1, 3]) for name in ('logits', 'baseline_logits')]
        pairs = [('raw_features', 'features'), ('base_input', 'logits'), ('base_input', 'baseline_logits'),
                 ('pre_floor', 'head_refit_veto_previous_baseline_logits'),
                 ('earlier_veto', 'older_obstacle_veto_guard_applies'), ('floor_veto', 'head_refit_veto_applies')]
        nodes = [helper.make_node('Identity', [source], [dest], name=dest) for source, dest in pairs]
        original = helper.make_model(helper.make_graph(nodes, 'test', inputs, outputs), ir_version=10,
                                     opset_imports=[helper.make_opsetid('', 18)])
        fit = dict(weights=[1, 1], bias=0., radius=.5, cutoff=.5, floor=-10., centers=[[1, 1]],
                   metric=[.1, .1], indices=[0, 1])
        bundle = {'thresholds': {'open': .85, 'clear': .9999}, 'clearance_minimum_log_odds_shift': 3.5}
        graph = export_graph(original, bundle, fit, 'features', review_floor_veto=True)
        runtime = ort.InferenceSession(graph.SerializeToString(), providers=['CPUExecutionProvider'])
        base = np.asarray([[-12, -4, 12]], dtype=np.float32)

        def review(features, old=False, original_clear=True):
            pre = [[-12, 12, 0]] if original_clear else base
            return runtime.run(None, {'raw_features': np.array([features], dtype=np.float32),
                                      'base_input': base, 'pre_floor': np.asarray(pre, dtype=np.float32),
                                      'earlier_veto': np.array([[old]]), 'floor_veto': np.array([[True]])})

        amended, untouched = review([1, 1])
        self.assertGreater(amended[0, 1], amended[0, 2])
        np.testing.assert_array_equal(untouched, base)
        np.testing.assert_array_equal(review([9, 9])[0], base)
        np.testing.assert_array_equal(review([1, 1], old=True)[0], base)
        np.testing.assert_array_equal(review([1, 1], original_clear=False)[0], base)

        final_fit = dict(fit, cutoff=3.)
        composed = add_final_obstruction_veto(graph, bundle, final_fit, 'features')
        runtime = ort.InferenceSession(composed.SerializeToString(), providers=['CPUExecutionProvider'])
        amended, final_base = review([1, 1])
        np.testing.assert_array_equal(amended, final_base)
        self.assertGreater(final_base[0, 2], final_base[0, 1])
        with self.assertRaisesRegex(ValueError, 'before applying'):
            export_graph(composed, bundle, fit, 'features', namespace='third_review_')
