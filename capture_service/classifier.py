"""Small, inspectable fixed-scene classifier. No executable model serialization.

This is an advisory prototype, not a garage-door safety controller. A model is
valid only for the camera position, orientation and scene used for training.
"""
from io import BytesIO
import json
import math
from pathlib import Path

import numpy as np
from PIL import Image

CLASSES = ('closed', 'open_clear', 'open_blocked')
FEATURE_SCHEMA = 'rgb16x28-gradients-v1'
FEATURE_COUNT = 2196
INPUT = {'rotation_degrees': 90, 'width': 720, 'height': 1280}
MAX_MODEL_BYTES = 24 * 1024 * 1024


def extract_features(jpeg):
    """Return deterministic RGB and luminance-gradient features, float64[2196]."""
    with Image.open(BytesIO(jpeg)) as image:
        if image.width * image.height > 8_000_000:
            raise ValueError('Camera frame is too large.')
        rgb = np.asarray(image.convert('RGB').resize((16, 28), Image.Resampling.BILINEAR),
                         dtype=np.float64) / 255.0
    gray = rgb @ np.array([.299, .587, .114])
    return np.concatenate((rgb.ravel(), np.diff(gray, axis=1).ravel(),
                           np.diff(gray, axis=0).ravel()))


def _array(value, shape, name):
    try:
        result = np.asarray(value, dtype=np.float64)
    except (ValueError, TypeError, OverflowError):
        raise ValueError('Invalid model '+name+'.') from None
    if result.shape != shape or not np.isfinite(result).all():
        raise ValueError('Invalid model '+name+' shape or non-finite value.')
    return result


class LinearSceneClassifier:
    @classmethod
    def load(cls, path):
        path = Path(path)
        if path.stat().st_size > MAX_MODEL_BYTES:
            raise ValueError('Model exceeds the size limit.')
        with path.open('r', encoding='utf-8') as stream:
            payload = json.load(stream)
        return cls.from_dict(payload)

    @classmethod
    def from_dict(cls, payload):
        if not isinstance(payload, dict):
            raise ValueError('Model must be a JSON object.')
        if type(payload.get('schema_version')) is int and payload['schema_version'] == 2:
            from door_first import DoorFirstClassifier
            return DoorFirstClassifier.from_dict(payload)
        if type(payload.get('schema_version')) is int and payload['schema_version'] == 3:
            from joint_scene import JointSceneClassifier
            return JointSceneClassifier.from_dict(payload)
        if type(payload.get('schema_version')) is not int or payload['schema_version'] != 1:
            raise ValueError('Unsupported model schema.')
        if payload.get('feature_schema') != FEATURE_SCHEMA or payload.get('classes') != list(CLASSES):
            raise ValueError('Unsupported model features or class mapping.')
        input_settings = payload.get('input')
        if (not isinstance(input_settings, dict) or input_settings != INPUT
                or any(type(input_settings[key]) is not int for key in INPUT)):
            raise ValueError('Model input must be the calibrated 720 x 1280 portrait view at 90 degrees.')
        result = cls()
        result.clearance_enabled = payload.get('clearance_enabled', True)
        if type(result.clearance_enabled) is not bool:
            raise ValueError('Model clearance_enabled must be a boolean.')
        reason = payload.get('clearance_disabled_reason')
        if reason is not None and (not isinstance(reason, str) or not reason.strip() or len(reason) > 500):
            raise ValueError('Model clearance_disabled_reason must be a short nonempty explanation.')
        if not result.clearance_enabled and reason is None:
            raise ValueError('Disabled clearance requires clearance_disabled_reason.')
        result.clearance_disabled_reason = reason.strip() if not result.clearance_enabled else None
        result.mean = _array(payload.get('mean'), (FEATURE_COUNT,), 'mean')
        result.scale = _array(payload.get('scale'), (FEATURE_COUNT,), 'scale')
        if np.any(result.scale < 1e-6):
            raise ValueError('Model feature scales must be positive and at least 0.000001.')
        result.weights = _array(payload.get('weights'), (3, FEATURE_COUNT), 'weights')
        result.bias = _array(payload.get('bias'), (3,), 'bias')
        refs = payload.get('references')
        if not isinstance(refs, list) or not 1 <= len(refs) <= 256:
            raise ValueError('Model requires 1 to 256 reference feature vectors.')
        result.references = _array(refs, (len(refs), FEATURE_COUNT), 'references')
        thresholds = payload.get('thresholds')
        if not isinstance(thresholds, dict) or set(thresholds) != {'min_confidence', 'max_reference_rms'}:
            raise ValueError('Model requires confidence and reference-distance thresholds.')
        for key, lower, upper in [('min_confidence', .5, .99999), ('max_reference_rms', .001, 100)]:
            value = thresholds[key]
            if (isinstance(value, bool) or not isinstance(value, (int, float))
                    or not math.isfinite(value) or not lower <= value <= upper):
                raise ValueError('Invalid model threshold '+key+'.')
        result.min_confidence = float(thresholds['min_confidence'])
        result.max_reference_rms = float(thresholds['max_reference_rms'])
        result.clearance_model = None
        if 'clearance_model' in payload:
            clearance_payload = payload['clearance_model']
            if (not isinstance(clearance_payload, dict)
                    or clearance_payload.get('feature_schema') != 'threshold-hatch-hog-gray-v1'):
                raise ValueError('Unsupported clearance model features.')
            from spatial_clearance import SpatialClearanceClassifier
            try:
                result.clearance_model = SpatialClearanceClassifier.from_dict(clearance_payload)
            except (KeyError, TypeError, IndexError) as exc:
                raise ValueError('Invalid embedded clearance model.') from exc
        result.door_model = None
        if 'door_model' in payload:
            door_payload = payload['door_model']
            if not isinstance(door_payload, dict):
                raise ValueError('Door-position model must be an object.')
            if door_payload.get('feature_schema') == 'door-roi-rgb12x18-gradients-v1':
                from door_state import DoorStateClassifier
            elif door_payload.get('feature_schema') == 'door-roi-graynorm10x15-gradients-v2':
                from door_state_v2 import DoorStateClassifier
            else:
                raise ValueError('Unsupported door-position feature schema.')
            result.door_model = DoorStateClassifier.from_dict(door_payload)
        if result.clearance_model is not None and result.door_model is None:
            raise ValueError('Localized clearance requires an independent door-position model.')
        for key in ('model_id', 'trained_at', 'scene_id'):
            if not isinstance(payload.get(key), str) or not 1 <= len(payload[key]) <= 200:
                raise ValueError('Model requires a short '+key+'.')
        training = payload.get('training', {})
        if not isinstance(training, dict):
            raise ValueError('Model training metadata must be an object.')
        # Also reject non-standard JSON NaN/Infinity in ancillary metadata.
        if len(json.dumps(training, allow_nan=False)) > 64 * 1024:
            raise ValueError('Model training metadata is too large.')
        result._metadata = {key: payload[key] for key in ('model_id', 'trained_at', 'scene_id')}
        result._metadata.update({'available': True, 'schema_version': 1,
                                 'feature_schema': FEATURE_SCHEMA, 'classes': list(CLASSES),
                                 'input': dict(INPUT), 'training': training,
                                 'clearance_enabled': result.clearance_enabled,
                                 'clearance_disabled_reason': result.clearance_disabled_reason,
                                 'thresholds': dict(thresholds), 'error': None,
                                 'door_model': result.door_model.metadata() if result.door_model is not None
                                 else {'available': False},
                                 'clearance_model': {**result.clearance_model.metadata(), 'available': True, 'installed': True}
                                 if result.clearance_model is not None else {'available': False}})
        return result

    def metadata(self):
        # Metadata is JSON data, separate from large runtime weight arrays.
        return json.loads(json.dumps(self._metadata))

    def predict(self, jpeg, *, rotation_degrees):
        door = {'door_model_available': self.door_model is not None,
                'clearance_enabled': self.clearance_enabled,
                'clearance_disabled_reason': self.clearance_disabled_reason,
                'door_state': 'unknown' if self.door_model is not None else None,
                'door_confidence': None, 'door_view_match': False,
                'door_min_confidence': self.door_model.min_confidence if self.door_model is not None else None}
        if type(rotation_degrees) is not int or rotation_degrees != INPUT['rotation_degrees']:
            return {**door, 'state': 'unknown', 'raw_scene_state': None, 'confidence': None, 'probabilities': {},
                    'reference_rms': None, 'candidate_state': None, 'view_match': False,
                    'rejection_reason': 'invalid_frame',
                    'error': 'Camera rotation differs from model calibration.'}
        try:
            with Image.open(BytesIO(jpeg)) as image:
                if image.size != (INPUT['width'], INPUT['height']):
                    raise ValueError('Camera dimensions differ from model calibration.')
            if self.door_model is not None:
                door_prediction = self.door_model.predict(jpeg, rotation_degrees=rotation_degrees)
                door.update(door_state=door_prediction['state'],
                            door_confidence=door_prediction['confidence'],
                            door_view_match=door_prediction['view_match'])
            z = (extract_features(jpeg) - self.mean) / self.scale
            with np.errstate(over='raise', invalid='raise'):
                logits = self.weights @ z + self.bias
                values = np.exp(logits - logits.max())
                probabilities = values / values.sum()
                distance = float(np.sqrt(np.min(np.mean((self.references - z) ** 2, axis=1))))
            if not np.isfinite(probabilities).all() or not math.isfinite(distance):
                raise ValueError('Model produced non-finite values.')
            index = int(np.argmax(probabilities))
            confidence = float(probabilities[index])
            error = None
            state = CLASSES[index]
            candidate_state = state
            view_match = distance <= self.max_reference_rms
            rejection_reason = None
            if distance > self.max_reference_rms:
                state, error = 'unknown', 'View differs from the calibrated training examples.'
                rejection_reason = 'unfamiliar_view'
            elif confidence < self.min_confidence:
                state, error = 'unknown', 'Model confidence is below the acceptance threshold.'
                rejection_reason = 'low_confidence'
            legacy_scene_state = state
            if self.clearance_model is not None:
                clearance = self.clearance_model.predict(jpeg, rotation_degrees=rotation_degrees)
                score = clearance.get('blocked_score')
                if score is None:
                    state, error, rejection_reason = 'unknown', clearance.get('error') or 'Invalid clearance frame.', 'invalid_frame'
                    probabilities, confidence, candidate_state = np.array([0., 0., 0.]), None, None
                    view_match, distance = False, None
                else:
                    state = clearance['state']
                    probabilities = np.array([0., 1.-score, score])
                    candidate_state = 'open_blocked' if score >= .5 else 'open_clear'
                    confidence = float(max(score, 1.-score))
                    view_match, distance = state in ('open_clear', 'open_blocked'), None
                    error = None if view_match else 'Clearance model is uncertain; check the live view.'
                    rejection_reason = None if view_match else 'clearance_uncertain'
            raw_scene_state, raw_rejection_reason = state, rejection_reason
            if not self.clearance_enabled:
                state, error, rejection_reason = 'unknown', self.clearance_disabled_reason, 'clearance_disabled'
            return {**door, 'state': state, 'raw_scene_state': raw_scene_state,
                    'legacy_scene_state': legacy_scene_state,
                    'raw_rejection_reason': raw_rejection_reason, 'confidence': confidence,
                    'probabilities': dict(zip(CLASSES, map(float, probabilities))),
                    'reference_rms': distance, 'error': error, 'candidate_state': candidate_state,
                    'view_match': view_match, 'rejection_reason': rejection_reason}
        except (ValueError, OSError, FloatingPointError, Image.DecompressionBombError) as exc:
            # Neither head can make a claim from an invalid/corrupt input.
            door.update(door_state='unknown' if self.door_model is not None else None,
                        door_confidence=None, door_view_match=False)
            return {**door, 'state': 'unknown', 'raw_scene_state': None, 'confidence': None, 'probabilities': {},
                    'reference_rms': None, 'candidate_state': None, 'view_match': False,
                    'rejection_reason': 'invalid_frame',
                    'error': str(exc)[:300] or 'Invalid camera frame.'}
