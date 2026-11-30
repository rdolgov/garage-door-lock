"""Check the direction and scope of the exported obstruction veto."""

import base64
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

import numpy as np
import onnx
from onnx import TensorProto, helper, numpy_helper

from tools import train_active_scene_head as train
from tools.protect_active_scene_head import protect


def fixture(path, base_weights, base_bias, amended_offset):
    def value(name, array):
        return numpy_helper.from_array(np.asarray(array,dtype=np.float32),name)

    head = helper.make_node("Gemm",[train.FEATURES,train.WEIGHT,train.BIAS],
                            [train.HEAD_OUTPUT],name="head",transB=1)
    graph = helper.make_graph(
        [head,helper.make_node("Identity",[train.HEAD_OUTPUT],["baseline_logits"],name="baseline_logits"),
         helper.make_node("Add",[train.HEAD_OUTPUT,"amended_offset"],["logits"],name="logits")],
        "fixture",[helper.make_tensor_value_info(train.FEATURES,TensorProto.FLOAT,[1,train.DIMENSIONS])],
        [helper.make_tensor_value_info(name,TensorProto.FLOAT,[1,3]) for name in train.GUARDED],
        [value(train.WEIGHT,base_weights),value(train.BIAS,base_bias),value("amended_offset",amended_offset)],
    )
    model = helper.make_model(graph,opset_imports=[helper.make_opsetid("",18)],ir_version=10)
    raw = model.SerializeToString()
    path.write_text(json.dumps({
        "onnx_base64":base64.b64encode(raw).decode("ascii"),"onnx_sha256":train.digest(raw),
        "thresholds":{"closed":.95,"open":.85,"clear":.9999},"clearance_minimum_log_odds_shift":2.,
    }),encoding="utf-8")


class ProtectedHeadTests(unittest.TestCase):
    def test_only_confident_in_scope_obstructions_withdraw_clear(self):
        with TemporaryDirectory() as folder:
            old,new = Path(folder)/"before.json",Path(folder)/"refit.json"
            weights = np.zeros((3,train.DIMENSIONS),dtype=np.float32)
            weights[1,0] = 14  # Accepted Clear when the first feature is 1.
            weights[0,1] = 28  # Closed wins when the second feature is 1.
            fixture(old,weights,[-10,8,0],[0,-3,0])
            updated = weights.copy()
            updated[2,0] = 30
            fixture(new,updated,[-10,8,0],[0,-3,0])
            bundle,merged = protect(old,new,.945,{
                "indices":[2],"centers":[[0.]],"scale":[1.],"radius":.5,
            })
            model = train.session(merged)
            _,original,_,_ = train.reference(old)
            legacy = train.session(original)
            for values,wanted,changes in (
                ([1,0,0],"open_blocked",True),       # New obstruction.
                ([1,0,1],"open_clear",False),       # Outside the calibrated scope.
                ([0,0,0],"open_blocked",False),     # Earlier warning.
                ([0,1,0],"closed",False),          # Door position is preserved.
            ):
                features = np.zeros((1,train.DIMENSIONS),dtype=np.float32)
                features[0,:3] = values
                feed = {train.FEATURES:features}
                amended,base = model.run(list(train.GUARDED),feed)
                state,_,_ = train.guarded_state(bundle,base,amended)
                self.assertEqual(state,wanted)
                old_amended,old_base = legacy.run(list(train.GUARDED),feed)
                if changes:
                    np.testing.assert_array_equal(amended,base)
                    old_closed = train.scene_probabilities(old_base)[0]
                    self.assertAlmostEqual(train.scene_probabilities(base)[0],old_closed,places=14)
                else:
                    np.testing.assert_array_equal(amended,old_amended)
                    np.testing.assert_array_equal(base,old_base)


if __name__ == "__main__":
    unittest.main()
