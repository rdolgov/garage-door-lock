"""Cached, uncropped image orientation around an unchanged camera stream."""
from io import BytesIO
import logging
import threading

from PIL import Image

ROTATIONS = (0, 90, 180, 270)
LOG = logging.getLogger(__name__)


def validate_rotation(value):
    if type(value) is not int or value not in ROTATIONS:
        raise ValueError('rotation_degrees must be 0, 90, 180 or 270 (clockwise)')
    return value


class OrientedCamera:
    """Rotate each published frame at most once, shared by preview and saving.

    The underlying stream still requests its native sensor dimensions. Rotation
    zero passes through its exact JPEG bytes. Other orientations preserve all
    pixels using a right-angle transpose, then encode a quality-95 JPEG.
    """
    def __init__(self, camera, rotation_degrees=0):
        self.source = camera
        self._lock = threading.RLock()
        self._rotation = validate_rotation(rotation_degrees)
        self._source_jpeg = self._source_at = self._jpeg = self._size = None

    def start(self):
        return self.source.start()

    def stop(self):
        return self.source.stop()

    def set_rotation(self, rotation_degrees):
        rotation = validate_rotation(rotation_degrees)
        with self._lock:
            if self._rotation != rotation:
                self._rotation = rotation
                self._source_jpeg = self._source_at = self._jpeg = self._size = None

    def latest(self):
        with self._lock:
            jpeg, captured_at = self.source.latest()
            if not jpeg or not captured_at:
                return None, captured_at
            if not self._rotation:
                return jpeg, captured_at
            if jpeg is self._source_jpeg and captured_at == self._source_at:
                return self._jpeg, captured_at
            try:
                with Image.open(BytesIO(jpeg)) as original:
                    if original.format != 'JPEG':
                        raise ValueError('Camera frame is not JPEG')
                    original.load()
                    transpose = {90: Image.Transpose.ROTATE_270,
                                 180: Image.Transpose.ROTATE_180,
                                 270: Image.Transpose.ROTATE_90}[self._rotation]
                    oriented = original.transpose(transpose)
                    output = BytesIO()
                    oriented.convert('RGB').save(output, format='JPEG', quality=95)
                    self._jpeg, self._size = output.getvalue(), oriented.size
            except (OSError, ValueError, Image.DecompressionBombError):
                # SOI/EOI markers alone do not guarantee a decodable driver
                # frame. Cache this miss rather than killing the collector or
                # decoding it repeatedly; the next source frame can recover.
                LOG.debug('Skipping an undecodable camera JPEG', exc_info=True)
                self._jpeg = self._size = None
            self._source_jpeg, self._source_at = jpeg, captured_at
            return self._jpeg, captured_at

    def status(self):
        state = self.source.status()
        with self._lock:
            jpeg, captured_at = self.source.latest()
            if (self._rotation and jpeg is not None and jpeg is self._source_jpeg
                    and captured_at == self._source_at and self._jpeg is None):
                state = {**state, 'connected': False,
                         'error': 'Waiting for a decodable camera frame.'}
            width, height = state.get('width'), state.get('height')
            output = (height, width) if self._rotation in (90, 270) else (width, height)
            if self._size:
                output = self._size
            return {**state, 'width': output[0], 'height': output[1],
                    'source_width': width, 'source_height': height,
                    'rotation_degrees': self._rotation}
