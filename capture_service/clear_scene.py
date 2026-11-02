"""Positive-only clear-view candidate. An anomaly is not an object diagnosis.

Uses a fixed camera and separately confirmed OPEN door. NumPy/Pillow inference;
the RBF support vectors are fitted only on reviewed clear views/lighting.
"""
from io import BytesIO
import json
import math
from pathlib import Path

import numpy as np
from PIL import Image

from spatial_clearance import FEATURE_COUNT, FEATURE_SCHEMA as DESCRIPTOR_SCHEMA, INPUT, extract_features

MODEL_SCHEMA = 'clear-scene-spatial-rbf-v1'
FEATURE_SCHEMA = MODEL_SCHEMA


def _array(value, shape, name):
    try:
        result = np.asarray(value, dtype=np.float64)
    except (ValueError, TypeError, OverflowError):
        raise ValueError('Invalid clear-scene '+name) from None
    if result.shape != shape or not np.isfinite(result).all():
        raise ValueError('Invalid clear-scene '+name)
    return result


class ClearSceneClassifier:
    @classmethod
    def load(cls, path):
        path = Path(path)
        if path.stat().st_size > 24 * 1024 * 1024:
            raise ValueError('Clear-scene model exceeds size limit.')
        return cls.from_dict(json.loads(path.read_text(encoding='utf-8')))

    @classmethod
    def from_dict(cls, payload):
        if (not isinstance(payload, dict) or type(payload.get('schema_version')) is not int
                or payload['schema_version'] != 1 or payload.get('model_schema') != MODEL_SCHEMA
                or payload.get('feature_schema') != FEATURE_SCHEMA or payload.get('descriptor_schema') != DESCRIPTOR_SCHEMA
                or payload.get('normal_label') != 'clear'
                or payload.get('input') != INPUT or any(type(payload['input'][key]) is not int for key in INPUT)):
            raise ValueError('Unsupported clear-scene model schema/input.')
        model = cls()
        model.center = _array(payload['center'], (FEATURE_COUNT,), 'center')
        model.scale = _array(payload['scale'], (FEATURE_COUNT,), 'scale')
        if np.any(model.scale < 1e-6):
            raise ValueError('Invalid clear-scene feature scale.')
        vectors = payload.get('support_vectors')
        if not isinstance(vectors, list) or not 1 <= len(vectors) <= 256:
            raise ValueError('Clear-scene model requires 1 to 256 support vectors.')
        model.support_vectors = _array(vectors, (len(vectors), FEATURE_COUNT), 'support vectors')
        model.support_weights = _array(payload['support_weights'], (len(vectors),), 'support weights')
        if np.any(model.support_weights < 0) or abs(float(model.support_weights.sum())-1) > 1e-6:
            raise ValueError('Clear-scene support weights must be a nonnegative unit sum.')
        gamma = payload.get('gamma')
        if isinstance(gamma, bool) or not isinstance(gamma, (int, float)) or not math.isfinite(gamma) or not 0 < gamma <= 10:
            raise ValueError('Invalid clear-scene RBF width.')
        model.gamma = float(gamma)
        thresholds = payload.get('thresholds')
        if not isinstance(thresholds, dict) or set(thresholds) != {'clear_min', 'anomaly_max'}:
            raise ValueError('Invalid clear-scene thresholds.')
        for key, value in thresholds.items():
            if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
                raise ValueError('Invalid clear-scene '+key)
        model.clear_min, model.anomaly_max = float(thresholds['clear_min']), float(thresholds['anomaly_max'])
        if not 0 <= model.anomaly_max < model.clear_min <= 1 or model.clear_min < 1e-6:
            raise ValueError('Invalid clear-scene similarity boundaries.')
        training = payload.get('training', {})
        if not isinstance(training, dict) or len(json.dumps(training, allow_nan=False)) > 128 * 1024:
            raise ValueError('Invalid clear-scene training metadata.')
        model._metadata = {'model_schema': MODEL_SCHEMA, 'feature_schema': FEATURE_SCHEMA, 'descriptor_schema': DESCRIPTOR_SCHEMA,
                           'approach': 'clear_only', 'available': True,
                           'normal_label': 'clear', 'requires_confirmed_open': True,
                           'model_id': payload.get('model_id'), 'trained_at': payload.get('trained_at'),
                           'support_count': len(vectors), 'gamma': model.gamma,
                           'thresholds': dict(thresholds), 'input': dict(INPUT), 'training': training,
                           'meaning': 'Clear means similar to reviewed clear views; anomaly/unconfirmed do not identify a physical obstacle.'}
        return model

    def metadata(self):
        return json.loads(json.dumps(self._metadata))

    def score_features(self, features):
        features = _array(features, (FEATURE_COUNT,), 'input features')
        with np.errstate(over='raise', invalid='raise'):
            normalized = (features-self.center)/self.scale
            delta = self.support_vectors-normalized
            squared = np.einsum('ij,ij->i', delta, delta)
            score = float(self.support_weights @ np.exp(-self.gamma*squared))
        if not math.isfinite(score):
            raise ValueError('Non-finite clear-scene similarity.')
        return min(1., max(0., score))

    def predict(self, data, *, rotation_degrees=90):
        try:
            if type(rotation_degrees) is not int or rotation_degrees != 90:
                raise ValueError('Clear-scene rotation differs from calibration.')
            with Image.open(BytesIO(data)) as image:
                if image.size != (720, 1280):
                    raise ValueError('Clear-scene dimensions differ from calibration.')
            score = self.score_features(extract_features(data))
            state = 'clear' if score >= self.clear_min else 'anomaly' if score <= self.anomaly_max else 'unconfirmed'
            return {'state': state, 'is_clear': state == 'clear', 'similarity_score': score,
                    'clear_min': self.clear_min, 'anomaly_max': self.anomaly_max, 'error': None,
                    'assessment_note': None if state == 'clear' else 'View is not confirmed clear; this does not identify a physical obstacle.'}
        except (ValueError, OSError, FloatingPointError, OverflowError, Image.DecompressionBombError) as exc:
            return {'state': 'unconfirmed', 'is_clear': False, 'similarity_score': None,
                    'error': str(exc)[:300], 'assessment_note': 'Clearance cannot be confirmed.'}
