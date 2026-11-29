"""Content-addressed JPEG catalog with immutable annotation seeds and user overlays."""
from datetime import datetime, timezone
import csv
import hashlib
from io import BytesIO, StringIO
import json
import os
from pathlib import Path
import re
import sqlite3
import threading

from PIL import Image

DOOR_STATES = ('open', 'closed', 'transition', 'unknown')
CLEARANCES = ('clear', 'blocked', 'uncertain', 'not_applicable')
REVIEW_STATUSES = ('unreviewed', 'needs_review', 'reviewed')
CONFIDENCES = ('high', 'moderate', 'low', 'unknown')
CATEGORIES = ('all','open_clear','open_blocked','closed','uncertain','needs_review','audit_flags')
ID_PATTERN = re.compile(r'^[a-f0-9]{64}$')
CAPTURE_NAME = re.compile(r'^(\d{8})T(\d{6})(?:_?(\d{6}))?Z')
FIELDS = ('door_state', 'clearance', 'review_status', 'confidence', 'notes', 'event_id', 'reviewed_by')
DEFAULT_LABEL = dict(door_state='unknown', clearance='uncertain', review_status='unreviewed',
                     confidence='unknown', notes='', event_id='unassigned', reviewed_by=None)


def utc():
    return datetime.now(timezone.utc).isoformat(timespec='milliseconds').replace('+00:00', 'Z')


def digest(data):
    return hashlib.sha256(data).hexdigest()


class RevisionConflict(ValueError):
    def __init__(self, current):
        super().__init__('This image was changed since it was loaded. Review the current revision before saving.')
        self.current = current


def validate_review(payload, current):
    required = {'door_state', 'clearance', 'review_status', 'notes', 'expected_revision'}
    allowed = required | {'confidence', 'event_id'}
    if not isinstance(payload, dict) or not required <= set(payload) or set(payload)-allowed:
        raise ValueError('Review requires door_state, clearance, review_status, notes and expected_revision.')
    if type(payload['expected_revision']) is not int or payload['expected_revision'] < 0:
        raise ValueError('expected_revision must be a nonnegative integer.')
    result = {field: payload.get(field, current.get(field)) for field in FIELDS if field != 'reviewed_by'}
    for field, choices in [('door_state', DOOR_STATES), ('clearance', CLEARANCES),
                           ('review_status', REVIEW_STATUSES), ('confidence', CONFIDENCES)]:
        if result[field] not in choices:
            raise ValueError('Invalid '+field+'.')
    if result['door_state'] == 'closed' and result['clearance'] != 'not_applicable':
        raise ValueError('A closed door must have clearance not_applicable; closed is not clear.')
    if result['door_state'] == 'open' and result['clearance'] == 'not_applicable':
        raise ValueError('An open door requires clear, blocked or uncertain clearance.')
    if result['door_state'] in ('transition', 'unknown') and result['clearance'] in ('clear', 'blocked'):
        raise ValueError('Unknown or transitioning door position cannot confirm clear or blocked clearance.')
    if not isinstance(result['notes'], str) or len(result['notes']) > 4000 or '\0' in result['notes']:
        raise ValueError('Notes must be text of at most 4000 characters.')
    if (not isinstance(result['event_id'], str) or not 1 <= len(result['event_id']) <= 160
            or not result['event_id'].isprintable()):
        raise ValueError('Event ID must be printable text of 1 to 160 characters.')
    result['reviewed_by'] = 'user'
    return result


class Catalog:
    def __init__(self, project_root, data_dir=None):
        self.project_root = Path(project_root).resolve()
        self.data_dir = Path(data_dir or self.project_root/'data/desktop-review').resolve()
        self.images_dir, self.thumbs_dir = self.data_dir/'images', self.data_dir/'thumbs'
        self.images_dir.mkdir(parents=True, exist_ok=True)
        self.thumbs_dir.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._index_lock, self._thumb_lock = threading.Lock(), threading.Lock()
        self._db = sqlite3.connect(self.data_dir/'catalog.sqlite3', check_same_thread=False, timeout=10)
        self._db.row_factory = sqlite3.Row
        self._db.executescript('''
            PRAGMA journal_mode=WAL;
            PRAGMA synchronous=FULL;
            PRAGMA foreign_keys=ON;
            CREATE TABLE IF NOT EXISTS images (
                id TEXT PRIMARY KEY, filename TEXT NOT NULL, width INTEGER NOT NULL, height INTEGER NOT NULL,
                captured_at TEXT, added_at TEXT NOT NULL, base_updated_at TEXT NOT NULL,
                base_door_state TEXT NOT NULL, base_clearance TEXT NOT NULL, base_review_status TEXT NOT NULL,
                base_confidence TEXT NOT NULL, base_notes TEXT NOT NULL, base_event_id TEXT NOT NULL,
                base_reviewed_by TEXT, has_conflicts INTEGER NOT NULL DEFAULT 0);
            CREATE TABLE IF NOT EXISTS sources (
                image_id TEXT NOT NULL REFERENCES images(id), path TEXT NOT NULL, kind TEXT NOT NULL,
                discovered_at TEXT NOT NULL, PRIMARY KEY(image_id,path));
            CREATE INDEX IF NOT EXISTS sources_path ON sources(path);
            CREATE TABLE IF NOT EXISTS annotations (
                id INTEGER PRIMARY KEY AUTOINCREMENT, image_id TEXT NOT NULL REFERENCES images(id),
                source TEXT NOT NULL, source_sha256 TEXT NOT NULL, row_key TEXT NOT NULL,
                priority INTEGER NOT NULL, label_json TEXT NOT NULL, raw_json TEXT NOT NULL,
                imported_at TEXT NOT NULL, UNIQUE(source,source_sha256,row_key));
            CREATE INDEX IF NOT EXISTS annotation_image ON annotations(image_id);
            CREATE TABLE IF NOT EXISTS overlays (
                image_id TEXT PRIMARY KEY REFERENCES images(id), door_state TEXT NOT NULL,
                clearance TEXT NOT NULL, review_status TEXT NOT NULL, confidence TEXT NOT NULL,
                notes TEXT NOT NULL, event_id TEXT NOT NULL, reviewed_by TEXT NOT NULL,
                revision INTEGER NOT NULL, updated_at TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS review_log (
                id INTEGER PRIMARY KEY AUTOINCREMENT, image_id TEXT NOT NULL REFERENCES images(id),
                revision INTEGER NOT NULL, previous_json TEXT NOT NULL, new_json TEXT NOT NULL,
                actor TEXT NOT NULL, at TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS audit_flags (
                image_id TEXT PRIMARY KEY REFERENCES images(id), revision INTEGER NOT NULL,
                door_state TEXT NOT NULL, clearance TEXT NOT NULL, reason TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT NOT NULL);
        ''')
        self._db.commit()

    def close(self):
        with self._lock:
            self._db.close()

    def _sources(self):
        root = self.project_root/'data/recordings'
        if root.exists():
            for path in sorted(root.rglob('*')):
                if (path.is_file() and path.suffix.lower() in ('.jpg', '.jpeg') and path.parent.name == 'images'
                        and not any(part.lower() in ('thumbs', 'thumbnails', '.venv', 'venv', 'site-packages', 'node_modules', 'models') for part in path.relative_to(root).parts)):
                    yield path, 'recorded_full_jpeg'
        folder = self.project_root/'review/reported-failure'
        if folder.exists():
            for path in sorted(folder.glob('*.jpg')):
                if path.name in ('preview.jpg', 'latest.jpg') or re.fullmatch(r'\d{8}T\d{12}Z\.jpg', path.name):
                    yield path, 'review_snapshot'

    @staticmethod
    def _captured_at(filename):
        match = CAPTURE_NAME.match(filename)
        if not match:
            return None
        day, clock, micros = match.groups()
        try:
            result = datetime.strptime(day+clock, '%Y%m%d%H%M%S').replace(tzinfo=timezone.utc)
            return result.replace(microsecond=int(micros or 0)).isoformat().replace('+00:00', 'Z')
        except ValueError:
            return None

    def _import_image(self, path, kind):
        data = path.read_bytes()
        image_id = digest(data)
        with Image.open(BytesIO(data)) as image:
            width, height = image.size
            if image.format != 'JPEG' or max(width, height) < 600 or min(width, height) < 400 or width*height > 30_000_000:
                raise ValueError('Not a full-size bounded JPEG.')
            image.load()
        destination = self.images_dir/(image_id+'.jpg')
        if not destination.exists():
            temporary = destination.with_suffix('.tmp')
            temporary.write_bytes(data)
            os.replace(temporary, destination)
        elif digest(destination.read_bytes()) != image_id:
            raise ValueError('Stored canonical JPEG checksum mismatch; existing file preserved.')
        stamp = utc()
        with self._lock:
            existing = self._db.execute('SELECT id FROM images WHERE id=?', (image_id,)).fetchone() is not None
            self._db.execute('''INSERT OR IGNORE INTO images
                (id,filename,width,height,captured_at,added_at,base_updated_at,base_door_state,base_clearance,
                 base_review_status,base_confidence,base_notes,base_event_id,base_reviewed_by)
                VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)''',
                (image_id,path.name,width,height,self._captured_at(path.name),stamp,stamp,
                 *(DEFAULT_LABEL[field] for field in FIELDS)))
            self._db.execute('INSERT OR IGNORE INTO sources(image_id,path,kind,discovered_at) VALUES(?,?,?,?)',
                             (image_id,str(path.resolve()),kind,stamp))
            self._db.commit()
        return image_id, existing

    def _label_sources(self):
        sources = [(self.project_root/'data/audit/manual-labels.json', 'manual_gold', 300),
                   (self.project_root/'data/training-v5/split-manifest.json', 'visual_supplement', 250),
                   (self.project_root/'data/training-v5/supplemental-closed-provenance.json', 'thumbnail_closed_review', 100),
                   (self.data_dir/'assistant-annotations.json', 'visual_assistant_review', 400)]
        recordings = self.project_root/'data/recordings'
        if recordings.exists():
            sources.extend((p, 'closed_batch_review', 350) for p in sorted(recordings.glob('closed-batch-*/review.json')))
        return sources

    def _find_label_image(self, item):
        expected_sha = item.get('image_sha256') or item.get('sha256')
        if isinstance(expected_sha, str) and ID_PATTERN.fullmatch(expected_sha):
            row = self._db.execute('SELECT id FROM images WHERE id=?', (expected_sha,)).fetchone()
            return row['id'] if row else None
        raw_path = item.get('path')
        if isinstance(raw_path, str):
            path = Path(raw_path)
            if path.is_file():
                image_id = digest(path.read_bytes())
                if self._db.execute('SELECT id FROM images WHERE id=?', (image_id,)).fetchone():
                    return image_id
        filename = item.get('filename')
        rows = self._db.execute('SELECT DISTINCT image_id FROM sources WHERE path LIKE ?', ('%/'+str(filename),)).fetchall()
        if not rows:  # Stored Windows paths have backslashes.
            rows = self._db.execute('SELECT DISTINCT image_id FROM sources WHERE path LIKE ?', ('%\\'+str(filename),)).fetchall()
        return rows[0]['image_id'] if len(rows) == 1 else None

    @staticmethod
    def _normalize_label(item, kind, top):
        label = item.get('label') or item.get('door_position_label') or top.get('visual_annotation')
        expected = item.get('expected_state')
        door, clearance = item.get('door_state'), item.get('clearance')
        if door not in DOOR_STATES:
            if expected in ('open_clear', 'open_blocked') or label in ('clear', 'blocked'):
                door = 'open'
            elif label in ('closed', 'transition', 'unknown'):
                door = label
            else:
                door = 'unknown'
        if clearance not in CLEARANCES:
            clearance = ('not_applicable' if door in ('closed', 'transition') else
                         'clear' if expected == 'open_clear' or label == 'clear' else
                         'blocked' if expected == 'open_blocked' or label == 'blocked' else 'uncertain')
        inconsistent = (door == 'closed' and clearance != 'not_applicable')
        if door in ('closed', 'transition'):
            clearance = 'not_applicable'
        elif door == 'unknown':
            clearance = 'uncertain'
        confidence = item.get('confidence') or item.get('label_confidence') or ('moderate' if kind == 'thumbnail_closed_review' else 'unknown')
        if confidence not in CONFIDENCES:
            confidence = 'unknown'
        uncertain = (item.get('needs_user_review') is True or confidence in ('moderate', 'low')
                     or item.get('evaluation_tier') == 'review_uncertainty' or label == 'ambiguous' or inconsistent)
        reviewed = kind in ('manual_gold', 'visual_supplement', 'closed_batch_review', 'visual_assistant_review')
        status = 'needs_review' if uncertain or kind == 'thumbnail_closed_review' else 'reviewed' if reviewed else 'unreviewed'
        reason = item.get('reason') or item.get('label_basis') or top.get('visual_annotation') or ''
        event_id = item.get('event_id') or item.get('near_duplicate_group_id') or top.get('event_id') or item.get('partition') or 'unassigned'
        return dict(door_state=door, clearance=clearance, review_status=status, confidence=confidence,
                    notes=str(reason)[:4000], event_id=str(event_id)[:160], reviewed_by='assistant' if reviewed else None)

    def _import_annotations(self):
        imported, missing, affected = 0, 0, set()
        for path, kind, priority in self._label_sources():
            if not path.is_file():
                continue
            source_bytes = path.read_bytes(); source_sha = digest(source_bytes)
            try:
                document = json.loads(source_bytes)
                items = document.get('items', document.get('cases', []))
            except (ValueError, AttributeError):
                continue
            if not isinstance(items, list):
                continue
            with self._lock:
                for index, item in enumerate(items):
                    if not isinstance(item, dict):
                        continue
                    row_key = str(item.get('id') or item.get('source_id') or item.get('filename') or index)
                    existing = self._db.execute('SELECT image_id FROM annotations WHERE source=? AND source_sha256=? AND row_key=?',
                                                (str(path.resolve()),source_sha,row_key)).fetchone()
                    if existing:
                        continue
                    image_id = self._find_label_image(item)
                    if image_id is None:
                        missing += 1
                        continue
                    normalized = self._normalize_label(item, kind, document)
                    self._db.execute('''INSERT INTO annotations(image_id,source,source_sha256,row_key,priority,label_json,raw_json,imported_at)
                        VALUES(?,?,?,?,?,?,?,?)''', (image_id,str(path.resolve()),source_sha,row_key,priority,
                                                   json.dumps(normalized),json.dumps(item),utc()))
                    imported += 1; affected.add(image_id)
                self._db.commit()
        for image_id in affected:
            with self._lock:
                rows = self._db.execute('SELECT label_json FROM annotations WHERE image_id=? ORDER BY priority DESC,id DESC', (image_id,)).fetchall()
                labels = [json.loads(r['label_json']) for r in rows]
                selected = dict(labels[0])
                conflicts = len({(r['door_state'],r['clearance']) for r in labels}) > 1
                if conflicts:
                    selected['review_status'] = 'needs_review'
                self._db.execute('UPDATE images SET '+','.join('base_'+field+'=?' for field in FIELDS)+',has_conflicts=?,base_updated_at=? WHERE id=?',
                                 (*(selected[field] for field in FIELDS),int(conflicts),utc(),image_id))
                self._db.commit()
        return imported, missing

    def reindex(self):
        if not self._index_lock.acquire(blocking=False):
            raise RuntimeError('A dataset import is already running.')
        added, duplicates, skipped, errors = 0, 0, 0, []
        try:
            for path, kind in self._sources():
                try:
                    _, exists = self._import_image(path, kind)
                    added += not exists; duplicates += exists
                except (OSError, ValueError, Image.DecompressionBombError) as exc:
                    skipped += 1
                    if len(errors) < 30:
                        errors.append({'path': str(path), 'error': str(exc)[:250]})
            labels, missing = self._import_annotations()
            with self._lock:
                self._db.execute('INSERT INTO settings(key,value) VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value',
                                 ('last_index_at',utc()))
                self._db.commit()
                total = self._db.execute('SELECT COUNT(*) FROM images').fetchone()[0]
            return {'added': added, 'deduplicated': duplicates, 'skipped': skipped, 'annotations_imported': labels,
                    'annotation_targets_missing': missing, 'total_images': total, 'errors': errors}
        finally:
            self._index_lock.release()

    @staticmethod
    def _expression(field):
        value = 'COALESCE(o.'+field+',i.base_'+field+')'
        if field == 'review_status':
            return "CASE WHEN f.image_id IS NOT NULL THEN 'needs_review' ELSE " + value + ' END'
        return value

    @staticmethod
    def _image_tables():
        # A saved review resolves a flag. Undo can restore the flagged labels and pending status.
        return (' FROM images i LEFT JOIN overlays o ON o.image_id=i.id '
                'LEFT JOIN audit_flags f ON f.image_id=i.id '
                'AND f.door_state=COALESCE(o.door_state,i.base_door_state) '
                'AND f.clearance=COALESCE(o.clearance,i.base_clearance) '
                "AND (f.revision=COALESCE(o.revision,0) OR o.review_status='needs_review') ")

    def _select(self):
        return ('SELECT i.id,i.filename,i.width,i.height,i.captured_at,i.has_conflicts,'
                + ','.join(self._expression(field)+' AS '+field for field in FIELDS)
                + ',COALESCE(o.revision,0) AS revision,COALESCE(o.updated_at,i.base_updated_at) AS updated_at,'
                '(SELECT COUNT(*) FROM sources s WHERE s.image_id=i.id) AS source_count,f.reason AS audit_reason'
                + self._image_tables())

    @staticmethod
    def _public(row):
        record = dict(row)
        record['has_conflicts'] = bool(record['has_conflicts'])
        record['media_url'], record['thumbnail_url'] = '/media/'+record['id'], '/thumbs/'+record['id']
        return record

    def _category_expression(self, category):
        if category not in CATEGORIES:raise ValueError('Invalid image category.')
        door=self._expression('door_state');clearance=self._expression('clearance');review=self._expression('review_status')
        return {'all':'1=1','open_clear':f"({door}='open' AND {clearance}='clear')",
                'open_blocked':f"({door}='open' AND {clearance}='blocked')",'closed':f"{door}='closed'",
                'uncertain':f"({door} IN ('unknown','transition') OR ({door}='open' AND {clearance}='uncertain'))",
                'needs_review':f"{review} IN ('unreviewed','needs_review')",
                'audit_flags':'f.image_id IS NOT NULL'}[category]

    def list_images(self, *, category=None, door_state=None, clearance=None, review_status=None, event_id=None, q=None, limit=48, offset=0):
        if type(limit) is not int or not 1 <= limit <= 200 or type(offset) is not int or not 0 <= offset <= 10_000_000:
            raise ValueError('Invalid pagination.')
        filters, values = [], []
        if category:filters.append(self._category_expression(category))
        for field, value, choices in [('door_state',door_state,DOOR_STATES),('clearance',clearance,CLEARANCES),('review_status',review_status,REVIEW_STATUSES)]:
            if value:
                if value not in choices:
                    raise ValueError('Invalid '+field+' filter.')
                filters.append(self._expression(field)+'=?'); values.append(value)
        if event_id:
            if not isinstance(event_id, str) or len(event_id) > 160:
                raise ValueError('Invalid event filter.')
            filters.append(self._expression('event_id')+'=?'); values.append(event_id)
        if q:
            if not isinstance(q, str) or len(q) > 200:
                raise ValueError('Search is too long.')
            filters.append('(i.filename LIKE ? OR i.id LIKE ? OR '+self._expression('notes')+' LIKE ? OR '+self._expression('event_id')+' LIKE ?)')
            values.extend(['%'+q+'%']*4)
        where = 'WHERE '+' AND '.join(filters) if filters else ''
        with self._lock:
            total = self._db.execute('SELECT COUNT(*)'+self._image_tables()+where, values).fetchone()[0]
            rows = self._db.execute(self._select()+where+' ORDER BY COALESCE(i.captured_at,i.added_at) DESC,i.id DESC LIMIT ? OFFSET ?',
                                    (*values,limit,offset)).fetchall()
        return {'items': [self._public(row) for row in rows], 'total': total, 'limit': limit, 'offset': offset}

    def get_image(self, image_id, *, detail=True):
        if not ID_PATTERN.fullmatch(image_id):
            return None
        with self._lock:
            row = self._db.execute(self._select()+'WHERE i.id=?', (image_id,)).fetchone()
            if row is None:
                return None
            result = self._public(row)
            if detail:
                result['sources'] = [dict(r) for r in self._db.execute('SELECT path,kind,discovered_at FROM sources WHERE image_id=? ORDER BY path', (image_id,))]
                result['provenance'] = [{'source': r['source'], 'source_sha256': r['source_sha256'],
                                         'label': json.loads(r['label_json']), 'original': json.loads(r['raw_json']),
                                         'imported_at': r['imported_at']} for r in self._db.execute(
                                             'SELECT * FROM annotations WHERE image_id=? ORDER BY priority DESC,id', (image_id,))]
                base = self._db.execute('SELECT * FROM images WHERE id=?', (image_id,)).fetchone()
                result['imported_label'] = {field: base['base_'+field] for field in FIELDS}
                result['assistant_reason'] = base['base_notes']
                result['history'] = [{'revision': r['revision'], 'actor': r['actor'], 'at': r['at'],
                                      'previous': json.loads(r['previous_json']), 'review': json.loads(r['new_json'])}
                                     for r in self._db.execute('SELECT * FROM review_log WHERE image_id=? ORDER BY revision DESC', (image_id,))]
            return result

    def review(self, image_id, payload):
        with self._lock:
            try:
                self._db.execute('BEGIN IMMEDIATE')
                current = self.get_image(image_id, detail=False)
                if current is None:
                    raise KeyError('Image not found.')
                updated = validate_review(payload, current)
                if payload['expected_revision'] != current['revision']:
                    raise RevisionConflict(self.get_image(image_id))
                revision, stamp = current['revision']+1, utc()
                self._db.execute('''INSERT INTO overlays(image_id,door_state,clearance,review_status,confidence,notes,event_id,reviewed_by,revision,updated_at)
                    VALUES(?,?,?,?,?,?,?,?,?,?) ON CONFLICT(image_id) DO UPDATE SET door_state=excluded.door_state,
                    clearance=excluded.clearance,review_status=excluded.review_status,confidence=excluded.confidence,
                    notes=excluded.notes,event_id=excluded.event_id,reviewed_by=excluded.reviewed_by,revision=excluded.revision,updated_at=excluded.updated_at''',
                    (image_id,*(updated[field] for field in FIELDS),revision,stamp))
                self._db.execute('INSERT INTO review_log(image_id,revision,previous_json,new_json,actor,at) VALUES(?,?,?,?,?,?)',
                                 (image_id,revision,json.dumps(current),json.dumps(updated),'user',stamp))
                self._db.commit()
            except Exception:
                self._db.rollback(); raise
            return self.get_image(image_id)

    def flag_audit(self, rows):
        """Flag the exact labels and revisions inspected during a local audit."""
        flagged, stale = [], []
        with self._lock, self._db:
            self._db.execute('BEGIN IMMEDIATE')
            for row in rows:
                image_id, reason = row['id'], row['reason']
                if not isinstance(reason, str) or not reason.strip() or len(reason) > 500:
                    raise ValueError('Audit reason must contain 1 to 500 characters.')
                image = self.get_image(image_id, detail=False)
                if image is None or any(image[key] != row[key] for key in ('revision','door_state','clearance')):
                    stale.append(image_id)
                    continue
                self._db.execute('''INSERT INTO audit_flags(image_id,revision,door_state,clearance,reason)
                    VALUES(?,?,?,?,?) ON CONFLICT(image_id) DO UPDATE SET revision=excluded.revision,
                    door_state=excluded.door_state,clearance=excluded.clearance,reason=excluded.reason''',
                    (image_id,row['revision'],row['door_state'],row['clearance'],reason.strip()))
                flagged.append(image_id)
        return {'flagged':flagged,'stale':stale}

    def summary(self):
        with self._lock:
            counts = {}
            for field in ('door_state','clearance','review_status'):
                rows = self._db.execute('SELECT '+self._expression(field)+' AS value,COUNT(*) AS n'+self._image_tables()+'GROUP BY value').fetchall()
                counts[field] = {r['value']: r['n'] for r in rows}
            event = self._expression('event_id')
            events = self._db.execute('SELECT '+event+' AS event_id,COUNT(*) AS count'+self._image_tables()+'GROUP BY '+event+' ORDER BY '+event).fetchall()
            stamp = self._db.execute('SELECT value FROM settings WHERE key=?', ('last_index_at',)).fetchone()
            return {'total_images': self._db.execute('SELECT COUNT(*) FROM images').fetchone()[0],
                    'counts': counts,
                    'categories':{category:self._db.execute('SELECT COUNT(*)'+self._image_tables()+'WHERE '+self._category_expression(category)).fetchone()[0] for category in CATEGORIES},
                    'events': [dict(r) for r in events], 'last_index_at': stamp['value'] if stamp else None}

    def media_path(self, image_id, *, thumbnail=False):
        if not ID_PATTERN.fullmatch(image_id) or self.get_image(image_id, detail=False) is None:
            return None
        source = self.images_dir/(image_id+'.jpg')
        if not source.is_file() or source.resolve().parent != self.images_dir:
            return None
        if not thumbnail:
            return source
        destination = self.thumbs_dir/(image_id+'.jpg')
        with self._thumb_lock:
            if destination.exists():
                return destination if destination.resolve().parent == self.thumbs_dir else None
            with Image.open(source) as image:
                image = image.convert('RGB'); image.thumbnail((320,320))
                temporary = destination.with_suffix('.tmp')
                image.save(temporary, 'JPEG', quality=85)
                os.replace(temporary, destination)
        return destination

    def export(self, *, format='jsonl', reviewed_only=True):
        if format not in ('jsonl', 'csv'):
            raise ValueError('Export format must be jsonl or csv.')
        output = []
        offset = 0
        while True:
            page = self.list_images(review_status='reviewed' if reviewed_only else None, limit=200, offset=offset)
            for row in page['items']:
                row['image_sha256'] = row['id']; row['image_path'] = str(self.images_dir/(row['id']+'.jpg'))
                detail = self.get_image(row['id'])
                row['imported_label'] = detail['imported_label']
                row['source_paths'] = [r['path'] for r in detail['sources']]
                row['annotation_provenance'] = [{'source': r['source'], 'source_sha256': r['source_sha256'],
                                                  'imported_at': r['imported_at'], 'label': r['label'],
                                                  'original': r['original']}
                                                 for r in detail['provenance']]
                output.append(row)
            offset += len(page['items'])
            if offset >= page['total']:
                break
        if format == 'jsonl':
            return ''.join(json.dumps(row, ensure_ascii=False)+'\n' for row in output).encode('utf-8')
        stream = StringIO(newline='')
        fields = ['id','image_sha256','filename','image_path','width','height','captured_at',*FIELDS,'revision','updated_at','source_paths','imported_label']
        writer = csv.DictWriter(stream, fieldnames=fields, extrasaction='ignore')
        writer.writeheader()
        for row in output:
            row['source_paths'] = json.dumps(row['source_paths'],ensure_ascii=False)
            row['imported_label'] = json.dumps(row['imported_label'],ensure_ascii=False)
            writer.writerow(row)
        return stream.getvalue().encode('utf-8-sig')
