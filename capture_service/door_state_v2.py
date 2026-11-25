"""Experimental illumination-normalized door-position head for the fixed door ROI.

This head does not assess clearance or operate a door. In particular, the car
and floor outside the selected ROI cannot change its feature vector.
"""
from io import BytesIO
import json
import math

import numpy as np
from PIL import Image

FEATURE_SCHEMA = 'door-roi-graynorm10x15-gradients-v2'
FEATURE_COUNT = 425
INPUT = {'width': 720, 'height': 1280, 'rotation_degrees': 90}
ROI = [0.0, 0.03, 0.40, 0.40]
CLASSES = ('closed', 'open')


def extract_door_features(jpeg, *, reject_uniform=False, min_roi_quantile_range=0.):
    with Image.open(BytesIO(jpeg)) as image:
        return extract_door_features_image(image, reject_uniform=reject_uniform,
                                           min_roi_quantile_range=min_roi_quantile_range)


def extract_door_features_image(image, *, reject_uniform=False, min_roi_quantile_range=0.):
    if image.size != (INPUT['width'], INPUT['height']):
        raise ValueError('Door-position input dimensions differ from calibration.')
    box = tuple(round(v * (image.width if i % 2 == 0 else image.height)) for i, v in enumerate(ROI))
    gray = np.asarray(image.convert('L').crop(box).resize((10, 15), Image.Resampling.BILINEAR),
                      dtype=np.float64) / 255.0
    if reject_uniform and np.ptp(gray) == 0:
        raise ValueError('Door-position ROI has no visible contrast.')
    # Remove global affine illumination before any training normalization.
    # A range floor prevents flat/occluded views from amplifying JPEG noise.
    lower, upper = np.quantile(gray, [.05, .95])
    # An isolated LED or JPEG speck can make the full range nonzero even when
    # the doorway itself is unreadable. This explicit opt-in quality gate acts
    # on the raw ROI before normalization and leaves accepted feature values
    # unchanged. Older model payloads keep the exact previous behavior.
    if upper-lower < min_roi_quantile_range:
        raise ValueError('Door-position ROI has insufficient visible contrast.')
    normalized = np.clip((gray-lower)/max(float(upper-lower), .05), 0., 1.)
    return np.concatenate((normalized.ravel(), np.diff(normalized, axis=1).ravel(),
                           np.diff(normalized, axis=0).ravel()))


def _array(value, shape, name):
    try:
        result = np.asarray(value, dtype=np.float64)
    except (ValueError, TypeError, OverflowError):
        raise ValueError('Invalid door-position '+name) from None
    if result.shape != shape or not np.isfinite(result).all():
        raise ValueError('Invalid door-position '+name+' shape or non-finite value.')
    return result


class DoorStateClassifier:
    @classmethod
    def from_dict(cls, payload):
        if not isinstance(payload, dict):
            raise ValueError('Door-position model must be an object.')
        if type(payload.get('schema_version')) is not int or payload['schema_version'] != 1:
            raise ValueError('Unsupported door-position schema.')
        if payload.get('feature_schema') != FEATURE_SCHEMA or payload.get('classes') != list(CLASSES):
            raise ValueError('Unsupported door-position features or classes.')
        settings = payload.get('input')
        if (not isinstance(settings, dict) or settings != INPUT
                or any(type(settings[key]) is not int for key in INPUT)):
            raise ValueError('Door-position model requires the calibrated portrait input.')
        if payload.get('roi') != ROI:
            raise ValueError('Door-position ROI differs from the fixed calibrated region.')
        result = cls()
        result.mean = _array(payload.get('mean'), (FEATURE_COUNT,), 'mean')
        result.scale = _array(payload.get('scale'), (FEATURE_COUNT,), 'scale')
        if np.any(result.scale < 1e-6):
            raise ValueError('Door-position scales must be positive.')
        result.weights = _array(payload.get('weights'), (FEATURE_COUNT,), 'weights')
        result.bias = float(_array(payload.get('bias'), (), 'bias'))
        refs = payload.get('references')
        if not isinstance(refs, list) or not 1 <= len(refs) <= 256:
            raise ValueError('Door-position model needs 1 to 256 references.')
        result.references = _array(refs, (len(refs), FEATURE_COUNT), 'references')
        labels = payload.get('reference_labels')
        if (not isinstance(labels, list) or len(labels) != len(refs)
                or any(type(label) is not int or label not in (0, 1) for label in labels)
                or set(labels) != {0, 1}):
            raise ValueError('Door-position references require both class labels.')
        result.reference_labels = np.asarray(labels, dtype=np.int8)
        thresholds = payload.get('thresholds')
        if not isinstance(thresholds, dict) or set(thresholds) != {'min_confidence', 'max_reference_rms_by_class'}:
            raise ValueError('Invalid door-position thresholds.')
        distances = thresholds['max_reference_rms_by_class']
        if not isinstance(distances, dict) or set(distances) != set(CLASSES):
            raise ValueError('Door-position model requires both class distance gates.')
        for key, value, lower, upper in [('min_confidence', thresholds['min_confidence'], .5, .99999),
                                         *[(state, distances[state], .001, 100) for state in CLASSES]]:
            if (isinstance(value, bool) or not isinstance(value, (int, float))
                    or not math.isfinite(value) or not lower <= value <= upper):
                raise ValueError('Invalid door-position '+key)
        result.min_confidence = float(thresholds['min_confidence'])
        result.max_reference_rms_by_class = {k: float(v) for k, v in distances.items()}
        quality = payload.get('quality', {})
        if (not isinstance(quality, dict) or set(quality)-{'reject_uniform_roi', 'min_roi_quantile_range'}
                or type(quality.get('reject_uniform_roi', False)) is not bool):
            raise ValueError('Invalid door-position quality guard.')
        quantile_range = quality.get('min_roi_quantile_range', 0.)
        if (isinstance(quantile_range, bool) or not isinstance(quantile_range, (int, float))
                or not math.isfinite(quantile_range) or not 0 <= quantile_range <= 1):
            raise ValueError('Invalid door-position quality guard contrast range.')
        # Older bundles retain their exact behavior. New calibrated bundles
        # can reject uninformative uniform inputs independently of view radius.
        result.reject_uniform_roi = quality.get('reject_uniform_roi', False)
        result.min_roi_quantile_range = float(quantile_range)
        for key in ('model_id', 'trained_at'):
            if not isinstance(payload.get(key), str) or not 1 <= len(payload[key]) <= 200:
                raise ValueError('Door-position model requires a short '+key)
        training = payload.get('training', {})
        if not isinstance(training, dict) or len(json.dumps(training, allow_nan=False)) > 64 * 1024:
            raise ValueError('Invalid door-position training metadata.')
        result._metadata = {key: payload[key] for key in ('model_id', 'trained_at')}
        result._metadata.update(available=True, feature_schema=FEATURE_SCHEMA, roi=list(ROI),
                                input=dict(INPUT), thresholds=dict(thresholds), training=training,
                                quality={'reject_uniform_roi': result.reject_uniform_roi})
        if 'min_roi_quantile_range' in quality:
            result._metadata['quality']['min_roi_quantile_range'] = result.min_roi_quantile_range
        return result

    def metadata(self):
        return json.loads(json.dumps(self._metadata))

    def predict(self, jpeg, *, rotation_degrees=90):
        if type(rotation_degrees) is not int or rotation_degrees != 90:
            return self._invalid('Door-position rotation differs from calibration.')
        try:
            z = (extract_door_features(jpeg, reject_uniform=self.reject_uniform_roi,
                                      min_roi_quantile_range=self.min_roi_quantile_range) - self.mean) / self.scale
            with np.errstate(over='raise', invalid='raise'):
                logit = float(self.weights @ z + self.bias)
                # Stable sigmoid, avoiding overflow for finite extreme logits.
                open_probability = (1. / (1. + math.exp(-logit)) if logit >= 0 else
                                    math.exp(logit) / (1. + math.exp(logit)))
                candidate_index = 1 if open_probability >= .5 else 0
                references = self.references[self.reference_labels == candidate_index]
                distance = float(np.sqrt(np.min(np.mean((references-z)**2, axis=1))))
            if not math.isfinite(open_probability) or not math.isfinite(distance):
                raise ValueError('Door-position model produced non-finite values.')
            candidate = 'open' if open_probability >= .5 else 'closed'
            confidence = max(open_probability, 1-open_probability)
            view_match = distance <= self.max_reference_rms_by_class[candidate]
            state, reason, error = candidate, None, None
            if not view_match:
                state, reason, error = 'unknown', 'unfamiliar_view', 'Door-position ROI differs from calibration.'
            elif confidence < self.min_confidence:
                state, reason, error = 'unknown', 'low_confidence', 'Door position is not confident.'
            return {'state': state, 'candidate_state': candidate, 'confidence': confidence,
                    'view_match': view_match, 'rejection_reason': reason, 'error': error,
                    'reference_rms': distance,
                    'probabilities': {'closed': 1-open_probability, 'open': open_probability}}
        except (ValueError, OSError, FloatingPointError, OverflowError, Image.DecompressionBombError) as exc:
            return self._invalid(str(exc)[:300])

    @staticmethod
    def _invalid(message):
        return {'state': 'unknown', 'candidate_state': None, 'confidence': None,
                'view_match': False, 'rejection_reason': 'invalid_frame', 'error': message,
                'reference_rms': None, 'probabilities': {}}
