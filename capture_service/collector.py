"""Bounded image collection with motion sampling and SQLite metadata."""
from datetime import datetime, timezone
from collections import deque
from io import BytesIO
import json
import logging
import math
import os
from pathlib import Path
import re
import secrets
import shutil
import sqlite3
import stat
import threading
import time

import numpy as np
from PIL import Image, ImageFilter
from orientation import OrientedCamera, validate_rotation

LOG = logging.getLogger(__name__)
DEFAULTS = {'mode': 'motion', 'interval_seconds': 5.0, 'motion_threshold': .02,
            'cooldown_seconds': 2.0, 'background_interval_seconds': 30.0,
            'max_storage_gb': 2.0, 'rotation_degrees': 0}
BOUNDS = {'interval_seconds': (1, 3600), 'motion_threshold': (.001, 1),
          'cooldown_seconds': (.5, 300), 'background_interval_seconds': (5, 3600),
          'max_storage_gb': (.1, 20)}
SAFE_FILENAME = re.compile(r'^\d{8}T\d{6}_\d{6}Z_[a-f0-9]{8}\.jpg$')
MIN_FREE_BYTES = 512*1024*1024
SNAPSHOT_RETENTION_SECONDS = 7*24*60*60
SNAPSHOT_PRUNE_INTERVAL = 60*60
SNAPSHOT_PRUNE_BATCH = 100


def utc(epoch=None):
    value = datetime.fromtimestamp(epoch, timezone.utc) if epoch is not None else datetime.now(timezone.utc)
    return value.isoformat(timespec='milliseconds').replace('+00:00', 'Z')


def validate_settings(changes, base=None):
    if not isinstance(changes, dict):
        raise ValueError('Settings must be a JSON object')
    unknown = set(changes)-set(DEFAULTS)
    if unknown:
        raise ValueError('Unknown settings: '+', '.join(sorted(unknown)))
    result = dict(DEFAULTS if base is None else base)
    for key, value in changes.items():
        if key == 'mode':
            if value not in ('motion', 'interval'):
                raise ValueError('Mode must be motion or interval')
            result[key] = value
        elif key == 'rotation_degrees':
            result[key] = validate_rotation(value)
        else:
            if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
                raise ValueError(key+' must be a finite number')
            lo, hi = BOUNDS[key]
            if not lo <= value <= hi:
                raise ValueError(f'{key} must be between {lo} and {hi}')
            result[key] = float(value)
    return result


class CaptureManager:
    def __init__(self, camera, data_dir):
        self.camera = camera
        self.data_dir = Path(data_dir).resolve()
        self.images_dir, self.thumbs_dir = self.data_dir/'images', self.data_dir/'thumbs'
        self.images_dir.mkdir(parents=True, exist_ok=True)
        self.thumbs_dir.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._events = deque(maxlen=64)
        self._event_sequence = 0
        self._stop_event = threading.Event()
        self._retention_marker = self.data_dir/'snapshot-retention.enabled'
        self._next_snapshot_prune = 0.0
        self._db = sqlite3.connect(self.data_dir/'capture.sqlite3', check_same_thread=False, timeout=10)
        self._db.row_factory = sqlite3.Row
        self._db.executescript('''
            PRAGMA journal_mode=WAL;
            PRAGMA synchronous=FULL;
            PRAGMA foreign_keys=ON;
            CREATE TABLE IF NOT EXISTS config (key TEXT PRIMARY KEY, value TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS sessions (
                id TEXT PRIMARY KEY, started_at TEXT NOT NULL, stopped_at TEXT);
            CREATE TABLE IF NOT EXISTS frames (
                id INTEGER PRIMARY KEY AUTOINCREMENT, filename TEXT NOT NULL UNIQUE,
                captured_at TEXT NOT NULL, reason TEXT NOT NULL, motion_score REAL,
                bytes INTEGER NOT NULL, total_bytes INTEGER NOT NULL,
                width INTEGER NOT NULL, height INTEGER NOT NULL,
                session_id TEXT NOT NULL REFERENCES sessions(id));
            CREATE INDEX IF NOT EXISTS frames_session_id ON frames(session_id, id);
            CREATE TABLE IF NOT EXISTS expired_snapshots (filename TEXT PRIMARY KEY);
        ''')
        if 'rotation_degrees' not in {row['name'] for row in self._db.execute('PRAGMA table_info(frames)')}:
            self._db.execute('ALTER TABLE frames ADD COLUMN rotation_degrees INTEGER NOT NULL DEFAULT 0')
            self._db.commit()
        self._settings = validate_settings(self._config_get('settings', {}))
        self.camera = OrientedCamera(camera, self._settings['rotation_degrees'])
        self._settings_generation = 0
        self._running = self._config_get('desired_running', False) is True
        self._session_id = self._config_get('session_id', None)
        self._error, self._last_motion_score = self._config_get('capture_error', None), None
        self._last_processed, self._last_saved_epoch = 0.0, 0.0
        self._previous = None
        last = self._db.execute('SELECT captured_at FROM frames ORDER BY id DESC LIMIT 1').fetchone()
        self._last_saved_at = last['captured_at'] if last else None
        self._total_images = int(self._db.execute('SELECT COUNT(*) FROM frames').fetchone()[0])
        # Count real files too: an interrupted final write must not evade the cap.
        self._used_bytes = sum(p.stat().st_size for directory in (self.images_dir, self.thumbs_dir)
                               for p in directory.iterdir() if p.is_file())
        if self._running:
            session = self._db.execute('SELECT id FROM sessions WHERE id=? AND stopped_at IS NULL',
                                       (self._session_id,)).fetchone()
            if not session:
                self._session_id = self._new_session()
                self._config_set('session_id', self._session_id)
                self._db.commit()
        self._thread = threading.Thread(target=self._run, name='image-collector', daemon=True)
        self._thread.start()

    def _config_get(self, key, default):
        row = self._db.execute('SELECT value FROM config WHERE key=?', (key,)).fetchone()
        return json.loads(row['value']) if row else default

    def _config_set(self, key, value):
        self._db.execute('INSERT INTO config(key,value) VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value',
                         (key, json.dumps(value)))

    def _new_session(self):
        identifier = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')+'_'+secrets.token_hex(4)
        self._db.execute('INSERT INTO sessions(id,started_at) VALUES(?,?)', (identifier, utc()))
        return identifier

    def _event(self, kind, **values):
        # Internal, bounded bookkeeping only. Never call audio or external
        # observers while the collector owns its database lock.
        self._event_sequence += 1
        self._events.append({'kind': kind, 'sequence': self._event_sequence,
                             'at': time.monotonic(), **values})

    def drain_events(self):
        with self._lock:
            result = list(self._events)
            self._events.clear()
            return result

    def announcement_snapshot(self):
        # Pair events and state atomically so a fast Start/Stop cannot be
        # observed in one poll and then announced a second time in the next.
        with self._lock:
            return self.status(), self.drain_events()

    def start(self, settings=None):
        with self._lock:
            was_running = self._running
            previous_settings = self._settings
            if settings is not None:
                updated = validate_settings(settings, self._settings)
                self._settings = updated
                self._config_set('settings', updated)
            if not self._running:
                self._session_id = self._new_session()
                self._config_set('session_id', self._session_id)
            self._running, self._error = True, None
            if not was_running:
                self._previous = None
                self._last_processed, self._last_saved_epoch = 0.0, 0.0
            self._config_set('desired_running', True)
            self._config_set('capture_error', None)
            self._db.commit()
            if self._settings != previous_settings:
                self._apply_orientation_locked()
            if not was_running:
                self._event('collection_started')
        return self.status()

    def stop(self):
        with self._lock:
            was_running = self._running
            self._running = False
            self._config_set('desired_running', False)
            if self._session_id:
                self._db.execute('UPDATE sessions SET stopped_at=COALESCE(stopped_at,?) WHERE id=?',
                                 (utc(), self._session_id))
            self._db.commit()
            if was_running:
                self._event('collection_stopped')
        return self.status()

    def update_settings(self, settings):
        with self._lock:
            self._settings = validate_settings(settings, self._settings)
            self._config_set('settings', self._settings)
            self._db.commit()
            self._apply_orientation_locked()
        return self.status()

    def _apply_orientation_locked(self):
        self.camera.set_rotation(self._settings['rotation_degrees'])
        self._settings_generation += 1
        self._previous = None
        self._last_processed = 0.0

    def close(self):
        # Preserve desired_running: a normal service restart resumes only if
        # collection was previously requested. A manual Stop persists paused.
        self._stop_event.set()
        self._thread.join(timeout=10)
        if not self._thread.is_alive():
            with self._lock:
                self._db.close()
        else:
            LOG.error('Collector is still finishing a disk operation during shutdown')

    def _pause_error(self, message):
        with self._lock:
            changed = self._running or self._error != message
            self._running, self._error = False, message
            try:
                self._config_set('desired_running', False)
                self._config_set('capture_error', message)
                if self._session_id:
                    self._db.execute('UPDATE sessions SET stopped_at=COALESCE(stopped_at,?) WHERE id=?',
                                     (utc(), self._session_id))
                self._db.commit()
            except sqlite3.Error:
                LOG.exception('Unable to persist paused state')
            if changed:
                self._event('collection_error', error=message)

    def status(self):
        with self._lock:
            free_bytes = shutil.disk_usage(self.data_dir).free
            session_count = self._db.execute('SELECT COUNT(*) FROM frames WHERE session_id=?',
                                             (self._session_id,)).fetchone()[0] if self._session_id else 0
            return {'capture': {'running': self._running, 'error': self._error,
                    'mode': self._settings['mode'], 'interval_seconds': self._settings['interval_seconds'],
                    'motion_threshold': self._settings['motion_threshold'],
                    'cooldown_seconds': self._settings['cooldown_seconds'],
                    'background_interval_seconds': self._settings['background_interval_seconds'],
                    'last_saved_at': self._last_saved_at, 'total_images': self._total_images,
                    'session_id': self._session_id, 'session_images': session_count,
                    'last_motion_score': self._last_motion_score},
                    'storage': {'used_bytes': self._used_bytes,
                        'max_bytes': int(self._settings['max_storage_gb']*1024**3),
                        'free_bytes': free_bytes, 'reserve_bytes': MIN_FREE_BYTES},
                    'settings': dict(self._settings)}

    def _public_row(self, row):
        result = {key: row[key] for key in ('id', 'filename', 'captured_at', 'reason',
                   'motion_score', 'bytes', 'width', 'height', 'session_id', 'rotation_degrees')}
        result['source_width'], result['source_height'] = ((row['height'], row['width'])
            if row['rotation_degrees'] in (90, 270) else (row['width'], row['height']))
        result.update(url='/media/'+row['filename'], thumbnail_url='/thumbs/'+row['filename'])
        return result

    def list_frames(self, limit=48, offset=0, session_id=None):
        if isinstance(limit, bool) or isinstance(offset, bool) or not isinstance(limit, int) or not isinstance(offset, int):
            raise ValueError('limit and offset must be integers')
        if not 1 <= limit <= 200 or not 0 <= offset <= 10_000_000:
            raise ValueError('Invalid frame pagination')
        where, values = (' WHERE session_id=?', [session_id]) if session_id else ('', [])
        with self._lock:
            total = self._db.execute('SELECT COUNT(*) FROM frames'+where, values).fetchone()[0]
            rows = self._db.execute('SELECT * FROM frames'+where+' ORDER BY id DESC LIMIT ? OFFSET ?',
                                    values+[limit, offset]).fetchall()
            return {'items': [self._public_row(row) for row in rows], 'total': total}

    def list_sessions(self):
        with self._lock:
            rows = self._db.execute('''SELECT s.id,s.started_at,s.stopped_at,COUNT(f.id) AS total_images
                FROM sessions s LEFT JOIN frames f ON f.session_id=s.id
                GROUP BY s.id ORDER BY s.started_at DESC LIMIT 200''').fetchall()
            return [dict(row) for row in rows]

    def resolve_frame(self, filename, thumbnail=False):
        if not isinstance(filename, str) or not SAFE_FILENAME.fullmatch(filename):
            return None
        with self._lock:
            row = self._db.execute('SELECT id FROM frames WHERE filename=?', (filename,)).fetchone()
        if not row:
            return None
        directory = self.thumbs_dir if thumbnail else self.images_dir
        path = directory/filename
        return path if path.is_file() and path.resolve().parent == directory.resolve() else None

    def export_rows(self, session_id=None):
        where, values = (' WHERE session_id=?', [session_id]) if session_id else ('', [])
        with self._lock:
            rows = self._db.execute('SELECT * FROM frames'+where+' ORDER BY id', values).fetchall()
            return [self._public_row(row) for row in rows]

    def snapshot(self):
        with self._lock:
            jpeg, captured_at = self.camera.latest()
            if not jpeg or not captured_at or time.time()-captured_at > 5:
                raise ValueError('No fresh camera frame is available')
            session_id = self._session_id if self._running else self._new_session()
            if not self._running:
                self._db.execute('UPDATE sessions SET stopped_at=? WHERE id=?', (utc(), session_id))
                self._db.commit()
            try:
                return self._save(jpeg, captured_at, 'manual', None, session_id)
            except Exception as exc:
                self._pause_error(str(exc) or type(exc).__name__)
                raise

    def _atomic_write(self, path, data):
        temporary = path.with_name('.tmp-'+secrets.token_hex(12))
        try:
            with temporary.open('xb') as stream:
                stream.write(data)
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(temporary, path)
            # Commit the directory entry before the database references it.
            # O_DIRECTORY is Linux-only; synthetic Windows tests skip this step.
            self._sync_directory(path.parent)
        finally:
            temporary.unlink(missing_ok=True)

    @staticmethod
    def _sync_directory(directory):
        if hasattr(os, 'O_DIRECTORY'):
            directory_fd = os.open(directory, os.O_RDONLY | os.O_DIRECTORY)
            try:
                os.fsync(directory_fd)
            finally:
                os.close(directory_fd)

    def _prune_expired_snapshots(self, cutoff):
        with self._lock:
            for directory in (self.images_dir, self.thumbs_dir):
                if directory.resolve() != directory or not directory.is_dir():
                    raise OSError(f'Unexpected archive directory: {directory}')
            pending = self._db.execute('SELECT filename FROM expired_snapshots').fetchall()
            rows = self._db.execute('''SELECT id, filename FROM frames
                WHERE reason='manual' AND julianday(captured_at)<julianday(?)
                ORDER BY id LIMIT ?''', (cutoff, SNAPSHOT_PRUNE_BATCH)).fetchall() if not pending else []
            if any(not SAFE_FILENAME.fullmatch(row['filename']) for row in rows):
                raise ValueError('Unexpected expired snapshot filename')
            if rows:
                # Remove gallery entries and record pending file deletions atomically.
                # A restart resumes pending deletions before discarding their names.
                pending = [(row['filename'],) for row in rows]
                with self._db:
                    self._db.executemany('INSERT INTO expired_snapshots VALUES(?)', pending)
                    self._db.executemany('DELETE FROM frames WHERE id=?',
                                         [(row['id'],) for row in rows])
                self._total_images -= len(rows)
                last = self._db.execute('SELECT captured_at FROM frames ORDER BY id DESC LIMIT 1').fetchone()
                self._last_saved_at = last['captured_at'] if last else None
            if pending:
                for directory in (self.images_dir, self.thumbs_dir):
                    for (filename,) in pending:
                        if not SAFE_FILENAME.fullmatch(filename):
                            raise ValueError('Unexpected pending snapshot filename')
                        path = directory/filename
                        try:
                            info = path.lstat()
                        except FileNotFoundError:
                            continue
                        if not stat.S_ISREG(info.st_mode):
                            raise OSError(f'Unexpected snapshot file type: {path}')
                        path.unlink()
                        self._used_bytes -= info.st_size
                    self._sync_directory(directory)
                with self._db:
                    self._db.executemany('DELETE FROM expired_snapshots WHERE filename=?', pending)
                LOG.info('Expired %d saved snapshots', len(pending))
            return len(rows) == SNAPSHOT_PRUNE_BATCH or bool(pending and not rows)

    def _maintain_snapshot_retention(self):
        now = time.monotonic()
        if now < self._next_snapshot_prune:
            return
        self._next_snapshot_prune = now+SNAPSHOT_PRUNE_INTERVAL
        try:
            if not self._retention_marker.is_file():
                self._next_snapshot_prune = now+5
                return
            if self._prune_expired_snapshots(utc(time.time()-SNAPSHOT_RETENTION_SECONDS)):
                self._next_snapshot_prune = now+1
        except (OSError, ValueError, sqlite3.Error):
            LOG.exception('Saved snapshot cleanup failed; will retry')

    def _save(self, jpeg, captured_at, reason, motion_score, session_id):
        with Image.open(BytesIO(jpeg)) as image:
            if image.format != 'JPEG':
                raise ValueError('Camera frame is not JPEG')
            image.load()
            width, height = image.size
            image.thumbnail((320, 320))
            output = BytesIO()
            image.convert('RGB').save(output, format='JPEG', quality=75)
            thumb = output.getvalue()
        required = len(jpeg)+len(thumb)
        if self._used_bytes+required > int(self._settings['max_storage_gb']*1024**3):
            raise RuntimeError('Storage limit reached. Collection paused; existing images are preserved.')
        if shutil.disk_usage(self.data_dir).free-required < MIN_FREE_BYTES:
            raise RuntimeError('Less than 512 MB disk reserve remains. Collection paused; existing images are preserved.')
        stamp = datetime.fromtimestamp(captured_at, timezone.utc)
        filename = stamp.strftime('%Y%m%dT%H%M%S_%fZ')+'_'+secrets.token_hex(4)+'.jpg'
        original, thumbnail = self.images_dir/filename, self.thumbs_dir/filename
        try:
            self._atomic_write(original, jpeg)
            self._atomic_write(thumbnail, thumb)
            cursor = self._db.execute('''INSERT INTO frames(filename,captured_at,reason,motion_score,
                bytes,total_bytes,width,height,session_id,rotation_degrees) VALUES(?,?,?,?,?,?,?,?,?,?)''',
                (filename, utc(captured_at), reason, motion_score, len(jpeg), required,
                 width, height, session_id, self._settings['rotation_degrees']))
            self._db.commit()
        except Exception:
            self._db.rollback()
            original.unlink(missing_ok=True)
            thumbnail.unlink(missing_ok=True)
            raise
        self._total_images += 1
        self._used_bytes += required
        self._last_saved_epoch = time.monotonic()
        self._last_saved_at = utc(captured_at)
        if reason == 'motion':
            self._event('motion_saved', captured_at=captured_at)
        row = self._db.execute('SELECT * FROM frames WHERE id=?', (cursor.lastrowid,)).fetchone()
        return self._public_row(row)

    def _run(self):
        while not self._stop_event.wait(.1):
            self._maintain_snapshot_retention()
            with self._lock:
                if not self._running:
                    continue
                generation = self._settings_generation
            jpeg, captured_at = self.camera.latest()
            if not jpeg or not captured_at or captured_at <= self._last_processed or time.time()-captured_at > 5:
                continue
            try:
                current = self._motion_frame(jpeg)
                with self._lock:
                    if not self._running or generation != self._settings_generation:
                        continue
                    self._last_processed = captured_at
                    if self._previous is not None and self._previous.shape != current.shape:
                        self._previous = None
                    score = float(np.count_nonzero(np.abs(current-self._previous) >= 20)/current.size) if self._previous is not None else 0.0
                    baseline = self._previous is None
                    self._previous, self._last_motion_score = current, score
                    elapsed = time.monotonic()-self._last_saved_epoch
                    reason = None
                    if baseline:
                        reason = 'baseline'
                    elif self._settings['mode'] == 'interval' and elapsed >= self._settings['interval_seconds']:
                        reason = 'interval'
                    elif self._settings['mode'] == 'motion':
                        if score >= self._settings['motion_threshold'] and elapsed >= self._settings['cooldown_seconds']:
                            reason = 'motion'
                        elif elapsed >= self._settings['background_interval_seconds']:
                            reason = 'background'
                    if reason:
                        self._save(jpeg, captured_at, reason, score, self._session_id)
                    if self._settings['mode'] == 'motion':
                        self._event('motion_sample', score=score,
                                    threshold=self._settings['motion_threshold'],
                                    captured_at=captured_at)
                    self._error = None
            except Exception as exc:
                LOG.exception('Collection paused')
                self._pause_error(str(exc) or type(exc).__name__)

    @staticmethod
    def _motion_frame(jpeg):
        with Image.open(BytesIO(jpeg)) as image:
            analysis_size = (90, 160) if image.height > image.width else (160, 90)
            image = image.convert('L').resize(analysis_size).filter(ImageFilter.GaussianBlur(1))
            return np.asarray(image, dtype=np.int16)
