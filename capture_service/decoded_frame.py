"""Share the oriented JPEG's decoded image between detection workers."""

from contextlib import contextmanager
from io import BytesIO
from threading import Lock

from PIL import Image


class DecodedFrame:
    def __init__(self, jpeg):
        self.jpeg = jpeg
        self._lock = Lock()
        self._image = None

    @contextmanager
    def image(self):
        # Pillow loads pixel data lazily. Serialize access to this image and
        # release it before the classifier starts inference.
        with self._lock:
            if self._image is None:
                self._image = Image.open(BytesIO(self.jpeg))
            try:
                yield self._image
            except (OSError, ValueError, Image.DecompressionBombError):
                # Give the other consumer its normal error path if decoding fails.
                self._image.close()
                self._image = None
                raise
