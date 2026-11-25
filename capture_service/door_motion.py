"""Temporal guard using consecutive normalized door-region features."""
from collections import deque

import numpy as np
from PIL import Image

from door_state_v2 import extract_door_features, extract_door_features_image


class DoorMotion:
    def __init__(self, threshold):
        self.threshold = threshold
        self.history = deque()
        self.last_observed = None
        self.last_movement = None
        self.moving = False
        self.stationary_pairs = 0
        self.score = None

    @staticmethod
    def features(jpeg):
        try:
            return extract_door_features(jpeg)
        except (ValueError, OSError, Image.DecompressionBombError):
            return None

    @staticmethod
    def frame_features(frame):
        try:
            with frame.image() as image:
                return extract_door_features_image(image)
        except (ValueError, OSError, Image.DecompressionBombError):
            return None

    def reset_history(self):
        self.history.clear()
        self.last_observed = None
        self.stationary_pairs = 0
        self.score = None

    def observe(self, timestamp, features):
        if self.last_observed is not None and timestamp <= self.last_observed:
            return self.moving
        if features is None:
            self.reset_history()
            return self.moving
        self.last_observed = timestamp
        self.score = None
        while self.history and timestamp - self.history[0][0] > 3.0:
            self.history.popleft()
        if self.history:
            # At camera cadence, accumulate gradual changes over up to
            # 1.5 seconds. Also keep the adjacent pair for sparse samples.
            references = [sample for time, sample in self.history if timestamp - time <= 1.5]
            references = references or [self.history[-1][1]]
            self.score = max(float(np.sqrt(np.mean((sample - features) ** 2))) for sample in references)
            if self.score >= self.threshold:
                self.moving = True
                self.last_movement = timestamp
                self.stationary_pairs = 0
            elif self.moving:
                self.stationary_pairs += 1
                if self.stationary_pairs >= 2:
                    self.moving = False
        else:
            self.stationary_pairs = 0
        self.history.append((timestamp, features))
        return self.moving
