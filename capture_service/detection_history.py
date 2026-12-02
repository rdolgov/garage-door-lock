"""A local rolling archive of exact JPEGs and the status observed with them.

Only the background worker writes SQLite. The budget counts UTF-8 status and
JPEG payload bytes. SQLite also needs pages for row/index metadata and unused
space. A separate page limit bounds the main database, and a rollback journal
may temporarily hold one transaction's changed pages. Idle maintenance
reclaims free pages in small increments. Readers open short, read-only queries.
"""
from collections import deque
from contextlib import closing
from dataclasses import dataclass
import hashlib
import json
import math
import os
from pathlib import Path
import shutil
import sqlite3
import threading
import time


DEFAULT_RETENTION = 3 * 60 * 60
DEFAULT_MAX_BYTES = 128 * 1024 * 1024
DEFAULT_MIN_FREE_BYTES = 128 * 1024 * 1024
MAX_PAGE_SIZE = 200
MAX_STATUS_BYTES = 32 * 1024
MAX_JPEG_BYTES = 2 * 1024 * 1024
_STOP = object()


def _positive_int(value, name, maximum=2**63 - 1):
    if type(value) is not int or not 1 <= value <= maximum:
        raise ValueError(f'{name} must be an integer between 1 and {maximum}.')
    return value


def _timestamp(value):
    if type(value) not in (int, float) or not math.isfinite(value):
        raise ValueError('Timestamps must be finite Unix seconds.')
    return float(value)


class DetectionHistoryReader:
    """Read the local history without creating or modifying its database."""

    def __init__(self, path, *, retention_seconds=DEFAULT_RETENTION, clock=None):
        if _timestamp(retention_seconds) <= 0:
            raise ValueError('retention_seconds must be positive.')
        self.path = Path(path).absolute()
        self.retention_seconds = retention_seconds
        self._clock = clock or time.time
        self._reader_uri = self.path.as_uri() + '?mode=ro'

    @staticmethod
    def _metadata(row):
        entry_id, observed_at, captured_at, image_sha256, status = row[:5]
        return {
            'id': entry_id,
            'observed_at': observed_at,
            'captured_at': captured_at,
            'has_image': image_sha256 is not None,
            'image_sha256': image_sha256,
            'status': json.loads(status),
        }

    def _query(self, sql, arguments):
        if not self.path.exists():
            return []
        try:
            with closing(sqlite3.connect(self._reader_uri, uri=True, timeout=.5)) as connection:
                return connection.execute(sql, arguments).fetchall()
        except sqlite3.OperationalError as exc:
            # A reader can arrive before the worker creates the database or schema.
            if not self.path.exists() or str(exc) == 'no such table: history':
                return []
            raise

    def entries(self, *, limit=100, before_id=None):
        """Return newest metadata first, excluding the optional cursor ID."""
        limit = _positive_int(limit, 'limit', MAX_PAGE_SIZE)
        conditions = 'observed_at >= ?'
        arguments = [self._clock() - self.retention_seconds]
        if before_id is not None:
            conditions += ' AND id < ?'
            arguments.append(_positive_int(before_id, 'before_id'))
        rows = self._query(
            'SELECT id, observed_at, captured_at, image_sha256, status_json '
            f'FROM history WHERE {conditions} ORDER BY id DESC LIMIT ?',
            (*arguments, limit),
        )
        return [self._metadata(row) for row in rows]

    def record(self, entry_id):
        """Return (metadata, exact JPEG or None), or None for a missing ID."""
        entry_id = _positive_int(entry_id, 'entry_id')
        rows = self._query(
            'SELECT id, observed_at, captured_at, image_sha256, status_json, jpeg '
            'FROM history WHERE id = ? AND observed_at >= ?',
            (entry_id, self._clock() - self.retention_seconds),
        )
        return (self._metadata(rows[0]), rows[0][5]) if rows else None


@dataclass(frozen=True)
class _Pending:
    observed_at: float
    captured_at: float | None
    status_json: bytes
    jpeg: bytes | None

    @property
    def size(self):
        return len(self.status_json) + (len(self.jpeg) if self.jpeg is not None else 0)


class DetectionHistory(DetectionHistoryReader):
    """Keep one writer per database. Queue admission never waits for disk."""

    def __init__(self, path, *, retention_seconds=DEFAULT_RETENTION,
                 max_bytes=DEFAULT_MAX_BYTES, max_entries=16384, queue_capacity=8,
                 min_free_bytes=DEFAULT_MIN_FREE_BYTES, cleanup_interval=30.0, clock=None):
        super().__init__(path, retention_seconds=retention_seconds, clock=clock)
        self.max_bytes = _positive_int(max_bytes, 'max_bytes')
        self.max_entries = _positive_int(max_entries, 'max_entries')
        self.queue_capacity = _positive_int(queue_capacity, 'queue_capacity')
        if type(min_free_bytes) is not int or min_free_bytes < 0:
            raise ValueError('min_free_bytes must be a nonnegative integer.')
        if _timestamp(cleanup_interval) <= 0:
            raise ValueError('cleanup_interval must be positive.')
        self._min_free_bytes = min_free_bytes
        self._cleanup_interval = cleanup_interval
        self._condition = threading.Condition()
        self._queue = deque()
        self._closing = False
        self._stats = dict(ready=False, last_error=None, write_errors=0, low_space_drops=0,
                           accepted=0, written=0, dropped=0, expired=0, evicted=0,
                           stored_rows=0, stored_bytes=0, last_written_at=None)
        self._thread = threading.Thread(target=self._run, name='detection-history', daemon=True)
        self._thread.start()

    def offer(self, jpeg, status, *, captured_at=None):
        """Queue an immutable pair without disk I/O, or return False if dropped."""
        try:
            if jpeg is not None and (type(jpeg) is not bytes or not 0 < len(jpeg) <= MAX_JPEG_BYTES):
                raise ValueError('Expected a nonempty JPEG of at most 2 MiB.')
            observed_at = _timestamp(self._clock())
            captured_at = None if captured_at is None else _timestamp(captured_at)
            if jpeg is None:
                captured_at = None
            payload = json.dumps(dict(status), separators=(',', ':'), allow_nan=False).encode('utf-8')
            if len(payload) > MAX_STATUS_BYTES:
                raise ValueError('History status exceeds its per-record budget.')
            pending = _Pending(observed_at, captured_at, payload, jpeg)
        except (OverflowError, RecursionError, TypeError, ValueError):
            with self._condition:
                self._stats['dropped'] += 1
            return False
        with self._condition:
            if self._closing or pending.size > self.max_bytes or len(self._queue) >= self.queue_capacity:
                self._stats['dropped'] += 1
                return False
            self._queue.append(pending)
            self._stats['accepted'] += 1
            self._condition.notify()
        return True

    def health(self):
        """Return a snapshot of worker statistics without touching SQLite."""
        with self._condition:
            return {
                **self._stats,
                'queued': len(self._queue),
                'writer_alive': self._thread.is_alive(),
                'closing': self._closing,
            }

    def close(self, timeout=5.0):
        """Stop accepting entries and give the writer bounded time to finish."""
        with self._condition:
            self._closing = True
            self._condition.notify_all()
        self._thread.join(timeout)
        return not self._thread.is_alive()

    def _next(self):
        with self._condition:
            self._condition.wait_for(lambda: self._queue or self._closing, self._cleanup_interval)
            if self._queue:
                return self._queue.popleft()
            return _STOP if self._closing else None

    def _connect(self):
        self.path.parent.mkdir(parents=True, mode=0o700, exist_ok=True)
        try:
            descriptor = os.open(self.path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        except FileExistsError:
            pass
        else:
            os.close(descriptor)
        if self.path.is_symlink() or not self.path.is_file():
            raise OSError('Expected a local regular file for detection history.')
        if os.name == 'posix':
            self.path.chmod(0o600)
        connection = sqlite3.connect(self.path, timeout=.5)
        try:
            connection.execute('PRAGMA journal_mode=TRUNCATE')
            connection.execute('PRAGMA synchronous=FULL')
            connection.execute('PRAGMA secure_delete=ON')
            connection.execute('PRAGMA auto_vacuum=INCREMENTAL')
            page_size, = connection.execute('PRAGMA page_size').fetchone()
            overhead = max(self.max_bytes // 4, 4 * 1024 * 1024) + self.max_entries * 128
            physical_budget = self.max_bytes + overhead + MAX_JPEG_BYTES + MAX_STATUS_BYTES
            connection.execute(f'PRAGMA max_page_count={min(physical_budget // page_size, 4294967294)}')
            connection.executescript(
                'CREATE TABLE IF NOT EXISTS history ('
                'id INTEGER PRIMARY KEY AUTOINCREMENT, observed_at REAL NOT NULL,'
                'captured_at REAL, image_sha256 TEXT, status_json BLOB NOT NULL,'
                'jpeg BLOB, size INTEGER NOT NULL);'
                'CREATE INDEX IF NOT EXISTS history_observed ON history(observed_at, id);'
            )
        except BaseException:
            connection.close()
            raise
        return connection

    def _connect_and_run(self):
        with closing(self._connect()) as connection:
            rows, stored_bytes = connection.execute(
                'SELECT count(*), coalesce(sum(size), 0) FROM history'
            ).fetchone()
            pending = None
            while True:
                try:
                    rows, stored_bytes = self._update(connection, pending, rows, stored_bytes)
                except (OSError, sqlite3.Error):
                    if pending is not None:
                        with self._condition:
                            self._stats['dropped'] += 1
                    raise
                pending = self._next()
                if pending is _STOP:
                    return

    def _run(self):
        try:
            while True:
                try:
                    self._connect_and_run()
                    return
                except (OSError, sqlite3.Error) as exc:
                    with self._condition:
                        self._stats['ready'] = False
                        self._stats['write_errors'] += 1
                        self._stats['last_error'] = str(exc)[:256]
                        if self._condition.wait_for(lambda: self._closing, min(5, self._cleanup_interval)):
                            return
        finally:
            with self._condition:
                self._stats['ready'] = False
                self._stats['dropped'] += len(self._queue)
                self._queue.clear()

    def _update(self, connection, pending, rows, stored_bytes):
        now = self._clock()
        cutoff = now - self.retention_seconds
        incoming_expired = pending is not None and pending.observed_at < cutoff
        can_write = pending is not None and not incoming_expired
        low_space = (shutil.disk_usage(self.path.parent).free
                     < self._min_free_bytes + (pending.size if can_write else 0))
        keep = can_write and not low_space
        dropped_for_space = can_write and low_space
        digest = hashlib.sha256(pending.jpeg).hexdigest() if keep and pending.jpeg is not None else None
        with connection:
            connection.execute('BEGIN IMMEDIATE')
            expired, expired_bytes = connection.execute(
                'SELECT count(*), coalesce(sum(size), 0) FROM history WHERE observed_at < ?', (cutoff,)
            ).fetchone()
            if expired:
                connection.execute('DELETE FROM history WHERE observed_at < ?', (cutoff,))
                rows -= expired
                stored_bytes -= expired_bytes
            next_rows = rows + int(keep)
            next_bytes = stored_bytes + (pending.size if keep else 0)
            evicted = 0
            while next_rows > self.max_entries or next_bytes > self.max_bytes:
                entry_id, size = connection.execute(
                    'SELECT id, size FROM history ORDER BY observed_at, id LIMIT 1'
                ).fetchone()
                connection.execute('DELETE FROM history WHERE id = ?', (entry_id,))
                next_rows -= 1
                next_bytes -= size
                evicted += 1
            if keep:
                connection.execute(
                    'INSERT INTO history (observed_at, captured_at, image_sha256, status_json, jpeg, size) '
                    'VALUES (?, ?, ?, ?, ?, ?)',
                    (pending.observed_at, pending.captured_at, digest,
                     pending.status_json, pending.jpeg, pending.size),
                )
        with self._condition:
            self._stats['ready'] = True
            self._stats['last_error'] = 'Free disk space is below the history reserve.' if low_space else None
            self._stats['stored_rows'] = next_rows
            self._stats['stored_bytes'] = next_bytes
            self._stats['expired'] += expired + int(incoming_expired)
            self._stats['evicted'] += evicted
            self._stats['low_space_drops'] += int(dropped_for_space)
            self._stats['dropped'] += int(dropped_for_space or incoming_expired)
            if keep:
                self._stats['written'] += 1
                self._stats['last_written_at'] = now
        if pending is None:
            # Keep reuse cheap while returning unused pages after a quiet period.
            free_pages, = connection.execute('PRAGMA freelist_count').fetchone()
            if free_pages > 256:
                connection.execute('PRAGMA incremental_vacuum(128)').fetchall()
        return next_rows, next_bytes
