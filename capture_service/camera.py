"""Persistent, reconnecting MJPEG capture for the existing Linux UVC webcam.

V4L2 ABI/sequence follows the project's tested ops/pi3_v4l2_frame.py probe.
Only video capture ioctls are used; this module has no GPIO or opener interface.
"""
import ctypes as C
from datetime import datetime, timezone
import errno
import logging
import mmap
import os
import platform
import select
import stat
import sys
import threading
import time

LOG = logging.getLogger(__name__)
U8, U32, S32, U64, S64 = C.c_uint8, C.c_uint32, C.c_int32, C.c_uint64, C.c_int64
CAPTURE, MMAP = 1, 1
MJPG = int.from_bytes(b'MJPG', 'little')


class Capability(C.Structure):
    _fields_ = [('driver', U8*16), ('card', U8*32), ('bus_info', U8*32),
                ('version', U32), ('capabilities', U32), ('device_caps', U32),
                ('reserved', U32*3)]


class PixelFormat(C.Structure):
    _fields_ = [(name, U32) for name in ('width', 'height', 'pixelformat', 'field',
                'bytesperline', 'sizeimage', 'colorspace', 'priv', 'flags',
                'ycbcr_enc', 'quantization', 'xfer_func')]


class FormatUnion(C.Union):
    _fields_ = [('pix', PixelFormat), ('raw_data', U8*200), ('alignment', U64)]


class Format(C.Structure):
    _fields_ = [('type', U32), ('fmt', FormatUnion)]


class RequestBuffers(C.Structure):
    _fields_ = [('count', U32), ('type', U32), ('memory', U32),
                ('capabilities', U32), ('flags', U8), ('reserved', U8*3)]


class Timeval(C.Structure):
    _fields_ = [('tv_sec', S64), ('tv_usec', S64)]


class Timecode(C.Structure):
    _fields_ = [('type', U32), ('flags', U32), ('frames', U8), ('seconds', U8),
                ('minutes', U8), ('hours', U8), ('userbits', U8*4)]


class BufferMemory(C.Union):
    _fields_ = [('offset', U32), ('userptr', U64), ('planes', U64), ('fd', S32)]


class Buffer(C.Structure):
    _fields_ = [('index', U32), ('type', U32), ('bytesused', U32), ('flags', U32),
                ('field', U32), ('timestamp', Timeval), ('timecode', Timecode),
                ('sequence', U32), ('memory', U32), ('m', BufferMemory),
                ('length', U32), ('reserved2', U32), ('request_fd', S32)]


def _code(direction, number, structure):
    return (direction << 30) | (C.sizeof(structure) << 16) | (ord('V') << 8) | number


QUERYCAP = _code(2, 0, Capability)
G_FMT, S_FMT = _code(3, 4, Format), _code(3, 5, Format)
REQBUFS = _code(3, 8, RequestBuffers)
QUERYBUF, QBUF, DQBUF = [_code(3, number, Buffer) for number in (9, 15, 17)]
STREAMON, STREAMOFF = [_code(1, number, U32) for number in (18, 19)]


def check_abi():
    expected = {Capability: 104, PixelFormat: 48, Format: 208,
                RequestBuffers: 20, Timeval: 16, Timecode: 16, Buffer: 88}
    if any(C.sizeof(kind) != size for kind, size in expected.items()):
        raise RuntimeError('Unsupported V4L2 structure layout')
    if (Format.fmt.offset, Buffer.timestamp.offset, Buffer.memory.offset,
            Buffer.m.offset, Buffer.length.offset) != (8, 24, 60, 64, 72):
        raise RuntimeError('Unsupported V4L2 field alignment')
    return {kind.__name__: C.sizeof(kind) for kind in expected}


def _ioctl(fd, number, value):
    import fcntl
    data = bytearray(C.string_at(C.addressof(value), C.sizeof(value)))
    while True:
        try:
            fcntl.ioctl(fd, number, data, True)
            break
        except OSError as exc:
            if exc.errno != errno.EINTR:
                raise
    C.memmove(C.addressof(value), bytes(data), len(data))
    return value


def _buffer(index=0):
    result = Buffer()
    result.type, result.memory, result.index = CAPTURE, MMAP, index
    return result


def _utc(epoch):
    return datetime.fromtimestamp(epoch, timezone.utc).isoformat().replace('+00:00', 'Z') if epoch else None


class CameraStream:
    """Keep one capture stream open; publish at most ``fps`` JPEGs per second.

    Every driver buffer is drained/requeued even if its frame is not published.
    This avoids stale queue contents without decoding every native camera frame.
    """
    def __init__(self, device='/dev/video0', width=1280, height=720, fps=3):
        if not 1 <= float(fps) <= 15:
            raise ValueError('Preview fps must be between 1 and 15')
        self.device, self.width, self.height = str(device), int(width), int(height)
        self.fps = float(fps)
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._thread = None
        self._jpeg, self._frame_time = None, 0.0
        self._connected, self._error, self._card = False, 'Camera is starting', None

    def start(self):
        if self._thread and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, name='camera-capture', daemon=True)
        self._thread.start()

    def stop(self):
        self._stop.set()
        if self._thread:
            self._thread.join(timeout=7)
        with self._lock:
            self._connected = False

    def latest(self):
        with self._lock:
            if not self._connected or time.time()-self._frame_time > 5:
                return None, self._frame_time
            return self._jpeg, self._frame_time

    def status(self):
        with self._lock:
            connected = bool(self._connected and time.time()-self._frame_time < 5)
            return {'connected': connected, 'error': self._error if not connected else None,
                    'device': self.device, 'name': self._card, 'width': self.width,
                    'height': self.height, 'last_frame_at': _utc(self._frame_time),
                    'preview_fps': self.fps}

    def _run(self):
        while not self._stop.is_set():
            try:
                self._capture()
            except Exception as exc:
                message = str(exc) or type(exc).__name__
                LOG.warning('Camera disconnected: %s', message)
                with self._lock:
                    self._connected, self._error = False, message
            if not self._stop.is_set():
                self._stop.wait(3)

    def _capture(self):
        if (sys.platform != 'linux' or sys.byteorder != 'little' or C.sizeof(C.c_void_p) != 8
                or platform.machine().lower() not in ('aarch64', 'arm64', 'x86_64')):
            raise RuntimeError('Camera capture requires little-endian 64-bit Linux')
        check_abi()
        fd, original = None, None
        maps = []
        allocated, queued, changed = False, False, False
        try:
            fd = os.open(self.device, os.O_RDWR | os.O_NONBLOCK | os.O_CLOEXEC)
            if not stat.S_ISCHR(os.fstat(fd).st_mode):
                raise RuntimeError('Camera path is not a video character device')
            caps = _ioctl(fd, QUERYCAP, Capability())
            driver = bytes(caps.driver).split(b'\0', 1)[0].decode('utf-8', 'replace')
            effective = caps.device_caps if caps.capabilities & 0x80000000 else caps.capabilities
            if driver != 'uvcvideo' or effective & 0x04000001 != 0x04000001:
                raise RuntimeError('Expected the UVC USB webcam with streaming capture')
            original = Format()
            original.type = CAPTURE
            _ioctl(fd, G_FMT, original)
            requested = Format()
            requested.type = CAPTURE
            requested.fmt.pix.width, requested.fmt.pix.height = self.width, self.height
            requested.fmt.pix.pixelformat = MJPG
            changed = True
            _ioctl(fd, S_FMT, requested)
            pix = requested.fmt.pix
            if pix.pixelformat != MJPG or not (32 <= pix.width <= 4096 and 32 <= pix.height <= 4096):
                raise RuntimeError('Camera did not accept a supported MJPEG format')
            with self._lock:
                self.width, self.height = int(pix.width), int(pix.height)
                self._card = bytes(caps.card).split(b'\0', 1)[0].decode('utf-8', 'replace')
            req = RequestBuffers()
            req.count, req.type, req.memory = 4, CAPTURE, MMAP
            _ioctl(fd, REQBUFS, req)
            allocated = True
            if not 1 <= req.count <= 16:
                raise RuntimeError('Unexpected camera buffer count')
            for index in range(req.count):
                item = _ioctl(fd, QUERYBUF, _buffer(index))
                if not 0 < item.length <= 16_000_000:
                    raise RuntimeError('Unexpected camera buffer size')
                maps.append(mmap.mmap(fd, item.length, flags=mmap.MAP_SHARED,
                                      prot=mmap.PROT_READ | mmap.PROT_WRITE, offset=item.m.offset))
                _ioctl(fd, QBUF, _buffer(index))
                queued = True
            _ioctl(fd, STREAMON, U32(CAPTURE))
            last_driver_frame = last_valid_frame = time.monotonic()
            next_publish = 0.0
            while not self._stop.is_set():
                now = time.monotonic()
                remaining = 8-(now-last_valid_frame)
                if remaining <= 0:
                    if now-last_driver_frame >= 8:
                        raise TimeoutError('No camera frames for 8 seconds; reconnecting')
                    raise TimeoutError('No valid camera JPEG frames for 8 seconds; reconnecting')
                ready, _, _ = select.select([fd], [], [], min(1, remaining))
                if not ready:
                    continue
                try:
                    item = _ioctl(fd, DQBUF, _buffer())
                except OSError as exc:
                    if exc.errno in (errno.EINTR, errno.EAGAIN):
                        # A driver may signal readiness without completing DQBUF.
                        # Avoid a tight loop and still check the deadline above.
                        self._stop.wait(.02)
                        continue
                    raise
                if item.index >= len(maps):
                    raise RuntimeError('Camera returned an invalid buffer index')
                try:
                    last_driver_frame = time.monotonic()
                    if item.bytesused > len(maps[item.index]):
                        raise RuntimeError('Camera frame exceeds its buffer')
                    if item.flags & 0x40 or last_driver_frame < next_publish:
                        continue
                    data = maps[item.index][:item.bytesused]
                    end = data.rfind(b'\xff\xd9')
                    if not data.startswith(b'\xff\xd8') or end < 2:
                        continue
                    with self._lock:
                        self._jpeg, self._frame_time = data[:end+2], time.time()
                        self._connected, self._error = True, None
                    last_valid_frame = time.monotonic()
                    next_publish = last_driver_frame+1/self.fps
                finally:
                    # Even discarded/invalid frames must return to the driver's queue.
                    _ioctl(fd, QBUF, _buffer(item.index))
        finally:
            def cleanup(label, fn):
                try:
                    fn()
                except Exception:
                    LOG.debug('Camera cleanup %s failed', label, exc_info=True)
            if fd is not None and queued:
                cleanup('streamoff', lambda: _ioctl(fd, STREAMOFF, U32(CAPTURE)))
            for mapping in maps:
                cleanup('unmap', mapping.close)
            if fd is not None and allocated:
                def release():
                    req = RequestBuffers()
                    req.type, req.memory = CAPTURE, MMAP
                    _ioctl(fd, REQBUFS, req)
                cleanup('release buffers', release)
            if fd is not None and original is not None and changed:
                cleanup('restore format', lambda: _ioctl(fd, S_FMT, original))
            if fd is not None:
                cleanup('close', lambda: os.close(fd))
            with self._lock:
                self._connected = False
