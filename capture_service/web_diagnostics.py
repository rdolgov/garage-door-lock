"""Bounded local browser diagnostics, separate from capture and device locks."""
from contextlib import contextmanager
from collections import deque
from datetime import datetime, timezone
import json
import logging
import math
from pathlib import Path
import re
import secrets
import threading
import time

LOG = logging.getLogger(__name__)
MAX_LOG_BYTES = 256 * 1024
MAX_DURATION_MS = 24 * 60 * 60 * 1000
MAX_AGE_MS = 365 * 24 * 60 * 60 * 1000
EVENTS = frozenset(('request_failed', 'request_recovered', 'render_error', 'auto_reload',
                   'pageshow', 'visibility', 'online', 'offline', 'runtime_error', 'health_result'))
STAGES = frozenset(('fetch', 'body', 'parse', 'render', 'lifecycle', 'health'))
REQUESTS = frozenset(('/api/status', '/api/frames', '/preview.jpg', '/preview-small.jpg',
                      '/api/health', '/api/start', '/api/stop', '/api/settings', '/api/operation',
                      '/api/detection/settings', '/api/snapshot', '/api/speaker/test',
                      '/api/audio/settings', '/api/health.gif'))
FIELDS = frozenset(('event', 'at', 'request', 'stage', 'status', 'duration_ms', 'name',
                    'message', 'visibility', 'online', 'status_age_ms', 'preview_age_ms',
                    'active_requests', 'page_id', 'client_build', 'transport', 'read_id'))
CLIENT_ID = re.compile(r'^[A-Za-z0-9_-]{8,64}$')
READ_ID = re.compile(r'^[A-Za-z0-9_-]{8,96}$')
ISO_TIME = re.compile(r'^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:\.\d{1,6})?(?:Z|[+-]\d\d:\d\d)$')
URL = re.compile(r'\b(?:https?|wss?)://\S+', re.IGNORECASE)
SECRET = re.compile(r'\b(?:x-csrf-token|csrf_token|authorization|cookie)[\"\']?\s*[:=].*', re.IGNORECASE)


def _utc():
    return datetime.now(timezone.utc).isoformat().replace('+00:00', 'Z')


def _text(value, limit, field):
    if not isinstance(value, str) or len(value) > limit or not value.isprintable():
        raise ValueError('Invalid client event '+field+'.')
    # These fields describe browser failures, never raw request bodies or URLs.
    return SECRET.sub('[credential omitted]', URL.sub('[URL omitted]', value))


def _number(value, limit, field, nullable=False):
    if nullable and value is None:
        return
    if (isinstance(value, bool) or not isinstance(value, (int, float))
            or not 0 <= value <= limit or not math.isfinite(value)):
        raise ValueError('Invalid client event '+field+'.')


def validate_client_events(payload):
    """Accept only small, explicit diagnostic fields, with no arbitrary objects."""
    if (not isinstance(payload, dict) or set(payload) != {'client_id', 'events'}
            or not isinstance(payload['client_id'], str)
            or not CLIENT_ID.fullmatch(payload['client_id'])
            or not isinstance(payload['events'], list) or not 1 <= len(payload['events']) <= 6):
        raise ValueError('Expected a client ID and one to six client events.')
    events = []
    for raw in payload['events']:
        if not isinstance(raw, dict) or not {'event', 'at'} <= set(raw) or set(raw) - FIELDS:
            raise ValueError('Invalid client event fields.')
        event = dict(raw)
        for field, allowed in (('event', EVENTS), ('stage', STAGES), ('request', REQUESTS),
                               ('visibility', ('visible', 'hidden', 'prerender')),
                               ('transport', ('fetch', 'xhr', 'image'))):
            if field in event and (not isinstance(event[field], str) or event[field] not in allowed):
                raise ValueError('Invalid client event '+field+'.')
        for field in ('page_id', 'client_build', 'read_id'):
            if field in event and (not isinstance(event[field], str) or not READ_ID.fullmatch(event[field])):
                raise ValueError('Invalid client event '+field+'.')
        at = event['at']
        if not isinstance(at, str) or not ISO_TIME.fullmatch(at):
            raise ValueError('Invalid client event time.')
        try:
            datetime.fromisoformat(at.replace('Z', '+00:00'))
        except ValueError:
            raise ValueError('Invalid client event time.') from None
        if 'status' in event and event['status'] is not None:
            if type(event['status']) is not int or not 0 <= event['status'] <= 599:
                raise ValueError('Invalid client event status.')
        if 'online' in event and type(event['online']) is not bool:
            raise ValueError('Invalid client event online state.')
        if 'active_requests' in event:
            if type(event['active_requests']) is not int or not 0 <= event['active_requests'] <= 100:
                raise ValueError('Invalid client event active requests.')
        if 'duration_ms' in event:
            _number(event['duration_ms'], MAX_DURATION_MS, 'duration')
        for field in ('status_age_ms', 'preview_age_ms'):
            if field in event:
                _number(event[field], MAX_AGE_MS, field, nullable=True)
        for field, limit in (('name', 80), ('message', 200)):
            if field in event:
                event[field] = _text(event[field], limit, field)
        events.append(event)
    return payload['client_id'], events


class WebDiagnostics:
    def __init__(self, data_dir=None, *, clock=None):
        self.instance_id = secrets.token_hex(12)
        self._clock = clock or time.monotonic
        self._status_lock = threading.Lock()
        self._active = {}
        self._next_request = 0
        self._event_lock = threading.Lock()
        self._path = Path(data_dir)/'client-events.jsonl' if data_dir is not None else None
        self._read_lock = threading.Lock()
        self._reads = deque(maxlen=256)

    def record_read(self, read_id, path, client_address, code, size, elapsed, complete):
        if not READ_ID.fullmatch(read_id) or path not in ('/api/status', '/api/health', '/api/health.gif', '/simple'):
            return
        row = {'server_time': _utc(), 'read_id': read_id, 'path': path,
               'client_address': str(client_address)[:64], 'code': code, 'bytes': size,
               'milliseconds': round(max(0, elapsed)*1000, 1), 'write_completed': bool(complete)}
        with self._read_lock:
            self._reads.append(row)

    def read_diagnostics(self):
        with self._read_lock:
            rows = [dict(row) for row in self._reads]
        return {**self.health(), 'http_reads': rows, 'capacity': 256,
                'note': 'Bounded in-memory server writes, not confirmation that the browser received a response.'}

    def health(self):
        now = self._clock()
        # Never acquire a camera, collector, audio, model or filesystem lock.
        with self._status_lock:
            count = len(self._active)
            oldest = max((now-started for started in self._active.values()), default=0)
        return {'ok': True, 'instance_id': self.instance_id, 'time': _utc(),
                'status_requests_in_flight': count,
                'oldest_status_request_ms': round(max(0, oldest)*1000, 1)}

    @contextmanager
    def status_request(self):
        started = self._clock()
        with self._status_lock:
            self._next_request += 1
            identifier = self._next_request
            self._active[identifier] = started
        try:
            yield
        finally:
            elapsed = self._clock()-started
            with self._status_lock:
                self._active.pop(identifier, None)
            if elapsed > 1:
                LOG.warning('Slow status request: %.0f ms (instance %s)', elapsed*1000, self.instance_id)

    def sample(self, name, callback):
        started = self._clock()
        try:
            return callback()
        finally:
            elapsed = self._clock()-started
            if elapsed > .5:
                LOG.warning('Slow status component %s: %.0f ms (instance %s)',
                            name, elapsed*1000, self.instance_id)

    def record_events(self, payload, client_address, user_agent):
        client_id, events = validate_client_events(payload)
        if self._path is None:
            return  # Embedded/test servers may not have persistent storage.
        # HTTP headers are not copied into events. The bounded user agent and
        # peer address are the only request metadata retained.
        agent = ''.join(c for c in str(user_agent)[:200] if c.isprintable())
        agent = SECRET.sub('[credential omitted]', URL.sub('[URL omitted]', agent))
        records = [{'server_time': _utc(), 'instance_id': self.instance_id,
                    'client_id': client_id, 'client_address': str(client_address)[:64],
                    'user_agent': agent, **event} for event in events]
        data = b''.join((json.dumps(record, allow_nan=False, separators=(',', ':'))+'\n').encode('utf-8')
                        for record in records)
        try:
            with self._event_lock:
                self._path.parent.mkdir(parents=True, exist_ok=True)
                size = self._path.stat().st_size if self._path.exists() else 0
                if size+len(data) > MAX_LOG_BYTES:
                    self._path.replace(self._path.with_name(self._path.name+'.1'))
                with self._path.open('ab') as stream:
                    stream.write(data)
        except OSError:
            # Diagnostics must not prevent recovery when the data disk is full.
            LOG.warning('Could not store browser diagnostics', exc_info=True)
