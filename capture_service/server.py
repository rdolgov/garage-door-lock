"""LAN dashboard and capture controls. Python stdlib HTTP, no cloud or GPIO."""
import argparse
from datetime import datetime, timezone
import errno
from html import escape
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import ipaddress
import json
import logging
import math
import os
from pathlib import Path
import re
import secrets
import shutil
import signal
import socket
import threading
import time
from urllib.parse import parse_qs, unquote, urlsplit
from zipfile import ZipFile, ZIP_STORED
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from camera import CameraStream
from collector import CaptureManager, utc
from audio import SpeakerOutput
from announcements import StatusAnnouncer
from detection import DetectionManager
from preview import PreviewCache
from web_diagnostics import WebDiagnostics, READ_ID
from status_probe import StatusProbe, StatusPending
from shutter_test import SPEED_RPM, ShutterTest
from shutter_follow import ShutterFollow

LOG = logging.getLogger(__name__)
STATIC = Path(__file__).resolve().parent/'static'
SESSION_ID = re.compile(r'^\d{8}T\d{6}Z_[a-f0-9]{8}$')
MAX_BODY = 8192
HEALTH_GIF = bytes.fromhex('47494638396101000100800000000000ffffff21f90401000000002c00000000010001000002024401003b')


def model_display_name(trained_at):
    """Format the bundle's build time in Pacific time."""
    if not isinstance(trained_at, str):
        return None
    stamp = trained_at[:-1] + '+00:00' if trained_at.endswith('Z') else trained_at
    try:
        built_at = datetime.fromisoformat(stamp)
        if built_at.tzinfo is not None:
            return built_at.astimezone(ZoneInfo('America/Los_Angeles')).strftime('%Y-%m-%d %H:%M:%S %Z')
    except (ValueError, OverflowError, ZoneInfoNotFoundError):
        pass
    return None


class CaptureServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True
    request_queue_size = 32

    def __init__(self, address, camera, manager, speaker=None, announcements=None, detector=None):
        self.camera, self.manager = manager.camera, manager
        self.speaker = speaker if speaker is not None else SpeakerOutput()
        self.announcements = announcements
        self.detector = detector
        self.web_diagnostics = WebDiagnostics(getattr(manager, 'data_dir', None))
        self.preview_cache = PreviewCache()
        self.status_probe = StatusProbe(lambda: self.status())
        self.shutter = ShutterTest()
        self.shutter_follow = ShutterFollow(self.shutter, detector, getattr(manager, 'data_dir', None))
        self.csrf_token = secrets.token_urlsafe(32)
        self.export_lock = threading.Lock()
        self.allowed_names = {'localhost', socket.gethostname().lower(),
                              socket.gethostname().lower()+'.local',
                              'pi3-robot', 'pi3-robot.local'}
        super().__init__(address, Handler)

    def status(self):
        with self.web_diagnostics.status_request():
            sample = self.web_diagnostics.sample
            announcements = sample('announcements', self.announcements.status) if self.announcements is not None else {
                'enabled': False, 'available': False, 'busy': False,
                'last_message': None, 'last_spoken_at': None, 'error': None}
            detection = sample('detection', self.detector.status) if self.detector is not None else {
                'operation_mode': 'collect', 'state': 'unknown', 'can_close': None,
                'audio_enabled': False, 'model': {'available': False}, 'error': None}
            model = detection.get('model', {})
            name = model_display_name(model.get('trained_at'))
            if name:
                detection = {**detection, 'model': {**model, 'display_name': name}}
            return {**sample('capture', self.manager.status),
                    'camera': sample('camera', self.camera.status),
                    'speaker': sample('speaker', self.speaker.status),
                    'announcements': announcements, 'detection': detection,
                    'time': utc(), 'csrf_token': self.csrf_token}

    def poll_status(self, *, timeout=None, max_sample_age=None):
        return self.status_probe.read(timeout=timeout, max_sample_age=max_sample_age)

    def control_status(self):
        # The mutation has already completed. Never turn a delayed status read
        # into an apparent failure of the user's successful control action.
        self.status_probe.invalidate()
        try:
            return self.poll_status()
        except StatusPending:
            return {'ok': True, 'status_pending': True}
        except Exception:
            LOG.exception('Status unavailable after a completed control action')
            return {'ok': True, 'status_pending': True}

    def server_close(self):
        self.shutter_follow.close()
        self.shutter.close()
        self.status_probe.close()
        super().server_close()


class DualStackCaptureServer(CaptureServer):
    """One IPv6 wildcard listener also accepts IPv4-mapped connections."""
    address_family = socket.AF_INET6

    def server_bind(self):
        # Set this explicitly: the OS default differs between platforms.
        self.socket.setsockopt(socket.IPPROTO_IPV6, socket.IPV6_V6ONLY, 0)
        super().server_bind()


def create_server(host, port, camera, manager, speaker=None, announcements=None, detector=None):
    """Choose a listener without silently hiding a busy port or denied bind."""
    args = (camera, manager, speaker, announcements)
    if detector is not None:
        args += (detector,)
    if host in ('auto', ''):
        if socket.has_ipv6:
            try:
                return DualStackCaptureServer(('::', port), *args)
            except OSError as exc:
                unsupported = {errno.EAFNOSUPPORT, errno.EPROTONOSUPPORT,
                               errno.ENOPROTOOPT, errno.EOPNOTSUPP,
                               errno.EADDRNOTAVAIL, errno.ENOSYS}
                if exc.errno not in unsupported:
                    raise
                LOG.warning('IPv6 listener unavailable; using IPv4: %s', exc)
        return CaptureServer(('0.0.0.0', port), *args)
    if ':' in host:
        return DualStackCaptureServer((host, port), *args)
    return CaptureServer((host, port), *args)


class Handler(BaseHTTPRequestHandler):
    # Connection-close HTTP avoids holding the Pi's threads open for idle tabs.
    protocol_version = 'HTTP/1.0'
    server_version = 'GarageCapture/1.0'
    sys_version = ''

    def setup(self):
        super().setup()
        self.connection.settimeout(20)

    def log_message(self, fmt, *args):
        if len(args) > 1 and str(args[1]) in ('200', '304'):
            return
        LOG.info('%s %s', self.client_address[0], fmt % args)

    def _headers(self, code, content_type, length=None, download=None, location=None):
        self._response_code = code
        self._response_size = length
        self.send_response(code)
        self.send_header('Content-Type', content_type)
        self.send_header('Cache-Control', 'no-store')
        self.send_header('X-Content-Type-Options', 'nosniff')
        self.send_header('X-Frame-Options', 'DENY')
        self.send_header('Referrer-Policy', 'no-referrer')
        self.send_header('Content-Security-Policy',
                         "default-src 'self'; script-src 'self'; style-src 'self'; "
                         "img-src 'self' blob:; connect-src 'self'; form-action 'self'; frame-ancestors 'none'; base-uri 'none'")
        if length is not None:
            self.send_header('Content-Length', str(length))
        if download:
            self.send_header('Content-Disposition', 'attachment; filename="'+download+'"')
        if location:
            self.send_header('Location', location)
        self.end_headers()

    def _json(self, data, code=200):
        payload = json.dumps(data, allow_nan=False).encode()
        self._headers(code, 'application/json; charset=utf-8', len(payload))
        if self.command != 'HEAD':
            self.wfile.write(payload)
        self._write_completed = True

    def _file(self, path, content_type):
        with path.open('rb') as stream:
            self._headers(200, content_type, os.fstat(stream.fileno()).st_size)
            if self.command != 'HEAD':
                shutil.copyfileobj(stream, self.wfile, 64*1024)

    def _simple_page(self, query=None, *, error=None, code=200):
        """A native navigation/form path independent of fetch and XHR sessions.

        Use the same bounded status probe and fresh assessment rules. The page
        never reuses an old assessment or initiates a capture through GET.
        """
        try:
            status = self.server.poll_status()
        except StatusPending:
            status = {}
        except Exception:
            LOG.warning('Simple dashboard status is unavailable', exc_info=True)
            status = {}
        detection, camera = status.get('detection', {}), status.get('camera', {})
        age = detection.get('frame_age_seconds')
        fresh = (detection.get('operation_mode') == 'detect'
                 and isinstance(age, (int, float)) and not isinstance(age, bool)
                 and math.isfinite(age) and 0 <= age <= 3
                 and camera.get('connected') is True and not camera.get('error'))
        state = detection.get('state') if fresh else 'unknown'
        title, description = {
            'closed': ('Door closed', 'The clearance check is skipped while the door is closed.'),
            'open_clear': ('Door open · Clear', 'The current camera assessment accepts this clear view.'),
            'open_blocked': ('Door open · Blocked / unconfirmed', 'Clearance is not confirmed. Check the camera view.'),
        }.get(state, ('Assessment unavailable', 'Waiting for a fresh detection result.'))
        if state == 'closed' and detection.get('pipeline_stage') == 'low_contrast_assumed_closed':
            title = 'Assumed closed · low contrast'
            description = 'The view is too low in contrast. The model was skipped.'
        if fresh and state == 'unknown' and detection.get('decision_basis') == 'door_motion':
            title = 'Door motion detected'
            description = 'Waiting for the view to settle.'
        if state not in ('closed', 'open_clear', 'open_blocked'):
            state = 'unknown'
        if not status:
            description = 'The Pi is online, but status is delayed. This page will try again.'
        frame_time = escape(str(detection.get('frame_timestamp') or 'No current assessment'))
        image_time = escape(str(camera.get('last_frame_at') or 'Waiting for camera information'))
        model = detection.get('model', {})
        model_name = escape(str(model.get('display_name') or model.get('model_id') or 'Unavailable'))
        notice = ''
        if error:
            notice = '<p class="notice error-notice" role="alert">'+escape(str(error))+'</p>'
        saved = (query or {}).get('saved', [])
        if len(saved) == 1 and re.fullmatch(r'\d{8}T\d{6}_\d{6}Z_[a-f0-9]{8}\.jpg', saved[0]):
            notice += '<p class="notice">Snapshot saved. <a href="/media/'+saved[0]+'">Open saved image</a>.</p>'
        disabled = ' disabled' if camera.get('connected') is False else ''
        payload = f'''<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<meta http-equiv="refresh" content="4;url=/simple"><title>Garage camera · Simple view</title>
<link rel="stylesheet" href="/static/style.css"></head><body><main class="page simple-page">
<header class="page-header"><div><p class="eyebrow">GARAGE CAMERA</p><h1>Simple view</h1></div>
<div class="header-actions"><a class="button secondary" href="/simple">Refresh now</a><a class="button secondary" href="/">Full dashboard</a></div></header>
{notice}<section class="panel detection-panel"><div class="detection-result simple-assessment" data-state="{state}" data-active="true">
<div class="detection-copy simple-current"><p class="eyebrow">CURRENT CAMERA ASSESSMENT</p><h3>{title}</h3><p>{description}</p></div>
<div class="detection-copy simple-expired"><p class="eyebrow">REFRESH NEEDED</p><h3>Assessment expired</h3><p>Refresh this page for a current result. The camera image below may also be old.</p></div></div>
<div class="detection-details"><div><p class="subtle">Assessment frame: {frame_time}</p>
<p class="prototype-note">Experimental camera assessment. No garage door control is connected.</p></div></div></section>
<section class="panel simple-preview"><div class="panel-header"><div><h2>Camera view</h2><p class="subtle">Camera frame: {image_time}</p></div></div>
<img class="simple-image" src="/preview-small.jpg?t={time.time_ns()}" alt="Camera frame loaded with this page">
<form class="capture-controls" method="post" action="/simple/snapshot">
<input type="hidden" name="csrf_token" value="{escape(self.server.csrf_token)}">
<button class="button primary" type="submit"{disabled}>Save snapshot</button></form>
<p class="control-help">Updates every four seconds with ordinary page loads. The assessment expires if a refresh fails. Save snapshot keeps a full-resolution image on the Pi.</p></section>
<footer><span>Simple view uses no JavaScript or background API reads.</span><span>Model: {model_name}</span></footer>
</main></body></html>'''.encode('utf-8')
        self._headers(code, 'text/html; charset=utf-8', len(payload))
        if self.command != 'HEAD':
            self.wfile.write(payload)
        self._write_completed = True

    def _simple_snapshot(self):
        """Native form POST; same CSRF/origin boundaries as the JSON controls."""
        origin = self.headers.get('Origin')
        expected_origin = 'http://'+self.headers.get('Host', '')
        if (self.headers.get('Sec-Fetch-Site') == 'cross-site'
                or origin is not None and origin != expected_origin):
            self._simple_page(error='Use this Pi page to save a snapshot.', code=403)
            return
        if self.headers.get('Transfer-Encoding'):
            self._simple_page(error='Unsupported request encoding.', code=400)
            return
        length = int(self.headers.get('Content-Length', '0'))
        if not 0 < length <= 1024 or self.headers.get_content_type() != 'application/x-www-form-urlencoded':
            self._simple_page(error='Snapshot requires the form on this page.', code=400)
            return
        try:
            values = parse_qs(self.rfile.read(length).decode('ascii'), keep_blank_values=True,
                              strict_parsing=True, max_num_fields=2)
        except (ValueError, UnicodeError):
            self._simple_page(error='Invalid snapshot form.', code=400)
            return
        tokens = values.get('csrf_token', [])
        if (set(values) != {'csrf_token'} or len(tokens) != 1
                or not secrets.compare_digest(tokens[0], self.server.csrf_token)):
            self._simple_page(error='Refresh this page before saving a snapshot.', code=403)
            return
        try:
            item = self.server.manager.snapshot()
        except (ValueError, RuntimeError) as exc:
            self._simple_page(error=str(exc), code=409)
            return
        # Invalidate any assessment sampled before the completed write. A normal
        # redirect makes Refresh safe: it cannot replay the snapshot POST.
        self.server.status_probe.invalidate()
        self._headers(303, 'text/html; charset=utf-8', 0,
                      location='/simple?saved='+item['filename'])
        self._write_completed = True

    def _valid_host(self):
        try:
            parsed = urlsplit('http://'+self.headers.get('Host', ''))
            host = parsed.hostname
            if not host or parsed.username or parsed.password or parsed.path:
                return False
            if host.lower() in self.server.allowed_names:
                return True
            address = ipaddress.ip_address(host)
            return address.is_private and not address.is_unspecified
        except ValueError:
            return False

    def _request(self):
        if not self._valid_host():
            self._json({'error': 'Use the Pi hostname or its local IP address.'}, 403)
            return None
        target = urlsplit(self.path)
        # All paths are exact static routes or strictly validated image names.
        return unquote(target.path), parse_qs(target.query, keep_blank_values=True)

    @staticmethod
    def _session(query):
        values = query.get('session_id', [])
        if not values:
            return None
        if len(values) != 1 or not SESSION_ID.fullmatch(values[0]):
            raise ValueError('Invalid session identifier')
        return values[0]

    @staticmethod
    def _integer(query, name, default):
        values = query.get(name, [str(default)])
        if len(values) != 1 or not re.fullmatch(r'\d{1,8}', values[0]):
            raise ValueError('Invalid '+name)
        return int(values[0])

    def do_HEAD(self):
        self.do_GET()

    def do_GET(self):
        started = time.monotonic()
        path, read_id = '', ''
        self._response_code, self._response_size, self._write_completed = None, None, False
        try:
            request = self._request()
            if request is None:
                return
            path, query = request
            tags = query.get('read_id', [])
            if len(tags) == 1 and READ_ID.fullmatch(tags[0]):
                read_id = tags[0]
            static = {'/': ('index.html', 'text/html; charset=utf-8'),
                      '/shutter': ('shutter.html', 'text/html; charset=utf-8'),
                      '/static/shutter.js': ('shutter.js', 'text/javascript; charset=utf-8'),
                      '/static/app.js': ('app.js', 'text/javascript; charset=utf-8'),
                      '/static/style.css': ('style.css', 'text/css; charset=utf-8')}
            if path in static:
                name, kind = static[path]
                self._file(STATIC/name, kind)
            elif path == '/simple':
                read_id = read_id or 'simple_'+secrets.token_hex(12)
                self._simple_page(query)
            elif path == '/api/status':
                try:
                    self._json(self.server.poll_status())
                except StatusPending:
                    self._json({'error': 'Dashboard status is delayed; the Pi is online.',
                                'status_pending': True}, 503)
            elif path == '/api/health':
                self._json(self.server.web_diagnostics.health())
            elif path == '/api/shutter':
                self._json({'configured': self.server.shutter.configured,
                            'speed_rpm': SPEED_RPM,
                            'csrf_token': self.server.csrf_token})
            elif path == '/api/shutter/follow':
                self._json(self.server.shutter_follow.read())
            elif path == '/api/diagnostics':
                self._json(self.server.web_diagnostics.read_diagnostics())
            elif path == '/api/health.gif':
                self._headers(200, 'image/gif', len(HEALTH_GIF))
                if self.command != 'HEAD':
                    self.wfile.write(HEALTH_GIF)
                self._write_completed = True
            elif path == '/api/frames':
                self._json(self.server.manager.list_frames(
                    self._integer(query, 'limit', 48), self._integer(query, 'offset', 0),
                    self._session(query)))
            elif path == '/api/sessions':
                self._json({'items': self.server.manager.list_sessions()})
            elif path in ('/preview.jpg', '/preview-small.jpg'):
                jpeg, timestamp = self.server.camera.latest()
                if jpeg and path == '/preview-small.jpg':
                    jpeg = self.server.preview_cache.get(jpeg, timestamp)
                if not jpeg:
                    self._json({'error': 'Waiting for a fresh camera frame.'}, 503)
                    return
                self._headers(200, 'image/jpeg', len(jpeg))
                if self.command != 'HEAD':
                    self.wfile.write(jpeg)
            elif path.startswith('/media/') or path.startswith('/thumbs/'):
                thumbnail = path.startswith('/thumbs/')
                filename = path.split('/', 2)[2]
                image = self.server.manager.resolve_frame(filename, thumbnail=thumbnail)
                if image is None:
                    self._json({'error': 'Image not found.'}, 404)
                else:
                    try:
                        self._file(image, 'image/jpeg')
                    except FileNotFoundError:
                        self._json({'error': 'Image not found.'}, 404)
            elif path == '/api/export.zip':
                self._export(self._session(query))
            else:
                self._json({'error': 'Not found.'}, 404)
        except (ValueError, TypeError) as exc:
            self._json({'error': str(exc)}, 400)
        except (BrokenPipeError, ConnectionResetError, TimeoutError):
            pass
        except Exception:
            LOG.exception('GET request failed')
            self._json({'error': 'Request failed; check service logs.'}, 500)
        finally:
            if read_id:
                self.server.web_diagnostics.record_read(read_id, path, self.client_address[0],
                    self._response_code, self._response_size, time.monotonic()-started, self._write_completed)

    def do_POST(self):
        try:
            request = self._request()
            if request is None:
                return
            path, query = request
            if path == '/simple/snapshot':
                self._simple_snapshot()
                return
            # Browsers cannot obtain this token cross-origin. Also reject explicit
            # cross-site requests and mismatched Origin (including foreign ports).
            origin = self.headers.get('Origin')
            expected_origin = 'http://'+self.headers.get('Host', '')
            if (not secrets.compare_digest(self.headers.get('X-CSRF-Token', ''), self.server.csrf_token)
                    or self.headers.get('Sec-Fetch-Site') == 'cross-site'
                    or (origin is not None and origin != expected_origin)):
                self._json({'error': 'Refresh this page before changing capture controls.'}, 403)
                return
            if self.headers.get('Transfer-Encoding'):
                self._json({'error': 'Unsupported request encoding.'}, 400)
                return
            length = int(self.headers.get('Content-Length', '0'))
            if not 0 <= length <= MAX_BODY:
                self._json({'error': 'Request is too large.'}, 413)
                return
            if length and self.headers.get_content_type() != 'application/json':
                self._json({'error': 'Controls require JSON.'}, 415)
                return
            payload = json.loads(self.rfile.read(length)) if length else {}
            if not isinstance(payload, dict):
                raise ValueError('Expected a JSON object')
            if path in ('/api/shutter', '/api/shutter/follow'):
                if origin != expected_origin:
                    self._json({'error': 'Open Shutter test from the garage dashboard.'}, 403)
                    return
                if path == '/api/shutter/follow':
                    self._json(self.server.shutter_follow.configure(payload))
                else:
                    self._json(self.server.shutter_follow.manual(payload))
                return
            if path == '/api/client-events':
                self.server.web_diagnostics.record_events(
                    payload, self.client_address[0], self.headers.get('User-Agent', ''))
                self._json({'ok': True})
                return
            elif path == '/api/start':
                if self.server.detector is not None:
                    self.server.detector.start_collection(payload)
                else:
                    self.server.manager.start(payload)
            elif path == '/api/stop':
                if payload:
                    raise ValueError('Stop takes no settings')
                if self.server.detector is not None:
                    self.server.detector.stop_collection()
                else:
                    self.server.manager.stop()
            elif path == '/api/settings':
                if self.server.detector is not None:
                    self.server.detector.update_capture_settings(payload)
                else:
                    self.server.manager.update_settings(payload)
            elif path == '/api/operation':
                if set(payload) != {'mode'} or payload['mode'] not in ('collect', 'detect'):
                    raise ValueError('Operating mode requires only mode: collect or detect.')
                if self.server.detector is None:
                    raise RuntimeError('Detection is not configured.')
                self.server.detector.set_mode(payload['mode'], return_status=False)
            elif path == '/api/detection/settings':
                if set(payload) != {'audio_enabled'} or type(payload['audio_enabled']) is not bool:
                    raise ValueError('Detection sound requires only an audio_enabled boolean.')
                if self.server.detector is None:
                    raise RuntimeError('Detection is not configured.')
                self.server.detector.set_audio_enabled(payload['audio_enabled'], return_status=False)
            elif path == '/api/snapshot':
                if payload:
                    raise ValueError('Snapshot takes no settings')
                item = self.server.manager.snapshot()
                self._json({'item': item, **self.server.control_status()})
                return
            elif path == '/api/speaker/test':
                if payload:
                    raise ValueError('Speaker test takes no settings')
                self.server.speaker.test()
            elif path == '/api/audio/settings':
                if set(payload) != {'enabled'} or type(payload['enabled']) is not bool:
                    raise ValueError('Spoken status requires only an enabled boolean')
                announcements = self.server.announcements
                if announcements is None:
                    raise RuntimeError('Spoken status is not configured.')
                if payload['enabled'] and not announcements.status()['available']:
                    raise RuntimeError('Spoken status is unavailable. Check audio output and the speech tool.')
                announcements.set_enabled(payload['enabled'])
            else:
                self._json({'error': 'Not found.'}, 404)
                return
            self._json(self.server.control_status())
        except (ValueError, TypeError, json.JSONDecodeError) as exc:
            self._json({'error': str(exc)}, 400)
        except RuntimeError as exc:
            message = str(exc)
            self._json({'error': message}, 507 if ('Storage limit' in message or 'disk reserve' in message) else 409)
        except (BrokenPipeError, ConnectionResetError, TimeoutError):
            pass
        except Exception:
            LOG.exception('Capture control failed')
            self._json({'error': 'Capture control failed; check service logs.'}, 500)

    def _export(self, session_id):
        if not self.server.export_lock.acquire(blocking=False):
            self._json({'error': 'Another export is in progress. Try again shortly.'}, 409)
            return
        try:
            rows = self.server.manager.export_rows(session_id)
            filename = 'garage-capture-'+(session_id or datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ'))+'.zip'
            self._headers(200, 'application/zip', download=filename)
            if self.command == 'HEAD':
                return
            # zipfile supports this unseekable output: JPEGs stream from disk,
            # without another multi-GB archive on the SD card or in RAM.
            with ZipFile(self.wfile, 'w', compression=ZIP_STORED, allowZip64=True) as bundle:
                bundle.writestr('README.txt',
                    'Captured JPEG images and manifest.jsonl. Times are UTC.\n'
                    'reason is motion, background, interval, baseline or manual.\n'
                    'Motion scores are scene change measurements, not obstruction labels.\n')
                exported = []
                for row in rows:
                    image = self.server.manager.resolve_frame(row['filename'])
                    if image is None:
                        continue
                    try:
                        stream = image.open('rb')
                    except FileNotFoundError:
                        continue
                    with stream, bundle.open('images/'+row['filename'], 'w', force_zip64=True) as entry:
                        shutil.copyfileobj(stream, entry, 64*1024)
                    exported.append(row)
                with bundle.open('manifest.jsonl', 'w', force_zip64=True) as manifest:
                    for row in exported:
                        manifest.write((json.dumps(row)+'\n').encode())
        except (BrokenPipeError, ConnectionResetError, TimeoutError):
            pass
        finally:
            self.server.export_lock.release()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--host', default='auto',
                        help='auto serves IPv4 and IPv6 when available; or bind an explicit address')
    parser.add_argument('--port', type=int, default=8080)
    parser.add_argument('--data-dir', type=Path, default=Path.home()/'garage-capture-data')
    parser.add_argument('--device', default='/dev/video0')
    parser.add_argument('--width', type=int, default=1280)
    parser.add_argument('--height', type=int, default=720)
    parser.add_argument('--fps', type=float, default=3)
    parser.add_argument('--audio-device', default='', nargs='?', const='',
                        help='Fixed ALSA output for test chimes and spoken status; empty disables audio')
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format='%(asctime)s %(levelname)s %(name)s: %(message)s')
    camera = CameraStream(args.device, args.width, args.height, args.fps)
    manager = CaptureManager(camera, args.data_dir)
    camera = manager.camera
    speaker = SpeakerOutput(args.audio_device)
    announcements = StatusAnnouncer(camera, manager, speaker, args.data_dir)
    # Imported here to keep existing embedding/test callers compatible.
    from detection_audio import DetectionAudio
    detector = DetectionManager(manager, args.data_dir, DetectionAudio(speaker), announcements)
    server = create_server(args.host, args.port, camera, manager, speaker, announcements, detector)
    def shutdown(signum, frame):
        threading.Thread(target=server.shutdown, daemon=True).start()
    signal.signal(signal.SIGINT, shutdown)
    signal.signal(signal.SIGTERM, shutdown)
    try:
        camera.start()
        detector.start()
        server.shutter_follow.start()
        announcements.start()
        LOG.info('Capture dashboard listening on port %s; images at %s', args.port, args.data_dir)
        server.serve_forever(poll_interval=.25)
    finally:
        server.server_close()
        try:
            detector.close()
        finally:
            try:
                announcements.close()
            finally:
                try:
                    manager.close()
                finally:
                    camera.stop()


if __name__ == '__main__':
    main()
