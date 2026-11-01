"""Experimental semantic clearance head; deliberately not production-wired.

ONNX MobileNet features and JSON linear weights are local artifacts. This
binary candidate requires a separate validated door-position/view check; it
does not identify the physical sweep volume or authorize door movement.
"""
from io import BytesIO
import hashlib
import json
import math
from pathlib import Path

import numpy as np
from PIL import Image

FEATURE_SCHEMA = 'mobilenetv3small-three-roi-meanmax2x2-v1'
INPUT = {'width': 720, 'height': 1280, 'rotation_degrees': 90}
ROIS = [[0, 0, 720, 1280], [290, 280, 715, 900], [100, 700, 560, 1280]]
ENCODER_SIZE = (224, 320)
FEATURE_COUNT = 3*4*576*2
MEAN = np.array([.485, .456, .406], dtype=np.float32)
STD = np.array([.229, .224, .225], dtype=np.float32)


def preprocess_image(image):
    if image.size != (720, 1280):
        raise ValueError('Embedding input differs from the calibrated portrait dimensions.')
    crops = []
    for roi in ROIS:
        cropped = image.convert('RGB').crop(roi)
        cropped.thumbnail(ENCODER_SIZE, Image.Resampling.BILINEAR)
        canvas = Image.new('RGB', ENCODER_SIZE, tuple(round(float(x)*255) for x in MEAN))
        canvas.paste(cropped, ((224-cropped.width)//2, (320-cropped.height)//2))
        array = (np.asarray(canvas, dtype=np.float32)/255.-MEAN)/STD
        crops.append(array.transpose(2, 0, 1))
    return np.ascontiguousarray(crops, dtype=np.float32)


def preprocess(jpeg):
    with Image.open(BytesIO(jpeg)) as image:
        return preprocess_image(image)


def _array(value, shape, field):
    result = np.asarray(value, dtype=np.float64)
    if result.shape != shape or not np.isfinite(result).all():
        raise ValueError('Invalid embedding '+field)
    return result


class EmbeddingClearance:
    def __init__(self, model_path, *, threads=2):
        path = Path(model_path)
        if path.stat().st_size > 4*1024*1024:
            raise ValueError('Embedding head is too large.')
        payload = json.loads(path.read_text())
        if (not isinstance(payload, dict) or type(payload.get('schema_version')) is not int
                or payload['schema_version'] != 1 or payload.get('feature_schema') != FEATURE_SCHEMA
                or payload.get('input') != INPUT or payload.get('rois') != ROIS
                or any(type(payload['input'][key]) is not int for key in INPUT)):
            raise ValueError('Unsupported embedding model calibration.')
        encoder = payload.get('encoder_file')
        if (not isinstance(encoder, str) or Path(encoder).name != encoder or '/' in encoder
                or '\\' in encoder or not encoder.endswith('.onnx')):
            raise ValueError('Invalid encoder filename.')
        encoder_path = path.parent/encoder
        if encoder_path.stat().st_size > 32*1024*1024:
            raise ValueError('Encoder is too large.')
        if hashlib.sha256(encoder_path.read_bytes()).hexdigest() != payload['encoder_sha256']:
            raise ValueError('Encoder checksum mismatch.')
        indices = payload.get('feature_indices')
        if (not isinstance(indices, list) or not indices or len(indices) > FEATURE_COUNT
                or len(set(indices)) != len(indices)
                or any(type(i) is not int or not 0 <= i < FEATURE_COUNT for i in indices)):
            raise ValueError('Invalid embedding feature selection.')
        self.indices = np.asarray(indices, dtype=np.int32)
        n = len(indices)
        self.mean = _array(payload.get('mean'), (n,), 'mean')
        self.scale = _array(payload.get('scale'), (n,), 'scale')
        self.weights = _array(payload.get('weights'), (n,), 'weights')
        self.bias = float(_array(payload.get('bias'), (), 'bias'))
        if np.any(self.scale < .000001):
            raise ValueError('Invalid embedding scales.')
        thresholds = payload.get('thresholds', {})
        self.clear_threshold = float(thresholds.get('clear_max_blocked_probability', float('nan')))
        self.blocked_threshold = float(thresholds.get('blocked_min_probability', float('nan')))
        if not 0 < self.clear_threshold < self.blocked_threshold < 1:
            raise ValueError('Invalid embedding thresholds.')
        import onnxruntime as ort
        options = ort.SessionOptions()
        options.intra_op_num_threads = threads
        options.inter_op_num_threads = 1
        self.session = ort.InferenceSession(str(encoder_path), options, providers=['CPUExecutionProvider'])
        self.payload = payload

    def metadata(self):
        return {key: self.payload.get(key) for key in
                ('model_id', 'trained_at', 'feature_schema', 'training', 'thresholds', 'deployable')}

    def predict_features(self, features):
        raw = _array(features, (FEATURE_COUNT,), 'feature vector')
        with np.errstate(over='raise', invalid='raise'):
            z = (raw[self.indices]-self.mean)/self.scale
            logit = float(self.weights@z+self.bias)
        if not math.isfinite(logit):
            raise ValueError('Embedding logit is not finite.')
        p = 1/(1+math.exp(-logit)) if logit >= 0 else math.exp(logit)/(1+math.exp(logit))
        state = 'clear' if p <= self.clear_threshold else 'blocked' if p >= self.blocked_threshold else 'unknown'
        return {'state': state, 'label': 'blocked' if p >= .5 else 'clear',
                'probability_blocked': p, 'probability_clear': 1-p,
                'confidence': max(p, 1-p), 'experimental': True}

    def predict(self, jpeg, *, rotation_degrees=90):
        try:
            if type(rotation_degrees) is not int or rotation_degrees != 90:
                raise ValueError('Embedding input rotation differs from calibration.')
            features = self.session.run(['features'], {'images': preprocess(jpeg)})[0]
            if features.shape != (3, FEATURE_COUNT//3):
                raise ValueError('Unexpected encoder output.')
            return self.predict_features(features.ravel())
        except Exception as exc:
            return {'state': 'unknown', 'label': None, 'probability_blocked': None,
                    'probability_clear': None, 'confidence': None, 'experimental': True,
                    'error': str(exc)[:300]}
