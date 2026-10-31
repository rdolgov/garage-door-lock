"""One temporary MJPEG camera stream, one returned JPEG, using Python stdlib only.

Run on the Pi as a user already allowed to open /dev/video0 (or via sudo -n).
This script never requests credentials, installs software, edits permissions,
changes services, or touches GPIO. It does not write an image on the Pi.

ABI and sequence references:
https://raw.githubusercontent.com/torvalds/linux/v6.8/include/uapi/linux/videodev2.h
https://docs.kernel.org/userspace-api/media/v4l/mmap.html
https://docs.kernel.org/userspace-api/media/v4l/vidioc-streamon.html
"""
import argparse
import base64
import ctypes as C
import errno
import json
import mmap
import os
import platform
import select
import signal
import stat
import sys
import time

U8, U32, S32, U64, S64 = C.c_uint8, C.c_uint32, C.c_int32, C.c_uint64, C.c_int64
CAPTURE, MMAP = 1, 1
CAP_DEVICE_CAPS, CAP_STREAMING, CAP_VIDEO_CAPTURE = 0x80000000, 0x04000000, 1
BUFFER_ERROR = 0x40
MJPG = int.from_bytes(b'MJPG', 'little')


class Capability(C.Structure):
    _fields_ = [('driver', U8 * 16), ('card', U8 * 32), ('bus_info', U8 * 32),
                ('version', U32), ('capabilities', U32), ('device_caps', U32),
                ('reserved', U32 * 3)]


class PixelFormat(C.Structure):
    _fields_ = [(name, U32) for name in ('width', 'height', 'pixelformat', 'field',
                'bytesperline', 'sizeimage', 'colorspace', 'priv', 'flags',
                'ycbcr_enc', 'quantization', 'xfer_func')]


class FormatUnion(C.Union):
    # The real union also includes pointer-bearing formats: force LP64 alignment.
    _fields_ = [('pix', PixelFormat), ('raw_data', U8 * 200), ('alignment', U64)]


class Format(C.Structure):
    _fields_ = [('type', U32), ('fmt', FormatUnion)]


class FormatDescription(C.Structure):
    _fields_ = [('index', U32), ('type', U32), ('flags', U32),
                ('description', U8 * 32), ('pixelformat', U32),
                ('mbus_code', U32), ('reserved', U32 * 3)]


class RequestBuffers(C.Structure):
    _fields_ = [('count', U32), ('type', U32), ('memory', U32),
                ('capabilities', U32), ('flags', U8), ('reserved', U8 * 3)]


class Timeval(C.Structure):
    # Explicit LP64 widths, including when --check-abi runs on Windows.
    _fields_ = [('tv_sec', S64), ('tv_usec', S64)]


class Timecode(C.Structure):
    _fields_ = [('type', U32), ('flags', U32), ('frames', U8), ('seconds', U8),
                ('minutes', U8), ('hours', U8), ('userbits', U8 * 4)]


class BufferMemory(C.Union):
    _fields_ = [('offset', U32), ('userptr', U64), ('planes', U64), ('fd', S32)]


class Buffer(C.Structure):
    _fields_ = [('index', U32), ('type', U32), ('bytesused', U32), ('flags', U32),
                ('field', U32), ('timestamp', Timeval), ('timecode', Timecode),
                ('sequence', U32), ('memory', U32), ('m', BufferMemory),
                ('length', U32), ('reserved2', U32), ('request_fd', S32)]


def ioctl_code(direction, number, structure):
    return (direction << 30) | (C.sizeof(structure) << 16) | (ord('V') << 8) | number


QUERYCAP = ioctl_code(2, 0, Capability)
ENUM_FMT = ioctl_code(3, 2, FormatDescription)
G_FMT, S_FMT = ioctl_code(3, 4, Format), ioctl_code(3, 5, Format)
REQBUFS = ioctl_code(3, 8, RequestBuffers)
QUERYBUF, QBUF, DQBUF = [ioctl_code(3, number, Buffer) for number in (9, 15, 17)]
STREAMON, STREAMOFF = [ioctl_code(1, number, U32) for number in (18, 19)]


def abi_facts():
    expected = {Capability: 104, PixelFormat: 48, Format: 208,
                FormatDescription: 64, RequestBuffers: 20, Timeval: 16,
                Timecode: 16, Buffer: 88}
    sizes = {kind.__name__: C.sizeof(kind) for kind in expected}
    if any(C.sizeof(kind) != size for kind, size in expected.items()):
        raise RuntimeError('Unsupported V4L2 structure sizes: ' + str(sizes))
    offsets = {'format_union': Format.fmt.offset,
               'buffer_timestamp': Buffer.timestamp.offset,
               'buffer_memory': Buffer.memory.offset,
               'buffer_union': Buffer.m.offset, 'buffer_length': Buffer.length.offset}
    if offsets != {'format_union': 8, 'buffer_timestamp': 24, 'buffer_memory': 60,
                   'buffer_union': 64, 'buffer_length': 72}:
        raise RuntimeError('Unsupported V4L2 field offsets: ' + str(offsets))
    expected_codes = {QUERYCAP: 0x80685600, ENUM_FMT: 0xC0405602,
                      G_FMT: 0xC0D05604, S_FMT: 0xC0D05605,
                      REQBUFS: 0xC0145608, QUERYBUF: 0xC0585609,
                      QBUF: 0xC058560F, DQBUF: 0xC0585611,
                      STREAMON: 0x40045612, STREAMOFF: 0x40045613}
    if any(actual != wanted for actual, wanted in expected_codes.items()):
        raise RuntimeError('Unsupported V4L2 ioctl encoding')
    return {'sizes': sizes, 'offsets': offsets}


def text(value):
    return bytes(value).split(b'\0', 1)[0].decode('utf-8', 'replace')


def xioctl(fd, number, value):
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


def buffer(index=0):
    value = Buffer()
    value.type, value.memory, value.index = CAPTURE, MMAP, index
    return value


def format_details(value):
    pix = value.fmt.pix
    return {'width': pix.width, 'height': pix.height,
            'fourcc': int(pix.pixelformat).to_bytes(4, 'little').decode('ascii', 'replace'),
            'sizeimage': pix.sizeimage, 'bytesperline': pix.bytesperline}


def capture(result, timeout_seconds=10):
    if sys.platform != 'linux' or sys.byteorder != 'little' or C.sizeof(C.c_void_p) != 8:
        raise RuntimeError('Capture requires little-endian 64-bit Linux')
    if platform.machine().lower() not in ('aarch64', 'arm64', 'x86_64'):
        raise RuntimeError('Unsupported architecture: ' + platform.machine())
    fd, original, allocated, queued = None, None, False, False
    format_change_attempted = False
    maps = []
    cleanup = []
    result['cleanup'] = cleanup
    deadline = time.monotonic() + timeout_seconds

    def clean(action, operation):
        try:
            operation()
            cleanup.append({'action': action, 'ok': True})
        except Exception as exc:
            cleanup.append({'action': action, 'ok': False, 'error': str(exc)})

    try:
        fd = os.open('/dev/video0', os.O_RDWR | os.O_NONBLOCK | os.O_CLOEXEC)
        if not stat.S_ISCHR(os.fstat(fd).st_mode):
            raise RuntimeError('/dev/video0 is not a character device')
        caps = xioctl(fd, QUERYCAP, Capability())
        effective = caps.device_caps if caps.capabilities & CAP_DEVICE_CAPS else caps.capabilities
        result['device'] = {'path': '/dev/video0', 'driver': text(caps.driver),
                            'card': text(caps.card), 'bus_info': text(caps.bus_info),
                            'effective_capabilities': hex(effective)}
        if text(caps.driver) != 'uvcvideo':
            raise RuntimeError('Expected the existing UVC USB webcam, not another video device')
        if effective & (CAP_VIDEO_CAPTURE | CAP_STREAMING) != (CAP_VIDEO_CAPTURE | CAP_STREAMING):
            raise RuntimeError('Device lacks single-planar capture + streaming support')
        formats = []
        for index in range(64):
            desc = FormatDescription()
            desc.index, desc.type = index, CAPTURE
            try:
                xioctl(fd, ENUM_FMT, desc)
            except OSError as exc:
                if exc.errno == errno.EINVAL:
                    break
                raise
            formats.append(desc.pixelformat)
        if MJPG not in formats:
            raise RuntimeError('Device does not advertise MJPG capture')
        original = Format()
        original.type = CAPTURE
        xioctl(fd, G_FMT, original)
        result['original_format'] = format_details(original)
        requested = Format()
        requested.type = CAPTURE
        requested.fmt.pix.width, requested.fmt.pix.height = 640, 480
        requested.fmt.pix.pixelformat = MJPG
        requested.fmt.pix.field = 0  # Let the driver choose a supported field order.
        format_change_attempted = True
        xioctl(fd, S_FMT, requested)
        result['capture_format'] = format_details(requested)
        if (requested.fmt.pix.width, requested.fmt.pix.height,
                requested.fmt.pix.pixelformat) != (640, 480, MJPG):
            raise RuntimeError('Driver did not accept 640x480 MJPG')
        req = RequestBuffers()
        req.count, req.type, req.memory = 4, CAPTURE, MMAP
        xioctl(fd, REQBUFS, req)
        allocated = True
        if not 1 <= req.count <= 16:
            raise RuntimeError('Unexpected MMAP buffer count: ' + str(req.count))
        for index in range(req.count):
            item = xioctl(fd, QUERYBUF, buffer(index))
            if not 0 < item.length <= 8_000_000:
                raise RuntimeError('Unexpected MMAP buffer length')
            maps.append(mmap.mmap(fd, item.length, flags=mmap.MAP_SHARED,
                                  prot=mmap.PROT_READ | mmap.PROT_WRITE,
                                  offset=item.m.offset))
            xioctl(fd, QBUF, buffer(index))
            queued = True
        xioctl(fd, STREAMON, U32(CAPTURE))
        result['stream_started'] = True
        discarded = 0
        while True:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise TimeoutError('No complete MJPEG frame within 10 seconds')
            ready, _, _ = select.select([fd], [], [], remaining)
            if not ready:
                raise TimeoutError('Timed out waiting for a camera frame')
            try:
                item = xioctl(fd, DQBUF, buffer())
            except OSError as exc:
                if exc.errno in (errno.EAGAIN, errno.EINTR):
                    continue
                raise
            if item.index >= len(maps):
                raise RuntimeError('Driver returned an out-of-range buffer index')
            if item.bytesused > len(maps[item.index]):
                raise RuntimeError('Driver returned bytesused beyond the mapped buffer')
            data = maps[item.index][:item.bytesused]
            end = data.rfind(b'\xff\xd9')
            if not (item.flags & BUFFER_ERROR) and data.startswith(b'\xff\xd8') and end >= 2:
                data = data[:end+2]
                result.update({'photo_jpeg_base64': base64.b64encode(data).decode('ascii'),
                    'jpeg_bytes': len(data), 'frame_sequence': item.sequence,
                    'frame_timestamp': {'seconds': item.timestamp.tv_sec,
                                        'microseconds': item.timestamp.tv_usec},
                    'discarded_incomplete_frames': discarded})
                break
            discarded += 1
            xioctl(fd, QBUF, buffer(item.index))
    finally:
        # The capture deadline must not interrupt the resource-release sequence.
        signal.setitimer(signal.ITIMER_REAL, 0)
        # A failed STREAMON may leave queued buffers; STREAMOFF cancels that queue.
        if fd is not None and queued:
            clean('VIDIOC_STREAMOFF', lambda: xioctl(fd, STREAMOFF, U32(CAPTURE)))
        for index, mapping in enumerate(maps):
            clean('unmap_' + str(index), mapping.close)
        if fd is not None and allocated:
            def release():
                req = RequestBuffers()
                req.type, req.memory = CAPTURE, MMAP
                xioctl(fd, REQBUFS, req)  # count=0, after all mappings are closed.
            clean('VIDIOC_REQBUFS_count_0', release)
        if fd is not None and original is not None and format_change_attempted:
            clean('restore_original_format', lambda: xioctl(fd, S_FMT, original))
        if fd is not None:
            clean('close_device', lambda: os.close(fd))
        result['cleanup_complete'] = all(item['ok'] for item in cleanup)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--check-abi', action='store_true', help='Check layouts only; never opens camera')
    args = parser.parse_args()
    result = {'ok': False, 'abi': abi_facts()}
    if args.check_abi:
        result['ok'] = True
        print(json.dumps(result))
        return 0
    previous = {}

    def interrupted(signum, frame):
        raise TimeoutError('Camera check interrupted or exceeded its 10-second deadline')

    try:
        if sys.platform == 'linux':
            for name in ('SIGALRM', 'SIGTERM', 'SIGHUP'):
                sig = getattr(signal, name)
                previous[sig] = signal.signal(sig, interrupted)
            signal.setitimer(signal.ITIMER_REAL, 10)
        capture(result, timeout_seconds=10)
        result['ok'] = bool(result.get('photo_jpeg_base64')) and result.get('cleanup_complete', False)
    except (Exception, KeyboardInterrupt) as exc:
        result['error'] = str(exc) or type(exc).__name__
    finally:
        if sys.platform == 'linux':
            signal.setitimer(signal.ITIMER_REAL, 0)
            for sig, handler in previous.items():
                signal.signal(sig, handler)
    print(json.dumps(result))
    return 0 if result['ok'] else 1


if __name__ == '__main__':
    raise SystemExit(main())
