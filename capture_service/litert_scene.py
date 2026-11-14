"""Strict FP32 adapter for the separately validated three-view LiteRT graph."""
from types import SimpleNamespace

import numpy as np


class Float32LiteSession:
    def __init__(self, raw):
        from ai_edge_litert.interpreter import Interpreter
        self.interpreter = Interpreter(model_content=raw, num_threads=2)
        self.interpreter.allocate_tensors()
        inputs = self.interpreter.get_input_details()
        outputs = self.interpreter.get_output_details()
        if (len(inputs) != 1 or inputs[0]['name'] != 'images'
                or list(inputs[0]['shape']) != [3, 320, 192, 3]
                or inputs[0]['dtype'] != np.float32
                or len({o['name'] for o in outputs}) != len(outputs)
                or {o['name'] for o in outputs} not in ({'logits'}, {'logits', 'baseline_logits'})
                or any(list(o['shape']) != [1, 3] or o['dtype'] != np.float32 for o in outputs)
                or any(t['dtype'] in (np.float16, np.int8, np.uint8)
                       for t in self.interpreter.get_tensor_details())):
            raise ValueError('Unexpected FP32 LiteRT graph interface or tensor dtype.')
        self.input = inputs[0]
        self.outputs = {o['name']: o['index'] for o in outputs}

    def get_inputs(self):
        return [SimpleNamespace(name='images', shape=[3, 3, 320, 192])]

    def get_outputs(self):
        return [SimpleNamespace(name=name, shape=[1, 3]) for name in ('logits', 'baseline_logits')
                if name in self.outputs]

    def run(self, names, feed):
        values = feed.get('images')
        if (set(feed) != {'images'} or not isinstance(values, np.ndarray)
                or values.shape != (3, 3, 320, 192) or values.dtype != np.float32
                or any(name not in self.outputs for name in names)):
            raise ValueError('Invalid FP32 LiteRT invocation.')
        pixels = np.ascontiguousarray(values.transpose(0, 2, 3, 1))
        self.interpreter.set_tensor(self.input['index'], pixels)
        self.interpreter.invoke()
        return [self.interpreter.get_tensor(self.outputs[name]) for name in names]
