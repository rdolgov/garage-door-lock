"""Positive-only, local pretrained-feature normality experiment.

Only known-clear images populate the bank. This is an appearance matcher,
not a semantic obstacle classifier or measurement of a physical door volume.
It is not wired into production and requires a separate fresh OPEN door gate.
"""
import hashlib
import json
from pathlib import Path

import numpy as np

from embedding_clearance import INPUT, ROIS, preprocess

FEATURE_SCHEMA = 'mobilenetv3-midlocal10x7-l2-clear-only-v1'
PATCH_COUNT, DIMENSIONS = 210, 72
SCORE_RULE = 'min-complete-reference-max-patch-cosine-v1'


def score_features(features, references):
    current = np.asarray(features, dtype=np.float32)
    refs = np.asarray(references, dtype=np.float32)
    if (current.shape != (PATCH_COUNT, DIMENSIONS) or refs.ndim != 3
            or refs.shape[1:] != current.shape or not 1 <= len(refs) <= 256):
        raise ValueError('Invalid clear-embedding feature shape.')
    if not np.isfinite(current).all() or not np.isfinite(refs).all():
        raise ValueError('Non-finite clear-embedding features.')
    # The cosine metric assumes unit descriptors. Reject a broken encoder or
    # malformed bank rather than clipping arbitrary large dot products to zero.
    if (np.any(np.abs(np.linalg.norm(current, axis=-1)-1.) > .001)
            or np.any(np.abs(np.linalg.norm(refs, axis=-1)-1.) > .001)):
        raise ValueError('Clear-only descriptors must have unit length.')
    # Whole-reference coherence is retained: independently matching each patch
    # to a different clear image would accept novel combinations of clear parts.
    similarities = np.einsum('rpd,pd->rp', refs, current, optimize=True)
    distances = np.clip(1.-similarities, 0., 2.)
    scores = distances.max(axis=1)
    index = int(scores.argmin())
    return float(scores[index]), index


class ClearEmbedding:
    def __init__(self, model_path, *, threads=2):
        path = Path(model_path)
        payload = json.loads(path.read_text())
        if (not isinstance(payload, dict) or type(payload.get('schema_version')) is not int
                or payload['schema_version'] != 1 or payload.get('feature_schema') != FEATURE_SCHEMA
                or payload.get('input') != INPUT or payload.get('rois') != ROIS
                or payload.get('score_rule') != SCORE_RULE):
            raise ValueError('Unsupported clear-only embedding calibration.')
        threshold = payload.get('threshold')
        if isinstance(threshold, bool) or not isinstance(threshold, (int, float)) or not np.isfinite(threshold) or not 0 < threshold <= 2:
            raise ValueError('Invalid clear-only embedding threshold.')
        self.threshold = float(threshold)
        artifacts = {}
        for field in ('encoder', 'references'):
            info = payload.get(field, {})
            name = info.get('file')
            if (not isinstance(name, str) or Path(name).name != name or '/' in name or '\\' in name):
                raise ValueError('Invalid clear-only artifact filename.')
            artifact = path.parent/name
            if artifact.stat().st_size > 32*1024*1024:
                raise ValueError('Clear-only artifact is too large.')
            if hashlib.sha256(artifact.read_bytes()).hexdigest() != info.get('sha256'):
                raise ValueError('Clear-only artifact checksum mismatch.')
            artifacts[field] = artifact
        with np.load(artifacts['references'], allow_pickle=False) as archive:
            references = archive['references']
        if (references.ndim != 3 or references.shape[1:] != (PATCH_COUNT, DIMENSIONS)
                or not 1 <= len(references) <= 256 or references.dtype != np.float32
                or not np.isfinite(references).all()
                or np.any(np.abs(np.linalg.norm(references, axis=-1)-1.) > .001)):
            raise ValueError('Invalid clear-only reference bank.')
        self.references = references
        import onnxruntime as ort
        options = ort.SessionOptions();options.intra_op_num_threads=threads;options.inter_op_num_threads=1
        self.session = ort.InferenceSession(str(artifacts['encoder']), options, providers=['CPUExecutionProvider'])
        self.payload = payload

    def metadata(self):
        return {key: self.payload.get(key) for key in ('model_id', 'trained_at', 'feature_schema', 'training', 'threshold', 'deployable')}

    def predict_features(self, features):
        score, reference = score_features(features, self.references)
        clear = score <= self.threshold
        return {'state': 'clear' if clear else 'not_clear', 'matched_clear': clear,
                'score': score, 'threshold': self.threshold, 'reference_index': reference,
                'experimental': True}

    def predict(self, jpeg, *, rotation_degrees=90):
        try:
            if type(rotation_degrees) is not int or rotation_degrees != 90:
                raise ValueError('Clear-only embedding input rotation differs from calibration.')
            features = self.session.run(['patches'], {'images': preprocess(jpeg)})[0]
            if features.shape != (3, 70, DIMENSIONS):
                raise ValueError('Unexpected clear-only encoder output.')
            return self.predict_features(features.reshape(PATCH_COUNT, DIMENSIONS))
        except Exception as exc:
            return {'state': 'unknown', 'matched_clear': False, 'score': None,
                    'threshold': self.threshold, 'experimental': True, 'error': str(exc)[:300]}
