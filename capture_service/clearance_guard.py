"""Localized clear-reference matching, not semantic obstacle detection.

Experimental only: it failed clear-scene verification and is not called by the
runtime detector. See OBSTACLE_AUDIT.md before interpreting its recall figures.

The guard asks whether one complete clear reference still matches the projected
door band. It cannot establish physical depth or detect pixel-identical objects.
"""
import base64
from io import BytesIO
import json
import math

import numpy as np
from PIL import Image

FEATURE_SCHEMA = 'doorband-rgb128x224-v2'
SIZE = (128, 224)
INPUT = {'width': 720, 'height': 1280, 'rotation_degrees': 90}
PHYSICAL_PROFILES = {
    'broad': {'centerline_px': [[351, 843], [255, 1280]],
              'outside_margin_px': 100, 'inside_margin_px': 100, 'y_range_px': [300, 1280]},
    'doorplane': {'centerline_px': [[351, 843], [255, 1280]],
                  'outside_margin_px': 25, 'inside_margin_px': 100, 'y_range_px': [300, 1280]},
}
ROI = PHYSICAL_PROFILES['broad']
PHOTOMETRY = {'profile': 'static-roof-affine-rgb-v1', 'y_below_px': 220, 'x_above_px': 288}
TILE = 4
PIXEL_BYTES = SIZE[0]*SIZE[1]*3


def extract_rgb(jpeg):
    with Image.open(BytesIO(jpeg)) as image:
        if image.size != (720, 1280):
            raise ValueError('Clearance guard requires the calibrated portrait dimensions.')
        return np.asarray(image.convert('RGB').resize(SIZE, Image.Resampling.BILINEAR), dtype=np.uint8)


def roi_mask(roi=ROI):
    yy, xx = np.mgrid[:SIZE[1], :SIZE[0]]
    x, y = (xx+.5)*720/SIZE[0], (yy+.5)*1280/SIZE[1]
    center = 351+(y-843)*(255-351)/(1280-843)
    return ((y >= roi['y_range_px'][0]) & (y <= roi['y_range_px'][1])
            & (x >= center-roi['outside_margin_px']) & (x <= center+roi['inside_margin_px']))


MASK = roi_mask()
_YY, _XX = np.mgrid[:SIZE[1], :SIZE[0]]
# The open-door roof is outside the intrusion band and above people/hatches.
# Outdoor cars and moving people therefore cannot set exposure compensation.
PHOTO_MASK = ((_YY+.5)*1280/SIZE[1] < 220) & ((_XX+.5)*720/SIZE[0] > 288)
COUNTS = MASK.reshape(56, 4, 32, 4).sum((1, 3))
VALID_TILES = COUNTS >= 4


def adjusted_to_reference(current, reference):
    """Fit only nuisance exposure outside the tested band, with robust inliers."""
    x, y = current[PHOTO_MASK][::2], reference[PHOTO_MASK][::2]
    valid = (x.mean(1) > .04) & (x.mean(1) < .96) & (y.mean(1) > .04) & (y.mean(1) < .96)
    if valid.sum() < 50:
        valid = np.ones(len(x), dtype=bool)
    for _ in range(3):
        a, b = x[valid], y[valid]
        am, bm = a.mean(0), b.mean(0)
        variance = ((a-am)**2).sum(0)
        gain = np.divide(((a-am)*(b-bm)).sum(0), variance,
                         out=np.ones(3, dtype=np.float32), where=variance > 1e-6)
        gain = np.clip(gain, .5, 2.)
        offset = np.clip(bm-gain*am, -.4, .4)
        residual = np.mean(np.abs(x*gain+offset-y), axis=1)
        cutoff = max(.015, float(np.quantile(residual, .8)))
        valid = residual <= cutoff
    return np.clip(current*gain+offset, 0, 1)


def reference_score(current, reference, mask=MASK, counts=COUNTS, valid_tiles=VALID_TILES):
    adjusted = adjusted_to_reference(current, reference)
    residual = np.mean(np.abs(adjusted-reference), axis=2)*mask
    totals = residual.reshape(56, 4, 32, 4).sum((1, 3))
    tile_scores = np.divide(totals, counts, out=np.zeros_like(totals), where=counts > 0)
    return float(tile_scores[valid_tiles].max())


class ClearanceGuard:
    @classmethod
    def from_dict(cls, payload):
        profile = payload.get('physical_profile') if isinstance(payload, dict) else None
        if (not isinstance(payload, dict) or type(payload.get('schema_version')) is not int
                or payload['schema_version'] != 1 or payload.get('feature_schema') != FEATURE_SCHEMA
                or payload.get('input') != INPUT or not isinstance(profile, str) or profile not in PHYSICAL_PROFILES
                or payload.get('roi') != PHYSICAL_PROFILES[profile]
                or payload.get('photometry') != PHOTOMETRY
                or payload.get('tile_size') != TILE):
            raise ValueError('Unsupported clearance-guard calibration or schema.')
        threshold = payload.get('threshold')
        if (isinstance(threshold, bool) or not isinstance(threshold, (int, float))
                or not math.isfinite(threshold) or not .001 <= threshold <= .5):
            raise ValueError('Invalid clearance-guard threshold.')
        refs = payload.get('reference_rgb_base64')
        if not isinstance(refs, list) or not 1 <= len(refs) <= 32:
            raise ValueError('Clearance guard needs one to 32 clear references.')
        decoded = []
        for item in refs:
            if not isinstance(item, str) or len(item) != 4*((PIXEL_BYTES+2)//3):
                raise ValueError('Invalid clearance-guard reference length.')
            try:
                data = base64.b64decode(item, validate=True)
            except (ValueError, TypeError):
                raise ValueError('Invalid clearance-guard reference encoding.') from None
            if len(data) != PIXEL_BYTES:
                raise ValueError('Invalid clearance-guard reference bytes.')
            decoded.append(np.frombuffer(data, dtype=np.uint8).reshape(224, 128, 3).astype(np.float32)/255)
        result = cls()
        result.references = np.asarray(decoded)
        result.threshold = float(threshold)
        result.mask = roi_mask(PHYSICAL_PROFILES[profile])
        result.counts = result.mask.reshape(56, 4, 32, 4).sum((1, 3))
        result.valid_tiles = result.counts >= 4
        for field in ('model_id', 'trained_at'):
            if not isinstance(payload.get(field), str) or not 1 <= len(payload[field]) <= 200:
                raise ValueError('Clearance guard requires a short '+field)
        training = payload.get('training', {})
        if not isinstance(training, dict) or len(json.dumps(training, allow_nan=False)) > 64*1024:
            raise ValueError('Invalid clearance-guard training metadata.')
        result._metadata = {k: payload[k] for k in ('model_id', 'trained_at')}
        result._metadata.update(feature_schema=FEATURE_SCHEMA, physical_profile=profile,
                                roi=PHYSICAL_PROFILES[profile], photometry=PHOTOMETRY, threshold=threshold,
                                available=True, training=training)
        return result

    def metadata(self):
        return json.loads(json.dumps(self._metadata))

    def predict(self, jpeg):
        try:
            current = extract_rgb(jpeg).astype(np.float32)/255
            scores = [reference_score(current, reference, self.mask, self.counts, self.valid_tiles)
                      for reference in self.references]
            index = int(np.argmin(scores))
            score = scores[index]
            matched = score <= self.threshold
            return {'matched_clear': matched, 'score': score, 'threshold': self.threshold,
                    'reference_index': index,
                    'reason': None if matched else 'Localized door-band appearance differs from clear references.'}
        except (ValueError, OSError, FloatingPointError, Image.DecompressionBombError) as exc:
            return {'matched_clear': False, 'score': None, 'threshold': self.threshold,
                    'reference_index': None, 'reason': str(exc)[:300]}
