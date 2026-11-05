"""Fixed-view three-state MobileNet with a contrast check before inference."""
import base64
import binascii
import hashlib
from io import BytesIO
import math
from pathlib import Path
import sys

import numpy as np
from PIL import Image

from mobilenet_head import INPUT, MEAN, STD, letterboxed_regions

CLASSES = ('closed', 'open_clear', 'open_blocked')
FEATURE_SCHEMA = 'mobilenetv3large-portrait-scene-v1'
ROIS = ((0, 0, 720, 1280), (0, 0, 400, 1200), (190, 350, 590, 1280))
SIZE = (192, 320)
ASSUMED_CLOSED = 'low_contrast_assumed_closed'


def frame_reason(image):
    if image.size != (INPUT['width'], INPUT['height']):
        return 'invalid_geometry'
    gray = image.convert('L')
    low, high = gray.getextrema()
    if low == high:
        return 'blank'
    header = gray.crop((0, 38, 288, 512))
    pixels = np.asarray(header, dtype=np.float32)
    if np.abs(np.diff(pixels, axis=1)).mean() >= .18 * 255:
        return 'noise'
    small = np.asarray(header.resize((10, 15), Image.Resampling.BILINEAR), dtype=np.float32)
    low, high = np.quantile(small, [.05, .95])
    return 'low_contrast' if high - low < .5 else 'readable'


class JointSceneClassifier:
    clearance_enabled = True

    @classmethod
    def from_dict(cls, payload):
        if (payload.get('schema_version') != 3 or payload.get('feature_schema') != FEATURE_SCHEMA
                or payload.get('input') != INPUT or payload.get('classes') != list(CLASSES)):
            raise ValueError('Invalid three-state MobileNet calibration.')
        identity = {key: payload.get(key) for key in ('model_id', 'trained_at', 'scene_id')}
        if any(not isinstance(value, str) or not 1 <= len(value) <= 200 for value in identity.values()):
            raise ValueError('Three-state MobileNet identity is missing.')
        gates = payload.get('thresholds')
        if (not isinstance(gates, dict) or gates.keys() != {'closed', 'open', 'clear'}
                or any(type(value) not in (float, int) or not math.isfinite(value)
                       or not .5 <= value < 1 for value in gates.values())
                or gates['closed'] + gates['open'] <= 1):
            raise ValueError('Invalid three-state MobileNet thresholds.')
        encoded = payload.get('onnx_base64')
        if not isinstance(encoded, str):
            raise ValueError('Missing three-state MobileNet graph.')
        try:
            raw = base64.b64decode(encoded, validate=True)
        except (ValueError, binascii.Error) as exc:
            raise ValueError('Invalid three-state MobileNet encoding.') from exc
        digest = hashlib.sha256(raw).hexdigest()
        if digest != payload.get('onnx_sha256'):
            raise ValueError('Three-state MobileNet checksum mismatch.')
        vendor = Path(__file__).resolve().parent / 'vendor'
        if vendor.is_dir() and str(vendor) not in sys.path:
            sys.path.insert(0, str(vendor))
        try:
            import onnxruntime as ort
            options = ort.SessionOptions()
            options.intra_op_num_threads = 2
            options.inter_op_num_threads = 1
            options.add_session_config_entry('session.intra_op.allow_spinning', '0')
            options.add_session_config_entry('session.inter_op.allow_spinning', '0')
            session = ort.InferenceSession(raw, options, providers=['CPUExecutionProvider'])
        except Exception as exc:
            raise ValueError('Could not load the three-state MobileNet graph.') from exc
        inputs, outputs = session.get_inputs(), session.get_outputs()
        if (len(inputs) != 1 or inputs[0].name != 'images'
                or inputs[0].shape != [len(ROIS), 3, SIZE[1], SIZE[0]]
                or len(outputs) != 1 or outputs[0].name != 'logits'
                or outputs[0].shape != [1, len(CLASSES)]):
            raise ValueError('Unexpected three-state MobileNet graph interface.')
        result = cls()
        result.session = session
        result.gates = dict(gates)
        result.identity = identity
        result.digest = digest
        return result

    def metadata(self):
        return {**self.identity, 'available': True, 'error': None, 'schema_version': 3,
                'feature_schema': FEATURE_SCHEMA, 'input': dict(INPUT), 'classes': list(CLASSES),
                'pipeline': 'visibility_then_joint_scene', 'low_contrast_policy': 'assumed_closed',
                'thresholds': dict(self.gates), 'onnx_sha256': self.digest,
                'clearance_enabled': self.clearance_enabled}

    def predict(self, jpeg, *, rotation_degrees):
        result = dict(state='unknown', confidence=None, probabilities={}, reference_rms=None,
                      door_state='unknown', door_view_match=False, view_match=False,
                      pipeline_stage='visibility_filter',
                      clearance_evaluated=False, error=None)
        try:
            if type(rotation_degrees) is not int or rotation_degrees != INPUT['rotation_degrees']:
                raise ValueError('Camera rotation differs from model calibration.')
            with Image.open(BytesIO(jpeg)) as image:
                reason = frame_reason(image)
                if reason == 'low_contrast':
                    return {**result, 'state': 'closed', 'door_state': 'closed',
                            'pipeline_stage': ASSUMED_CLOSED}
                if reason != 'readable':
                    return {**result, 'rejection_reason': reason}
                pixels = letterboxed_regions(image, ROIS, SIZE).astype(np.float32) / 255
            values = np.ascontiguousarray(((pixels - MEAN) / STD).transpose(0, 3, 1, 2))
            logits = np.asarray(self.session.run(['logits'], {'images': values})[0], dtype=np.float64)
            if logits.shape != (1, len(CLASSES)) or not np.isfinite(logits).all():
                raise ValueError('Invalid three-state MobileNet output.')
            exp = np.exp(logits[0] - logits.max())
            closed, clear, blocked = (exp / exp.sum()).tolist()
            if closed >= self.gates['closed']:
                state, door_state, confidence = 'closed', 'closed', closed
            elif 1 - closed < self.gates['open']:
                state, door_state, confidence = 'unknown', 'unknown', None
            elif clear >= self.gates['clear']:
                state, door_state, confidence = 'open_clear', 'open', clear
            else:
                state, door_state, confidence = 'open_blocked', 'open', blocked
            return {**result, 'state': state, 'door_state': door_state, 'confidence': confidence,
                    'door_view_match': door_state != 'unknown', 'view_match': state != 'unknown',
                    'pipeline_stage': 'joint_scene',
                    'probabilities': dict(zip(CLASSES, (closed, clear, blocked))),
                    'clearance_evaluated': door_state == 'open'}
        except (ValueError, OSError, RuntimeError, Image.DecompressionBombError) as exc:
            return {**result, 'rejection_reason': 'invalid_frame', 'error': str(exc)[:300]}
