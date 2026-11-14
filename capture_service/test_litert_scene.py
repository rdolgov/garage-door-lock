import base64
from copy import deepcopy
import hashlib
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import numpy as np

from joint_scene import CLASSES, FEATURE_SCHEMA, INPUT, JointSceneClassifier
from litert_scene import Float32LiteSession


class Interpreter:
    def __init__(self, **kwargs):
        self.kwargs = kwargs
        self.inputs = [{'name':'images','shape':[3,320,192,3],'dtype':np.float32,'index':0}]
        self.outputs = [{'name':name,'shape':[1,3],'dtype':np.float32,'index':i}
                        for i,name in [(1,'baseline_logits'),(2,'logits')]]
        self.tensors = self.inputs+self.outputs
        self.invoked = False

    def allocate_tensors(self): pass
    def get_input_details(self): return self.inputs
    def get_output_details(self): return self.outputs
    def get_tensor_details(self): return self.tensors
    def set_tensor(self, index, values): self.values = values.copy()
    def invoke(self): self.invoked = True
    def get_tensor(self, index): return np.full((1,3),index,dtype=np.float32)


class LiteRTTests(unittest.TestCase):
    def session(self, interpreter):
        module = SimpleNamespace(Interpreter=lambda **kwargs: interpreter)
        with patch.dict('sys.modules',{'ai_edge_litert.interpreter':module}):
            return Float32LiteSession(b'verified-graph')

    def test_input_layout_and_named_outputs_are_preserved(self):
        interpreter = Interpreter()
        session = self.session(interpreter)
        values = np.arange(3*3*320*192,dtype=np.float32).reshape(3,3,320,192)
        outputs = session.run(['logits','baseline_logits'],{'images':values})
        self.assertTrue(interpreter.invoked)
        np.testing.assert_array_equal(interpreter.values,values.transpose(0,2,3,1))
        self.assertTrue(interpreter.values.flags.c_contiguous)
        self.assertEqual([float(o[0,0]) for o in outputs],[2.,1.])
        self.assertEqual([o.name for o in session.get_outputs()],['logits','baseline_logits'])

    def test_quantized_half_or_wrong_graph_interfaces_are_rejected(self):
        for kind in ('quantized','half','wrong_shape','extra_output','duplicate_output'):
            interpreter = Interpreter()
            if kind == 'quantized':interpreter.inputs[0]['dtype'] = np.uint8
            if kind == 'half':interpreter.tensors = interpreter.tensors+[{'dtype':np.float16}]
            if kind == 'wrong_shape':interpreter.inputs[0]['shape'] = [1,320,192,3]
            if kind == 'extra_output':interpreter.outputs.append({'name':'other','shape':[1,3],'dtype':np.float32,'index':3})
            if kind == 'duplicate_output':interpreter.outputs.append(deepcopy(interpreter.outputs[0]))
            with self.subTest(kind=kind), self.assertRaises(ValueError):self.session(interpreter)

    def test_invalid_runtime_calls_never_invoke_graph(self):
        interpreter = Interpreter();session = self.session(interpreter)
        for values in (np.zeros((1,3,320,192),np.float32),np.zeros((3,3,320,192),np.float16)):
            with self.assertRaises(ValueError):session.run(['logits'],{'images':values})
        with self.assertRaises(ValueError):session.run(['unexpected'],{'images':np.zeros((3,3,320,192),np.float32)})
        self.assertFalse(interpreter.invoked)

    def test_bundle_checksum_runtime_identity_and_no_onnx_load(self):
        raw = b'verified-graph'
        payload = {'schema_version':3,'feature_schema':FEATURE_SCHEMA,'input':INPUT,'classes':list(CLASSES),
            'model_id':'fp32-fixture','trained_at':'2026-11-14','scene_id':'garage','thresholds':{'closed':.95,'open':.85,'clear':.9999},
            'runtime':'litert-fp32','onnx_sha256':'a'*64,'tflite_sha256':hashlib.sha256(raw).hexdigest(),
            'tflite_base64':base64.b64encode(raw).decode(),'clearance_minimum_log_odds_shift':3.5}
        with patch.dict('sys.modules',{'ai_edge_litert.interpreter':SimpleNamespace(Interpreter=Interpreter), 'onnxruntime':None}):
            model = JointSceneClassifier.from_dict(payload)
            self.assertEqual(model.metadata()['runtime'],'litert-fp32')
            self.assertEqual(model.metadata()['onnx_sha256'],'a'*64)
            self.assertEqual(model.metadata()['runtime_sha256'],payload['tflite_sha256'])
            for update in ({'runtime':'other'},{'tflite_sha256':'b'*64},{'onnx_base64':payload['tflite_base64']},{'onnx_sha256':'bad'}):
                with self.subTest(update=update), self.assertRaises(ValueError):
                    JointSceneClassifier.from_dict(dict(payload,**update))


if __name__ == '__main__':unittest.main()
