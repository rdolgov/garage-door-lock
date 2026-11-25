"""Fixed-view three-state MobileNet with a contrast check before inference."""
import base64
import binascii
import hashlib
import math
from pathlib import Path
import sys

import numpy as np
from PIL import Image

from decoded_frame import DecodedFrame
from mobilenet_head import INPUT, MEAN, STD, letterboxed_regions, normalized_letterboxed_regions

CLASSES = ('closed', 'open_clear', 'open_blocked')
FEATURE_SCHEMA = 'mobilenetv3large-portrait-scene-v1'
ROIS = ((0, 0, 720, 1280), (0, 0, 400, 1200), (190, 350, 590, 1280))
SIZE = (192, 320)
ASSUMED_CLOSED = 'low_contrast_assumed_closed'
MOTION_THRESHOLD = 0.19152832108539555
SPLIT_RUNTIME = 'litert-selective-fp16'


def graph_bytes(encoded, expected):
    if not isinstance(encoded, str):
        raise ValueError('Missing three-state MobileNet graph.')
    try:
        data = base64.b64decode(encoded, validate=True)
    except (ValueError, binascii.Error) as exc:
        raise ValueError('Invalid three-state MobileNet encoding.') from exc
    if hashlib.sha256(data).hexdigest() != expected:
        raise ValueError('Three-state MobileNet checksum mismatch.')
    return data


def split_graphs(payload):
    graphs = payload.get('tflite_split')
    if (not isinstance(graphs, dict) or set(graphs) != {'encoder', 'head'}
            or {'onnx_base64', 'tflite_base64', 'tflite_sha256'} & payload.keys()):
        raise ValueError('Expected exactly two selective FP16 graphs.')
    raw = []
    digests = []
    for name in ('encoder', 'head'):
        graph = graphs[name]
        if not isinstance(graph, dict) or set(graph) != {'base64', 'sha256'}:
            raise ValueError('Missing selective FP16 graph details.')
        raw.append(graph_bytes(graph['base64'], graph['sha256']))
        digests.append(graph['sha256'])
    return raw, hashlib.sha256(''.join(digests).encode('ascii')).hexdigest()


def scene_probabilities(logits):
    logits = np.asarray(logits, dtype=np.float64)
    if logits.shape != (1, len(CLASSES)) or not np.isfinite(logits).all():
        raise ValueError('Invalid three-state MobileNet output.')
    exp = np.exp(logits[0] - logits.max())
    return exp / exp.sum()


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
        runtime = payload.get('runtime', 'onnxruntime-cpu')
        if runtime not in ('onnxruntime-cpu', 'litert-fp32', SPLIT_RUNTIME):
            raise ValueError('Unsupported three-state MobileNet runtime.')
        lite = runtime == 'litert-fp32'
        if lite and 'onnx_base64' in payload:
            raise ValueError('The FP32 LiteRT bundle must contain exactly one runtime graph.')
        reference_digest = payload.get('onnx_sha256')
        if (not isinstance(reference_digest, str) or len(reference_digest) != 64
                or any(c not in '0123456789abcdef' for c in reference_digest)):
            raise ValueError('Invalid reference ONNX checksum.')
        if runtime == SPLIT_RUNTIME:
            raw, digest = split_graphs(payload)
        else:
            digest = payload.get('tflite_sha256' if lite else 'onnx_sha256')
            raw = graph_bytes(payload.get('tflite_base64' if lite else 'onnx_base64'), digest)
        vendor = Path(__file__).resolve().parent / 'vendor'
        if vendor.is_dir() and str(vendor) not in sys.path:
            sys.path.insert(0, str(vendor))
        try:
            if runtime == SPLIT_RUNTIME:
                from split_litert_scene import SplitLiteSession
                session = SplitLiteSession(*raw)
            elif lite:
                from litert_scene import Float32LiteSession
                session = Float32LiteSession(raw)
            else:
                import onnxruntime as ort
                options = ort.SessionOptions()
                options.intra_op_num_threads = 2
                options.inter_op_num_threads = 1
                options.add_session_config_entry('session.intra_op.allow_spinning', '0')
                options.add_session_config_entry('session.inter_op.allow_spinning', '0')
                session = ort.InferenceSession(raw, options, providers=['CPUExecutionProvider'])
        except Exception as exc:
            raise ValueError('Could not load the three-state MobileNet graph.') from exc
        shift = payload.get('clearance_minimum_log_odds_shift')
        if shift is not None and (type(shift) not in (int, float) or not 0 < shift <= 50):
            raise ValueError('Invalid clearance adjustment threshold.')
        motion = payload.get('motion_guard')
        if motion is not None and motion != {'feature': 'existing_door_feature_rms', 'threshold': MOTION_THRESHOLD}:
            raise ValueError('Unsupported door motion calibration.')
        output_names = ['logits'] if shift is None else ['logits', 'baseline_logits']
        inputs, outputs = session.get_inputs(), session.get_outputs()
        if (len(inputs) != 1 or inputs[0].name != 'images'
                or inputs[0].shape != [len(ROIS), 3, SIZE[1], SIZE[0]]
                or [out.name for out in outputs] != output_names
                or any(out.shape != [1, len(CLASSES)] for out in outputs)):
            raise ValueError('Unexpected three-state MobileNet graph interface.')
        result = cls()
        result.session = session
        result.gates = dict(gates)
        result.identity = identity
        result.digest = reference_digest
        result.runtime = runtime
        result.runtime_digest = digest
        result.output_names = output_names
        result.minimum_shift = shift
        result.motion_guard = motion
        return result

    def metadata(self):
        return {**self.identity, 'available': True, 'error': None, 'schema_version': 3,
                'feature_schema': FEATURE_SCHEMA, 'input': dict(INPUT), 'classes': list(CLASSES),
                'pipeline': 'visibility_then_joint_scene', 'low_contrast_policy': 'assumed_closed',
                'thresholds': dict(self.gates), 'onnx_sha256': self.digest,
                'runtime': self.runtime, 'runtime_sha256': self.runtime_digest,
                'clearance_enabled': self.clearance_enabled,
                'clearance_minimum_log_odds_shift': self.minimum_shift, 'motion_guard': self.motion_guard}

    def predict(self, jpeg, *, rotation_degrees):
        return self.predict_frame(DecodedFrame(jpeg), rotation_degrees=rotation_degrees)

    def predict_frame(self, frame, *, rotation_degrees):
        result = dict(state='unknown', confidence=None, probabilities={}, reference_rms=None,
                      door_state='unknown', door_view_match=False, view_match=False,
                      pipeline_stage='visibility_filter',
                      clearance_evaluated=False, error=None)
        try:
            if type(rotation_degrees) is not int or rotation_degrees != INPUT['rotation_degrees']:
                raise ValueError('Camera rotation differs from model calibration.')
            with frame.image() as image:
                reason = frame_reason(image)
                if reason == 'low_contrast':
                    return {**result, 'state': 'closed', 'door_state': 'closed',
                            'pipeline_stage': ASSUMED_CLOSED}
                if reason != 'readable':
                    return {**result, 'rejection_reason': reason}
                values = normalized_letterboxed_regions(image, ROIS, SIZE)
            outputs = self.session.run(self.output_names, {'images': values})
            closed, clear, blocked = scene_probabilities(outputs[-1]).tolist()
            adjusted = False
            if closed >= self.gates['closed']:
                state, door_state, confidence = 'closed', 'closed', closed
            elif 1 - closed < self.gates['open']:
                state, door_state, confidence = 'unknown', 'unknown', None
            elif clear >= self.gates['clear']:
                state, door_state, confidence = 'open_clear', 'open', clear
            else:
                state, door_state, confidence = 'open_blocked', 'open', blocked
                if self.minimum_shift is not None:
                    # The optional correction can only promote a valid Blocked
                    # result. A failed correction must leave that result intact.
                    try:
                        corrected = scene_probabilities(outputs[0]).tolist()
                    except ValueError:
                        pass
                    else:
                        before = math.log(max(clear, 1e-300)) - math.log(max(blocked, 1e-300))
                        after = math.log(max(corrected[1], 1e-300)) - math.log(max(corrected[2], 1e-300))
                        if (corrected[0] < self.gates['closed'] and 1 - corrected[0] >= self.gates['open']
                                and corrected[1] >= self.gates['clear'] and after - before >= self.minimum_shift):
                            closed, clear, blocked = corrected
                            state, confidence, adjusted = 'open_clear', clear, True
            return {**result, 'state': state, 'door_state': door_state, 'confidence': confidence,
                    'door_view_match': door_state != 'unknown', 'view_match': state != 'unknown',
                    'pipeline_stage': 'joint_scene', 'clearance_adjusted': adjusted,
                    'probabilities': dict(zip(CLASSES, (closed, clear, blocked))),
                    'clearance_evaluated': door_state == 'open'}
        except (ValueError, OSError, RuntimeError, Image.DecompressionBombError) as exc:
            return {**result, 'rejection_reason': 'invalid_frame', 'error': str(exc)[:300]}
