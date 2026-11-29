"""Offline, fixed-camera change evidence against independently verified empty views.

Pixels behind a visible person are unobservable. This component retains the raw
change and reports that occlusion even when an exterior silhouette explains it.
It has no shutter interface and no automatic reference acquisition.
"""
from dataclasses import dataclass
from datetime import datetime
from hashlib import sha256
from io import BytesIO

import numpy as np
from PIL import Image, ImageDraw
from scipy import ndimage


SIZE = (720, 1280)
GRID = (360, 640)
REGISTRATION = "nov28-jamb-400-940"
MAX_AGE_SECONDS = 600
# Archive-calibrated silhouette of door travel, including the near camera side.
SWEEP_POLYGON = ((0, 0), (719, 0), (719, 700), (644, 770), (577, 870),
                 (545, 1050), (470, 1279), (0, 1279))


def _time(value):
    instant = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if instant.tzinfo is None:
        raise ValueError("Capture times must include a UTC offset.")
    return instant


def _pixels(image):
    if image.size != SIZE:
        raise ValueError("Incompatible camera dimensions.")
    return np.asarray(image.convert("RGB").resize(GRID, Image.Resampling.BOX), dtype=np.int16)


def _zones():
    mask = Image.new("L", SIZE)
    ImageDraw.Draw(mask).polygon(SWEEP_POLYGON, fill=255)
    sweep = np.asarray(mask.resize(GRID, Image.Resampling.NEAREST)) != 0
    y, x = np.ogrid[1:1280:2, 1:720:2]
    floor_x = 400 - (np.maximum(y, 940) - 940) * 80 / 339
    floor = (y >= 940) & (abs(x - floor_x) <= 75) & sweep
    hatch = (y < 940) & (x >= 375) & sweep
    inside = (x >= floor_x) & sweep
    return sweep, floor, hatch, inside


SWEEP, FLOOR, HATCH, INSIDE = _zones()
# Camera-side ceiling registration and illumination anchors in grid coordinates.
ANCHORS = ((slice(40, 175), slice(216, 336)), (slice(14, 95), slice(80, 180)))


def _match(reference, current):
    # A stationary camera must match detail in two overhead regions separately.
    corrs, texture = [], []
    for region in ANCHORS:
        a = reference[region].mean(axis=2)
        b = current[region].mean(axis=2)
        texture.append(min(float(a.std()), float(b.std())))
        a = a - a.mean()
        b = b - b.mean()
        norm = np.linalg.norm(a) * np.linalg.norm(b)
        corrs.append(float(np.sum(a*b)/norm) if norm else 0.)
    differences = np.concatenate([(current[reg]-reference[reg]).reshape(-1,3) for reg in ANCHORS])
    offset = np.median(differences, axis=0).astype(np.int16)
    error = np.max(abs(differences-offset),axis=1)
    diagnostics = dict(anchor_correlation=[round(v, 4) for v in corrs],
                       anchor_texture=[round(v, 2) for v in texture],
                       exposure_offset=offset.tolist(), anchor_error_p90=float(np.percentile(error, 90)))
    return (min(texture) >= 4 and min(corrs) >= .95 and np.max(abs(offset)) <= 24 and
            diagnostics["anchor_error_p90"] <= 15), offset, diagnostics


@dataclass(frozen=True)
class EmptyFrame:
    jpeg: bytes
    digest: str
    captured_at: str
    opening: str
    registration: str
    visually_verified_empty: bool


class EmptyReference:
    def __init__(self, frames):
        if len(frames) != 2 or len({f.digest for f in frames}) != 2:
            raise ValueError("Two distinct reviewed empty source frames are required.")
        first, second = frames
        if (not all(f.visually_verified_empty is True for f in frames) or not first.opening or
                first.opening != second.opening or any(f.registration != REGISTRATION for f in frames)):
            raise ValueError("Unverified reference, different opening, or different registration.")
        self.opening = first.opening
        self.times = [_time(f.captured_at) for f in frames]
        if self.times[0] >= self.times[1]:
            raise ValueError("Empty references must be chronological.")
        pixels = []
        for f in frames:
            if sha256(f.jpeg).hexdigest() != f.digest:
                raise ValueError("Empty reference checksum mismatch.")
            with Image.open(BytesIO(f.jpeg)) as im:
                pixels.append(_pixels(im))
        compatible, offset, _ = _match(pixels[0], pixels[1])
        spread = np.max(abs(pixels[1]-pixels[0]-offset),axis=2)
        if not compatible or np.mean(spread[SWEEP] > 25) > .025:
            raise ValueError("The two reviewed references disagree.")
        self.pixels = (pixels[0] + offset + pixels[1]) // 2
        self.digests = [f.digest for f in frames]


def _components(mask):
    labels, count = ndimage.label(mask, np.ones((3,3),dtype=bool))
    areas = np.bincount(labels.ravel(), minlength=count+1)
    components = []
    for n, box in enumerate(ndimage.find_objects(labels), 1):
        if areas[n] < 6:
            continue
        yy, xx = box
        span = max(xx.stop-xx.start, yy.stop-yy.start)
        if areas[n] < 20 and span < 12:
            continue
        active = labels[box] == n
        regions = [name for name,zone in (("floor",FLOOR),("upper_or_hatch",HATCH),
                                          ("interior",INSIDE)) if (active & zone[box]).sum() >= 6]
        components.append({"pixels_at_half_resolution":int(areas[n]),
                           "xyxy":[2*xx.start,2*yy.start,2*xx.stop,2*yy.stop],
                           "zones":regions or ["projected_near_side"]})
    return sorted(components, key=lambda c:-c["pixels_at_half_resolution"])


def assess_path(image, reference, *, opening, captured_at, registration, exterior_person_mask=None):
    """A mask may be supplied only for a uniquely matched, independently exterior person.

    It attributes changed pixels; it never makes an object in a guarded
    interior/hatch/floor region disappear, even if segmentation calls it person.
    """
    def abstain(reason, **kwargs):
        return dict(state="abstain", reason=reason, supports_full_sweep=False, **kwargs)

    if registration != REGISTRATION or image.size != SIZE:
        return abstain("unsupported_camera_registration")
    if reference is None or opening != reference.opening:
        return abstain("no_reviewed_empty_reference_for_opening")
    age = [(_time(captured_at)-t).total_seconds() for t in reference.times]
    if min(age)<=0 or max(age)>MAX_AGE_SECONDS:
        return abstain("empty_reference_not_antecedent_or_stale")
    pixels = _pixels(image)
    compatible, offset, diagnostics = _match(reference.pixels, pixels)
    if not compatible:
        return abstain("registration_or_lighting_mismatch", match=diagnostics)
    residual = np.max(abs(pixels - reference.pixels - offset),axis=2)
    changed = (residual > 20) & SWEEP
    # Reject isolated noise while preserving narrow oblique objects.
    changed &= ndimage.convolve(changed.astype(np.uint8), np.ones((3,3),np.uint8),
                                mode="constant") >= 3
    raw = _components(changed)
    person = np.zeros_like(changed)
    if exterior_person_mask is not None:
        if exterior_person_mask.size != SIZE:
            return abstain("person_mask_geometry_mismatch")
        person = np.asarray(exterior_person_mask.convert("L").resize(GRID, Image.Resampling.NEAREST)) >= 128
        if not person.any():
            return abstain("empty_person_mask")
    # Keep the visible person and the protected pixels in the raw audit.
    # The attribution tolerance is one grid cell (~2 source pixels).
    explainable = ndimage.binary_dilation(person, iterations=1) & ~(FLOOR | HATCH | INSIDE)
    unexplained = _components(changed & ~explainable) if person.any() else raw
    occluded = int((person & SWEEP).sum())
    metrics = dict(reference_digests=reference.digests, match=diagnostics,
                   person_occluded_sweep_fraction=occluded/int(SWEEP.sum()),
                   sweep_assessed_fraction=float(SWEEP.mean()), raw_components=raw,
                   unexplained_components=unexplained)
    if any(any(z != "projected_near_side" for z in c["zones"]) for c in unexplained):
        return dict(state="path_risk", reason="change_in_floor_hatch_or_interior",
                    supports_full_sweep=False, **metrics)
    if unexplained:
        return abstain("change_in_near_side_shared_with_driveway", **metrics)
    return dict(state="path_clear_evidence",
                reason="exterior_silhouette_occludes_part_of_view" if occluded else "no_resolved_change_from_empty",
                supports_full_sweep=not bool(occluded), **metrics)
