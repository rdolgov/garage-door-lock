"""Offline candidate: localized HOG/gray clearance model, NumPy/Pillow only.

Not integrated with the installed service. Predictions require a separately
confirmed open door and the fixed camera; they are not a physical safety proof.
"""
from io import BytesIO
import json
import math
from pathlib import Path

import numpy as np
from PIL import Image

FEATURE_SCHEMA = 'threshold-hatch-hog-gray-v1'
INPUT = {'width': 720, 'height': 1280, 'rotation_degrees': 90}
REGIONS = (
    ('threshold', (220, 480, 440, 1260), (32, 112)),
    ('floor', (200, 820, 460, 1260), (48, 80)),
    ('hatch', (320, 430, 720, 920), (64, 80)),
)
FEATURE_COUNT = 6076


def _hog(gray):
    height, width = gray.shape
    dx, dy = np.zeros_like(gray), np.zeros_like(gray)
    dx[:, 1:-1] = gray[:, 2:] - gray[:, :-2]
    dy[1:-1, :] = gray[2:, :] - gray[:-2, :]
    magnitude = np.hypot(dx, dy)
    angle = (np.arctan2(dy, dx) % np.pi) * (9 / np.pi)
    lower = np.floor(angle).astype(np.int32) % 9
    fraction = angle - np.floor(angle)
    yy, xx = np.indices(gray.shape)
    hist = np.zeros((height // 8, width // 8, 9), dtype=np.float64)
    np.add.at(hist, (yy // 8, xx // 8, lower), magnitude * (1 - fraction))
    np.add.at(hist, (yy // 8, xx // 8, (lower + 1) % 9), magnitude * fraction)
    blocks = []
    for y in range(hist.shape[0] - 1):
        for x in range(hist.shape[1] - 1):
            block = hist[y:y+2, x:x+2].ravel()
            block = block / np.sqrt(np.sum(block * block) + 1e-6)
            block = np.minimum(block, .2)
            blocks.append(block / np.sqrt(np.sum(block * block) + 1e-6))
    return np.concatenate(blocks)


def extract_features(data):
    with Image.open(BytesIO(data)) as image:
        if image.size != (720, 1280):
            raise ValueError('Spatial candidate requires calibrated portrait input.')
        image = image.convert('L')
        features = []
        for _, box, size in REGIONS:
            gray = np.asarray(image.crop(box).resize(size, Image.Resampling.BILINEAR), dtype=np.float64) / 255
            low, high = np.quantile(gray, [.05, .95])
            gray = np.clip((gray-low) / max(float(high-low), .1), 0, 1)
            features.append(_hog(gray))
            small = Image.fromarray((gray * 255).astype(np.uint8)).resize((size[0] // 4, size[1] // 4), Image.Resampling.BILINEAR)
            features.append(np.asarray(small, dtype=np.float64).ravel() / 255)
    result = np.concatenate(features)
    if result.shape != (FEATURE_COUNT,) or not np.isfinite(result).all():
        raise ValueError('Invalid spatial features.')
    return result


def _array(value, shape, name):
    try:
        result = np.asarray(value, dtype=np.float64)
    except (ValueError, TypeError, OverflowError):
        raise ValueError('Invalid spatial '+name) from None
    if result.shape != shape or not np.isfinite(result).all():
        raise ValueError('Invalid spatial '+name)
    return result


class SpatialClearanceClassifier:
    @classmethod
    def load(cls, path):
        path = Path(path)
        if path.stat().st_size > 64 * 1024 * 1024:
            raise ValueError('Spatial model too large.')
        return cls.from_dict(json.loads(path.read_text(encoding='utf-8')))

    @classmethod
    def from_dict(cls, payload):
        if (not isinstance(payload, dict) or type(payload.get('schema_version')) is not int or payload.get('schema_version') != 1
                or payload.get('feature_schema') != FEATURE_SCHEMA or payload.get('input') != INPUT
                or any(type(payload['input'][key]) is not int for key in INPUT)):
            raise ValueError('Unsupported spatial model schema/input.')
        result = cls()
        result.kind = payload.get('kind')
        result.mean = _array(payload['mean'], (FEATURE_COUNT,), 'mean')
        result.scale = _array(payload['scale'], (FEATURE_COUNT,), 'scale')
        if np.any(result.scale < 1e-6):
            raise ValueError('Invalid spatial scale.')
        if result.kind == 'linear':
            result.weights = _array(payload['weights'], (FEATURE_COUNT,), 'weights')
            result.bias = float(_array(payload['bias'], (), 'bias'))
        elif result.kind == 'forest':
            trees = payload.get('trees')
            if not isinstance(trees, list) or not 1 <= len(trees) <= 256:
                raise ValueError('Invalid spatial forest.')
            result.trees = []
            for tree in trees:
                count = len(tree['feature'])
                if not 1 <= count <= 10000:
                    raise ValueError('Invalid spatial tree size.')
                arrays = {name: _array(tree[name], (count,), 'tree '+name)
                          for name in ('feature', 'threshold', 'left', 'right', 'blocked_probability')}
                for index in range(count):
                    feature = arrays['feature'][index]
                    if feature == -2:
                        continue
                    if feature != int(feature) or not 0 <= feature < FEATURE_COUNT:
                        raise ValueError('Invalid spatial tree feature.')
                    for branch in ('left', 'right'):
                        child = arrays[branch][index]
                        if child != int(child) or not index < child < count:
                            raise ValueError('Invalid spatial tree branch.')
                if np.any((arrays['blocked_probability'] < 0) | (arrays['blocked_probability'] > 1)):
                    raise ValueError('Invalid spatial tree probabilities.')
                result.trees.append(arrays)
        else:
            raise ValueError('Unsupported spatial estimator.')
        thresholds = payload['thresholds']
        result.clear_max = float(thresholds['clear_max'])
        result.blocked_min = float(thresholds['blocked_min'])
        if not 0 <= result.clear_max < result.blocked_min <= 1:
            raise ValueError('Invalid spatial thresholds.')
        result._metadata = {key: payload.get(key) for key in ('model_id', 'trained_at', 'training')}
        result._metadata.update(feature_schema=FEATURE_SCHEMA, feature_count=FEATURE_COUNT,
                                kind=result.kind, thresholds=dict(thresholds), input=dict(INPUT),
                                requires_confirmed_open=True, installed=False)
        return result

    def metadata(self):
        return json.loads(json.dumps(self._metadata))

    def score_features(self, features):
        z = (_array(features, (FEATURE_COUNT,), 'input features') - self.mean) / self.scale
        if not np.isfinite(z).all():
            raise ValueError('Non-finite spatial normalization.')
        if self.kind == 'linear':
            logit = float(self.weights @ z + self.bias)
            return 1 / (1 + math.exp(-logit)) if logit >= 0 else math.exp(logit) / (1 + math.exp(logit))
        # sklearn's tree predictors evaluate float32 input; match their split
        # boundaries even for values within one float32 rounding step.
        z = z.astype(np.float32)
        values = []
        for tree in self.trees:
            node = 0
            while tree['feature'][node] != -2:
                feature = int(tree['feature'][node])
                node = int(tree['left'][node] if z[feature] <= tree['threshold'][node] else tree['right'][node])
            values.append(tree['blocked_probability'][node])
        return float(np.mean(values))

    def predict(self, data, *, rotation_degrees=90):
        try:
            if type(rotation_degrees) is not int or rotation_degrees != 90:
                raise ValueError('Spatial rotation differs from calibration.')
            score = self.score_features(extract_features(data))
            state = 'open_clear' if score <= self.clear_max else 'open_blocked' if score >= self.blocked_min else 'unknown'
            return {'state': state, 'blocked_score': score, 'error': None,
                    'probabilities': {'open_clear': 1-score, 'open_blocked': score},
                    'clear_max': self.clear_max, 'blocked_min': self.blocked_min}
        except (ValueError, OSError, FloatingPointError, OverflowError, Image.DecompressionBombError) as exc:
            return {'state': 'unknown', 'blocked_score': None, 'error': str(exc)[:300]}
