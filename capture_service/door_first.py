"""Two independently fitted models, evaluated strictly in door-first order.

Closed and uncertain door positions never invoke clearance. The clear-only
head accepts a known clear scene; a mismatch is not a semantic object label.
"""
from io import BytesIO
import json
import math

from PIL import Image

INPUT = {'rotation_degrees': 90, 'width': 720, 'height': 1280}
FEATURE_SCHEMA = 'door-first-v1'
CLASSES = ['closed', 'open_clear', 'open_blocked']


class DoorFirstClassifier:
    @classmethod
    def from_dict(cls, payload):
        if (not isinstance(payload, dict) or type(payload.get('schema_version')) is not int
                or payload['schema_version'] != 2 or payload.get('feature_schema') != FEATURE_SCHEMA
                or payload.get('input') != INPUT
                or any(type(payload['input'][key]) is not int for key in INPUT)):
            raise ValueError('Unsupported door-first model schema/input.')
        if any(key in payload for key in ('weights', 'mean', 'scale', 'bias', 'references')):
            raise ValueError('Door-first models must not contain a legacy global scene head.')
        for key in ('model_id', 'trained_at', 'scene_id'):
            if not isinstance(payload.get(key), str) or not 1 <= len(payload[key]) <= 200:
                raise ValueError('Door-first model requires a short '+key+'.')
        result = cls()
        result.clearance_enabled = payload.get('clearance_enabled', False)
        if type(result.clearance_enabled) is not bool:
            raise ValueError('clearance_enabled must be a boolean.')
        reason = payload.get('clearance_disabled_reason')
        if reason is not None and (not isinstance(reason, str) or not reason.strip() or len(reason) > 500):
            raise ValueError('Invalid clearance-disabled explanation.')
        if not result.clearance_enabled and reason is None:
            raise ValueError('Disabled clearance requires an explanation.')
        result.clearance_disabled_reason = reason.strip() if not result.clearance_enabled else None
        door = payload.get('door_model')
        if not isinstance(door, dict):
            raise ValueError('Door-first mode requires the independent normalized door-position model.')
        if door.get('feature_schema') == 'door-roi-graynorm10x15-gradients-v2':
            from door_state_v2 import DoorStateClassifier
        elif door.get('feature_schema') in ('mobilenetv3small-door-roi-v1','mobilenetv3small-door-height-v1'):
            from mobilenet_head import MobileNetHead as DoorStateClassifier
        else:raise ValueError('Unsupported door-position model features.')
        result.door_model = DoorStateClassifier.from_dict(door)
        clearance = payload.get('clearance_model')
        if not isinstance(clearance, dict):
            raise ValueError('Door-first model requires a separate clearance model.')
        schema = clearance.get('feature_schema')
        if schema == 'threshold-hatch-hog-gray-v1':
            from spatial_clearance import SpatialClearanceClassifier as ClearModel
            result.clear_only = False
        elif schema == 'clear-scene-spatial-rbf-v1':
            from clear_scene import ClearSceneClassifier as ClearModel
            result.clear_only = True
        elif schema in ('mobilenetv3small-clearance-rois-v1','mobilenetv3small-clearance-context-rois-v1',
                        'cnn-clearance-small-hr-v2','cnn-clearance-large-v2','cnn-clearance-large-hr-v2','cnn-clearance-strip-v2'):
            from mobilenet_head import MobileNetHead as ClearModel
            result.clear_only = False
        elif schema in ('mobilenetv3small-hog-fusion-v1','cnn-spatial-hog-fusion-v2'):
            from mobilenet_fusion import MobileNetFusion as ClearModel
            result.clear_only = False
        else:
            raise ValueError('Unsupported door-first clearance model features.')
        try:
            result.clearance_model = ClearModel.from_dict(clearance)
        except (KeyError, TypeError, IndexError) as exc:
            raise ValueError('Invalid clearance model.') from exc
        training = payload.get('training', {})
        if not isinstance(training, dict) or len(json.dumps(training, allow_nan=False)) > 64*1024:
            raise ValueError('Invalid door-first training metadata.')
        result.min_confidence = .8  # Compatibility for legacy advisory-policy callers.
        result._metadata = {key: payload[key] for key in ('model_id', 'trained_at', 'scene_id')}
        result._metadata.update(
            available=True, schema_version=2, feature_schema=FEATURE_SCHEMA, classes=CLASSES,
            input=dict(INPUT), training=training, clearance_enabled=result.clearance_enabled,
            clearance_disabled_reason=result.clearance_disabled_reason, error=None,
            pipeline='door_position_then_clearance',
            door_model=result.door_model.metadata(),
            clearance_model={**result.clearance_model.metadata(), 'available': True, 'installed': True})
        return result

    def metadata(self):
        return json.loads(json.dumps(self._metadata))

    def _base(self):
        return {'state': 'unknown', 'raw_scene_state': 'unknown', 'legacy_scene_state': None,
                'confidence': None, 'probabilities': {}, 'reference_rms': None,
                'candidate_state': None, 'view_match': False, 'rejection_reason': None,
                'raw_rejection_reason': None, 'error': None,
                'door_model_available': True, 'door_state': 'unknown', 'door_confidence': None,
                'door_view_match': False, 'door_min_confidence': self.door_model.min_confidence,
                'clearance_enabled': self.clearance_enabled,
                'clearance_disabled_reason': self.clearance_disabled_reason,
                'clearance_evaluated': False, 'clearance_assessment': 'not_evaluated',
                'clearance_score': None, 'clearance_threshold': None,
                'clearance_score_kind': None, 'pipeline_stage': 'door_position'}

    def predict(self, jpeg, *, rotation_degrees):
        out = self._base()
        try:
            if type(rotation_degrees) is not int or rotation_degrees != INPUT['rotation_degrees']:
                raise ValueError('Camera rotation differs from calibration.')
            with Image.open(BytesIO(jpeg)) as image:
                if image.size != (INPUT['width'], INPUT['height']):
                    raise ValueError('Camera dimensions differ from calibration.')
            door = self.door_model.predict(jpeg, rotation_degrees=rotation_degrees)
            confidence = door.get('confidence')
            valid = (door.get('state') in ('closed', 'open') and door.get('view_match') is True
                     and isinstance(confidence, (int, float)) and not isinstance(confidence, bool)
                     and math.isfinite(confidence) and self.door_model.min_confidence <= confidence <= 1)
            out.update(door_state=door.get('state', 'unknown'), door_confidence=confidence,
                       door_view_match=door.get('view_match') is True)
            if not valid:
                out.update(error='Door position could not be confirmed.', rejection_reason='door_unconfirmed',
                           raw_rejection_reason='door_unconfirmed')
                return out
            if door['state'] == 'closed':
                out.update(state='closed', raw_scene_state='closed', candidate_state='closed',
                           confidence=confidence, view_match=True)
                return out
            out['pipeline_stage'] = 'clearance'
            if not self.clearance_enabled:
                out.update(error=self.clearance_disabled_reason, rejection_reason='clearance_disabled',
                           raw_rejection_reason='clearance_disabled')
                return out
            assessment = self.clearance_model.predict(jpeg, rotation_degrees=rotation_degrees)
            out['clearance_evaluated'] = True
            if assessment.get('error'):
                raise ValueError(str(assessment['error']))
            if self.clear_only:
                raw = assessment.get('state')
                if raw not in ('clear', 'anomaly', 'unconfirmed'):
                    raise ValueError('Invalid clear-scene assessment.')
                score = assessment.get('similarity_score')
                if score is not None and (isinstance(score, bool) or not isinstance(score, (int, float)) or not math.isfinite(score)):
                    raise ValueError('Non-finite clear-scene score.')
                threshold = assessment.get('clear_min')
                if (isinstance(threshold, bool) or not isinstance(threshold, (int, float)) or not math.isfinite(threshold)):
                    raise ValueError('Invalid clear-scene threshold.')
                confirmed = (raw == 'clear' and assessment.get('is_clear') is True
                             and score is not None and score >= threshold and assessment.get('error') is None)
                out.update(clearance_assessment=raw, clearance_score=score,
                           clearance_threshold=threshold, clearance_score_kind='clear_similarity',
                           state='open_clear' if confirmed else 'unknown',
                           raw_scene_state='open_clear' if confirmed else 'unknown',
                           candidate_state='open_clear' if confirmed else None, view_match=confirmed)
                if not confirmed:
                    out.update(error=assessment.get('error') or 'View does not match a learned clear scene.',
                               rejection_reason='not_clear', raw_rejection_reason='not_clear')
            else:
                score = assessment.get('blocked_score')
                if (isinstance(score, bool) or not isinstance(score, (int, float))
                        or not math.isfinite(score) or not 0 <= score <= 1):
                    raise ValueError(assessment.get('error') or 'Invalid clearance score.')
                state = assessment['state']
                if state not in ('open_clear', 'open_blocked', 'unknown'):
                    raise ValueError('Invalid clearance state.')
                out.update(state=state, raw_scene_state=state, candidate_state='open_blocked' if score >= .5 else 'open_clear',
                           confidence=max(score, 1.-score), probabilities={'closed': 0., 'open_clear': 1.-score, 'open_blocked': score},
                           view_match=state != 'unknown', clearance_assessment=state,
                           clearance_score=score, clearance_score_kind='blocked_vote', clearance_threshold=self.clearance_model.clear_max)
                if state == 'unknown':
                    out.update(error='Clearance model is uncertain; check the live view.',
                               rejection_reason='clearance_uncertain', raw_rejection_reason='clearance_uncertain')
            return out
        except (ValueError, TypeError, KeyError, OSError, RuntimeError, OverflowError, FloatingPointError, Image.DecompressionBombError) as exc:
            if out['pipeline_stage'] == 'clearance' and out['door_state'] == 'open':
                out.update(state='unknown', raw_scene_state='unknown', confidence=None, probabilities={},
                           candidate_state=None, view_match=False, clearance_evaluated=True,
                           clearance_assessment='error', clearance_score=None, clearance_threshold=None,
                           error=str(exc)[:300] or 'Clear-path check failed.',
                           rejection_reason='clearance_error', raw_rejection_reason='clearance_error')
                return out
            out = self._base()
            out.update(error=str(exc)[:300] or 'Invalid camera frame.', rejection_reason='invalid_frame',
                       raw_rejection_reason='invalid_frame')
            return out
