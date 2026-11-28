"""Opt-in, desktop-only second opinions on content-addressed garage photos."""
from contextlib import closing
from datetime import datetime
import hashlib
import json
import logging
import re
import sqlite3
import threading
from zoneinfo import ZoneInfo

from .catalog import ID_PATTERN, utc

LOG = logging.getLogger(__name__)
OPEN_STATES = ('open_clear', 'open_blocked')
MAX_PENDING = 12


def pacific_day():
    return datetime.now(ZoneInfo('America/Los_Angeles')).date().isoformat()


def observations(catalog):
    """Read original Pi observations. Human labels and later model predictions are independent."""
    db_uri = (catalog.data_dir / 'catalog.sqlite3').as_uri() + '?mode=ro'
    with closing(sqlite3.connect(db_uri, uri=True)) as db:
        registered = dict(db.execute('SELECT id,captured_at FROM images'))
    result, ambiguous = {}, set()
    for manifest in sorted((catalog.project_root / 'data/recordings').glob('*/manifest.json')):
        try:
            items = json.loads(manifest.read_text(encoding='utf-8-sig'))
        except (OSError, UnicodeError, ValueError):
            LOG.warning('Skipped an unreadable recording manifest.')
            continue
        if isinstance(items, dict):
            items = items.get('items')
        if not isinstance(items, list):
            continue
        for row in items:
            if not isinstance(row, dict) or not isinstance(row.get('capture_context'), dict):
                continue
            context = row['capture_context']
            image_id = row.get('image_sha256')
            sources = {s for s in (context.get('source'), row.get('collection_source')) if isinstance(s, str)}
            if sources != {'auto_open'} or not isinstance(image_id, str) or image_id not in registered:
                continue
            if any(k in context and context[k] != row.get(k) for k in ('image_sha256', 'filename')):
                continue
            state, event = context.get('observed_state'), context.get('event_id')
            if state not in OPEN_STATES or not isinstance(event, str) or not re.fullmatch(r'[A-Za-z0-9_-]{1,160}', event):
                continue
            timestamp = registered[image_id] or row.get('captured_at')
            item = dict(id=image_id, captured_at=timestamp if isinstance(timestamp, str) else None,
                        event_id=event, reported_state=state)
            if image_id in result and result[image_id] != item:
                ambiguous.add(image_id)
            result[image_id] = item
    return {k: v for k, v in result.items() if k not in ambiguous}


def event_state(item):
    return item['event_id'], item['reported_state']


def recent_events(items):
    unique = {}
    for row in sorted(items, key=lambda item: (item['captured_at'] or '', item['id']), reverse=True):
        unique.setdefault(event_state(row), row)
    return unique


class SpotChecks:
    def __init__(self, catalog, *, reviewer=None, models=None, available=None):
        from . import vision_opinions
        self.catalog = catalog
        self.models = tuple(models or vision_opinions.REVIEW_MODELS)
        if len(set(self.models)) != 2 or len(self.models) != 2:
            raise ValueError('Two distinct spot-check models are required.')
        self._reviewer = reviewer or vision_opinions.review_image
        self._available = available or vision_opinions.review_available
        self._lock = threading.RLock()
        self._worker = None
        self._closing = False
        self._observations = observations(catalog)
        # A second process can read status but cannot recover jobs owned by a live worker.
        self._lease = sqlite3.connect(catalog.data_dir / 'spot-check-worker.sqlite3',
                                      timeout=0, check_same_thread=False)
        self._owner = False
        self._db = sqlite3.connect(catalog.data_dir / 'spot-checks.sqlite3', check_same_thread=False)
        self._db.row_factory = sqlite3.Row
        self._db.executescript("""
            PRAGMA journal_mode=WAL;
            CREATE TABLE IF NOT EXISTS checks(
                id TEXT PRIMARY KEY, captured_at TEXT, event_id TEXT, reported_state TEXT,
                status TEXT NOT NULL, verdict TEXT, opinions TEXT NOT NULL DEFAULT '[]',
                error TEXT, dismissed INTEGER NOT NULL DEFAULT 0, source TEXT NOT NULL,
                local_day TEXT NOT NULL, updated_at TEXT NOT NULL, import_consent INTEGER NOT NULL);
            CREATE TABLE IF NOT EXISTS seen(event_id TEXT, state TEXT, PRIMARY KEY(event_id,state));
            CREATE TABLE IF NOT EXISTS preferences(key TEXT PRIMARY KEY,value INTEGER NOT NULL);
            """)
        self._take_lease()

    def _take_lease(self):
        if not self._owner:
            try:
                self._lease.execute('BEGIN IMMEDIATE')
            except sqlite3.OperationalError as exc:
                if 'locked' not in str(exc).lower():
                    raise
                return False
            self._owner = True
            with self._db:
                self._db.execute("""UPDATE checks SET status='failed',error=?,updated_at=?
                    WHERE status IN ('running','queued')""", ('Review was interrupted. Retry to finish.', utc()))
        return True

    def _write_access(self):
        if self._closing or not self._take_lease():
            raise ValueError('Another review server is running or the server is closing. Retry shortly.')

    def _enabled(self):
        row = self._db.execute("SELECT value FROM preferences WHERE key='sample_on_import'").fetchone()
        return bool(row and row[0])

    @staticmethod
    def _public(row):
        item = dict(row)
        item.pop('local_day')
        item.pop('import_consent')
        item['dismissed'] = bool(item['dismissed'])
        item['opinions'] = json.loads(item['opinions'])
        return item

    def _find(self, image_id):
        row = self._db.execute('SELECT * FROM checks WHERE id=?', (image_id,)).fetchone()
        return self._public(row) if row else None

    def _checked_groups(self, checks):
        groups = set()
        for item in checks:
            groups.add(event_state(item))
            # A manual check can predate discovery of its Pi capture receipt.
            observation = self._observations.get(item['id'])
            if observation:
                groups.add(event_state(observation))
        return groups

    def status(self):
        with self._lock:
            history = [self._public(row) for row in self._db.execute(
                'SELECT * FROM checks ORDER BY updated_at DESC,id DESC')]
            checked = self._checked_groups(history)
            by_state = {state: [] for state in OPEN_STATES}
            for group, item in recent_events(self._observations.values()).items():
                bucket = by_state[item['reported_state']]
                if group not in checked and len(bucket) < 6:
                    bucket.append(item.copy())
            return dict(models=list(self.models), available=bool(self._available()), sample_on_import=self._enabled(),
                        candidates=[row for bucket in by_state.values() for row in bucket], checks=history)

    def _enqueue(self, item, source):
        count = self._db.execute("SELECT count(*) FROM checks WHERE status IN ('queued','running')").fetchone()[0]
        if count >= MAX_PENDING:
            raise ValueError('The spot-check queue is full. Wait for a current review to finish.')
        self._db.execute("""INSERT INTO checks(id,captured_at,event_id,reported_state,status,source,local_day,updated_at,import_consent)
            VALUES(?,?,?,?,'queued',?,?,?,?) ON CONFLICT(id) DO UPDATE SET
                status='queued',error=NULL,dismissed=0,updated_at=excluded.updated_at,import_consent=excluded.import_consent""",
            (item['id'], item['captured_at'], item['event_id'], item['reported_state'], source,
             pacific_day(), utc(), source == 'import'))
        return self._find(item['id'])

    def request(self, image_id):
        if not isinstance(image_id, str) or not ID_PATTERN.fullmatch(image_id):
            raise ValueError('Select a registered catalog photo.')
        with self._lock:
            if self.catalog.media_path(image_id) is None:
                raise KeyError('Image not found.')
            existing = self._find(image_id)
            if existing and existing['status'] != 'failed':
                return existing
            self._write_access()
            if not self._available():
                raise ValueError('OpenAI image review is unavailable. Configure desktop access before sending a photo.')
            item = self._observations.get(image_id)
            if item is None:
                item = dict(id=image_id, captured_at=self.catalog.get_image(image_id, detail=False)['captured_at'],
                            reported_state=None, event_id=None)
            with self._db:
                check = self._enqueue(item, 'manual')
            self._start()
            return check

    def dismiss(self, image_id):
        with self._lock:
            self._write_access()
            check = self._find(image_id)
            if not check:
                raise KeyError('Spot check not found.')
            if check['status'] not in ('complete', 'failed'):
                raise ValueError('Wait for the spot check to finish before dismissing it.')
            with self._db:
                self._db.execute('UPDATE checks SET dismissed=1,updated_at=? WHERE id=?', (utc(), image_id))
            return self._find(image_id)

    def _mark_seen(self, groups):
        self._db.executemany('INSERT OR IGNORE INTO seen VALUES(?,?)', groups)

    def set_sample_on_import(self, enabled):
        if type(enabled) is not bool:
            raise ValueError('Choose whether to sample new imports.')
        with self._lock:
            self._write_access()
            if enabled != self._enabled():
                with self._db:
                    if enabled:
                        self._observations = observations(self.catalog)
                        self._mark_seen(recent_events(self._observations.values()))
                    else:
                        self._db.execute("""UPDATE checks SET status='failed',error=?,updated_at=?
                            WHERE import_consent=1 AND status='queued'""", ('Import sampling was switched off.', utc()))
                    self._db.execute("INSERT OR REPLACE INTO preferences VALUES('sample_on_import',?)", (int(enabled),))
            return self.status()

    def after_import(self):
        with self._lock:
            self._write_access()
            self._observations = observations(self.catalog)
            if not self._enabled():
                return None
            grouped = recent_events(self._observations.values())
            known = {tuple(r) for r in self._db.execute('SELECT event_id,state FROM seen')}
            checked = self._checked_groups(self._db.execute('SELECT id,event_id,reported_state FROM checks'))
            excluded = known | checked
            fresh = [item for k, item in grouped.items() if k not in excluded]
            if not fresh and all(k in known for k in grouped):
                return None
            with self._db:
                self._mark_seen(grouped)
                count = self._db.execute("""SELECT count(*) FROM checks WHERE source='import' AND local_day=?""",
                                         (pacific_day(),)).fetchone()[0]
                if not fresh or count >= 2 or not self._available():
                    return None
                previous = self._db.execute("""SELECT reported_state FROM checks WHERE source='import'
                                               ORDER BY rowid DESC LIMIT 1""").fetchone()
                choice = next((item for item in fresh if not previous or item['reported_state'] != previous[0]), fresh[0])
                check = self._enqueue(choice, 'import')
            self._start()
            return check

    def _start(self):
        if self._worker is None:
            self._worker = threading.Thread(target=self._work, name='desktop-photo-spot-check', daemon=True)
            self._worker.start()

    def _work(self):
        while True:
            with self._lock:
                if self._closing:
                    self._release()
                    return
                next_row = self._db.execute("SELECT * FROM checks WHERE status='queued' ORDER BY rowid LIMIT 1").fetchone()
                if not next_row:
                    self._worker = None
                    return
                item = self._public(next_row)
                with self._db:
                    self._db.execute("UPDATE checks SET status='running',updated_at=? WHERE id=?", (utc(), item['id']))
            opinions = item['opinions']
            try:
                path = self.catalog.images_dir / (item['id'] + '.jpg')
                if path.resolve().parent != self.catalog.images_dir or hashlib.sha256(path.read_bytes()).hexdigest() != item['id']:
                    raise ValueError('The selected original failed its integrity check.')
                for model in self.models:
                    if any(op['model'] == model for op in opinions):
                        continue
                    with self._lock:
                        if self._closing:
                            raise ValueError('Review was interrupted. Retry to finish.')
                        if next_row['import_consent'] and not self._enabled():
                            raise ValueError('Import sampling was switched off.')
                    opinion = self._reviewer(path, model)
                    if (not isinstance(opinion, dict) or opinion.get('model') != model
                            or opinion.get('state') not in (*OPEN_STATES, 'closed', 'uncertain')
                            or not isinstance(opinion.get('reason'), str) or not opinion['reason'].strip()):
                        raise ValueError('The reviewer returned an invalid opinion. Retry to finish.')
                    opinions.append(dict(model=model, state=opinion['state'], reason=opinion['reason'][:240]))
                    with self._lock, self._db:
                        self._db.execute('UPDATE checks SET opinions=?,updated_at=? WHERE id=?',
                                         (json.dumps(opinions), utc(), item['id']))
                agrees = item['reported_state'] in OPEN_STATES and all(op['state'] == item['reported_state'] for op in opinions)
                with self._lock, self._db:
                    self._db.execute("UPDATE checks SET status='complete',verdict=?,updated_at=? WHERE id=?",
                                     ('agree' if agrees else 'review', utc(), item['id']))
            except Exception as exc:
                # The provider deliberately emits sanitized RuntimeError / ValueError messages.
                message = str(exc)[:240] if isinstance(exc, (RuntimeError, ValueError)) else 'Photo review failed. Retry to finish.'
                with self._lock, self._db:
                    self._db.execute("UPDATE checks SET status='failed',error=?,updated_at=? WHERE id=?",
                                     (message, utc(), item['id']))

    def _release(self):
        self._db.close()
        self._lease.close()
        self._worker = None

    def close(self):
        with self._lock:
            if self._closing:
                return
            self._closing = True
            if self._worker is None:
                self._release()
                return
            worker = self._worker
        worker.join(timeout=0.25)
