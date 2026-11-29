"""Desktop shadow cue for locating a person's ankles relative to a fixed floor seam.

The output describes only observed people. It makes no determination about a
door, a person's hands or belongings, or clearance elsewhere in the image.
"""
from hashlib import sha256
from pathlib import Path

import numpy as np
from PIL import Image
from scipy.signal import correlate


CAMERA_SIZE = (720, 1280)
SEAM_ENDS = ((400, 940), (320, 1279))
REFERENCE_SHA = "21c73e44f37bc1abb4128e13adc595fb1db309abd71585f4e0459eb0c1f8c9fd"
WEIGHTS_SHA = "fc266e953d2b302cdcbb9ae66f71f6b0d4649928bf02dc573961e361e4918926"
# Header corner and the fixed far jamb's intersection with the floor. Both
# must match the supported camera registration before using image distances.
LANDMARKS = ((282, 466, 404, 614), (374, 898, 438, 960))
SEARCH = 12  # half-resolution pixels
OUTSIDE_MARGIN = 32  # source pixels, horizontal at the ankle's own row


def gradient_patches(image):
    pixels = np.asarray(image.convert("L").resize((360, 640), Image.Resampling.BILINEAR), dtype=np.float32)
    gy, gx = np.gradient(pixels)
    return np.hypot(gx, gy).clip(max=55)


def registration_score(template, window):
    """Zero-mean normalized correlation over translations around a fixed landmark."""
    sy, sx = template.shape
    integral = np.pad(window, ((1, 0), (1, 0))).cumsum(0, dtype=np.float64).cumsum(1)
    integral_sq = np.pad(window**2, ((1, 0), (1, 0))).cumsum(0, dtype=np.float64).cumsum(1)

    def sums(array):
        return array[sy:, sx:] - array[:-sy, sx:] - array[sy:, :-sx] + array[:-sy, :-sx]

    energy = np.maximum(sums(integral_sq) - sums(integral)**2 / template.size, 0)
    centered = template - template.mean()
    numerator = correlate(window, centered, mode="valid", method="fft")
    denominator = np.maximum(np.sqrt(energy) * np.linalg.norm(centered), 1e-6)
    scores = numerator / denominator
    iy, ix = np.unravel_index(np.argmax(scores), scores.shape)
    return {"correlation": float(scores[iy, ix]), "dx_px": int(ix - SEARCH) * 2, "dy_px": int(iy - SEARCH) * 2}


class FloorRegistration:
    def __init__(self, reference_path):
        reference_path = Path(reference_path)
        if sha256(reference_path.read_bytes()).hexdigest() != REFERENCE_SHA:
            raise ValueError("Expected the calibrated, hash-verified open-door fit photo.")
        with Image.open(reference_path) as image:
            if image.size != CAMERA_SIZE:
                raise ValueError("Unsupported reference dimensions.")
            grad = gradient_patches(image)
        self.templates = []
        for x0, y0, x1, y1 in LANDMARKS:
            self.templates.append(grad[y0//2:y1//2, x0//2:x1//2])

    def check(self, image):
        if image.size != CAMERA_SIZE:
            return {"matched": False, "landmarks": []}
        grad = gradient_patches(image)
        matches = []
        for template, (x0, y0, x1, y1) in zip(self.templates, LANDMARKS, strict=True):
            window = grad[y0//2-SEARCH:y1//2+SEARCH, x0//2-SEARCH:x1//2+SEARCH]
            matches.append(registration_score(template, window))
        matched = all(m["correlation"] >= .62 and max(abs(m[k]) for k in ("dx_px", "dy_px")) <= 6
                      for m in matches)
        return {"matched": matched, "landmarks": matches}


def foot_location(ankles, ankle_scores, box, score):
    """A confirmation needs two well-localized, visible ankles in the calibrated rows."""
    if score < .8 or min(ankle_scores) < 1.0 or box[3] >= CAMERA_SIZE[1] - 4:
        return "uncertain", []
    (x0, y0), (x1, y1) = SEAM_ENDS
    if not all(y0 <= y <= y1 for x, y in ankles):
        return "uncertain", []
    offsets = [x0 + (x1 - x0) * (y - y0) / (y1 - y0) - x for x, y in ankles]
    if min(offsets) > OUTSIDE_MARGIN:
        if box[0] < 4 or box[1] < 4 or box[2] > CAMERA_SIZE[0] - 4:
            return "uncertain", offsets
        return "outside", offsets
    if min(offsets) < -OUTSIDE_MARGIN:
        return "inside_or_crossing", offsets
    return "near_seam", offsets


class PersonLocator:
    def __init__(self, reference_path, device="cuda"):
        import torch
        from torchvision.models.detection import KeypointRCNN_ResNet50_FPN_Weights, keypointrcnn_resnet50_fpn

        self.registration = FloorRegistration(reference_path)
        weights = KeypointRCNN_ResNet50_FPN_Weights.COCO_V1
        self.net = keypointrcnn_resnet50_fpn(weights=weights, progress=False).eval().to(device)
        weights_path = Path(torch.hub.get_dir()) / "checkpoints" / weights.url.rsplit("/", 1)[1]
        if sha256(weights_path.read_bytes()).hexdigest() != WEIGHTS_SHA:
            raise ValueError("Unexpected pose model weights.")
        self.transform = weights.transforms()
        self.device = device

    def __call__(self, image):
        import torch

        registration = self.registration.check(image)
        if not registration["matched"]:
            return {"status": "unsupported_view", "registration": registration, "people": []}
        with torch.inference_mode():
            prediction = self.net([self.transform(image.convert("RGB")).to(self.device)])[0]
        people = []
        for score, points, heatmap, box in zip(prediction["scores"].tolist(),
                                                prediction["keypoints"].tolist(),
                                                prediction["keypoints_scores"].tolist(),
                                                prediction["boxes"].tolist(), strict=True):
            if score < .5:
                continue
            ankles = [point[:2] for point in points[15:17]]
            scores = heatmap[15:17]
            location, offsets = foot_location(ankles, scores, box, score)
            people.append({"confidence": score, "box": box, "ankles": ankles,
                           "ankle_scores": scores, "offsets_px": offsets, "location": location})
        locations = {p["location"] for p in people}
        if locations & {"inside_or_crossing", "near_seam"}:
            status = "near_or_crossing"
        elif locations == {"outside"}:
            status = "outside"
        elif people:
            status = "person_uncertain"
        else:
            status = "no_person"
        return {"status": status, "registration": registration, "people": people}
