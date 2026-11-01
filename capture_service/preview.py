"""Small, uncropped dashboard previews cached per source frame."""
from io import BytesIO
import logging
import threading

from PIL import Image

LOG = logging.getLogger(__name__)
MAX_PIXELS = 8_000_000


class PreviewCache:
    def __init__(self, max_edge=854):
        self.max_edge = max_edge
        self._lock = threading.Lock()
        self._source_jpeg = self._source_at = self._jpeg = None

    def get(self, jpeg, captured_at):
        if not jpeg:
            return None
        # This lock is independent of all status and capture-state locks.
        with self._lock:
            if jpeg is self._source_jpeg and captured_at == self._source_at:
                return self._jpeg
            try:
                with Image.open(BytesIO(jpeg)) as image:
                    if image.format != 'JPEG' or image.width*image.height > MAX_PIXELS:
                        raise ValueError('Preview requires a JPEG of at most 8 megapixels.')
                    image.load()
                    image.thumbnail((self.max_edge, self.max_edge), Image.Resampling.LANCZOS)
                    output = BytesIO()
                    image.convert('RGB').save(output, format='JPEG', quality=80)
                    self._jpeg = output.getvalue()
            except (OSError, ValueError, Image.DecompressionBombError):
                LOG.debug('Skipping an undecodable preview frame', exc_info=True)
                self._jpeg = None
            self._source_jpeg, self._source_at = jpeg, captured_at
            return self._jpeg
