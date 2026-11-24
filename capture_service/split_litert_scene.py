"""Run the first 14 MobileNet blocks in FP16 and the final decisions in FP32."""

from concurrent.futures import ThreadPoolExecutor, wait
from threading import Lock
from types import SimpleNamespace

import numpy as np


def interfaces(details):
    return {item['name']: (item['shape'].tolist(), item['dtype']) for item in details}


class SplitLiteSession:
    def __init__(self, encoder, head):
        from ai_edge_litert.interpreter import Interpreter

        self.encoders = [Interpreter(model_content=encoder, num_threads=1) for _ in range(3)]
        self.head = Interpreter(model_content=head, num_threads=1)
        for interpreter in (*self.encoders, self.head):
            interpreter.allocate_tensors()
        reference = self.encoders[0]
        if (interfaces(reference.get_input_details()) != {'images': ([1, 320, 192, 3], np.float32)}
                or interfaces(reference.get_output_details()) != {'encoded': ([1, 160, 10, 6], np.float32)}
                or interfaces(self.head.get_input_details()) != {'encoded': ([3, 10, 6, 160], np.float32)}
                or interfaces(self.head.get_output_details()) != {
                    'logits': ([1, 3], np.float32), 'baseline_logits': ([1, 3], np.float32)}
                or any(t['dtype'] in (np.float16, np.int8, np.uint8)
                       for t in self.head.get_tensor_details())):
            raise ValueError('Unexpected selective FP16 model interface.')
        self.input = reference.get_input_details()[0]['index']
        self.encoded = reference.get_output_details()[0]['index']
        self.head_input = self.head.get_input_details()[0]['index']
        self.outputs = {item['name']: item['index'] for item in self.head.get_output_details()}
        self.pool = ThreadPoolExecutor(max_workers=3, thread_name_prefix='scene-crop')
        self.lock = Lock()

    def get_inputs(self):
        return [SimpleNamespace(name='images', shape=[3, 3, 320, 192])]

    def get_outputs(self):
        return [SimpleNamespace(name=name, shape=[1, 3]) for name in ('logits', 'baseline_logits')]

    def _encode(self, interpreter, crop):
        interpreter.set_tensor(self.input, crop[None])
        interpreter.invoke()
        return interpreter.get_tensor(self.encoded)

    def run(self, names, feed):
        images = feed.get('images')
        if (set(feed) != {'images'} or not isinstance(images, np.ndarray)
                or images.shape != (3, 3, 320, 192) or images.dtype != np.float32
                or any(name not in self.outputs for name in names)):
            raise ValueError('Invalid selective FP16 invocation.')
        pixels = np.ascontiguousarray(images.transpose(0, 2, 3, 1))
        with self.lock:
            futures = [self.pool.submit(self._encode, interpreter, crop)
                       for interpreter, crop in zip(self.encoders, pixels)]
            # Wait for every worker before releasing the interpreter lock on error.
            wait(futures)
            features = np.concatenate([future.result() for future in futures])
            self.head.set_tensor(self.head_input, np.ascontiguousarray(features.transpose(0, 2, 3, 1)))
            self.head.invoke()
            return [self.head.get_tensor(self.outputs[name]) for name in names]
