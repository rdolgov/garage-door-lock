"""Durable, command-free requests consumed by the Codex training workflow."""
import json
from pathlib import Path
import re
import secrets
import sqlite3
import threading
import tomllib
import uuid

from .catalog import utc

AUTOMATION_ID = 'improve-garage-detection-overnight'


def schedule_status(automation_dir=None):
    folder = Path(automation_dir or Path.home()/'.codex/automations')
    try:
        data = tomllib.loads((folder/AUTOMATION_ID/'automation.toml').read_text(encoding='utf-8'))
        rule = dict(part.split('=',1) for part in data['rrule'].split(';'))
        daily = rule.get('FREQ') == 'DAILY' and rule.get('INTERVAL','1') == '1'
        time = f"{int(rule['BYHOUR']):02}:{int(rule['BYMINUTE']):02}" if daily else None
        return {'available':True,'enabled':data['status']=='ACTIVE','time':time,
                'cadence':'Daily' if daily else 'Custom schedule','timezone':'America/Los_Angeles'}
    except (OSError,ValueError,KeyError,TypeError):
        return {'available':False,'enabled':False,'time':None,'cadence':'Unavailable','timezone':'America/Los_Angeles'}


class TrainingQueue:
    def __init__(self, data_dir, *, automation_dir=None):
        self.automation_dir = automation_dir
        self._lock = threading.RLock()
        Path(data_dir).mkdir(parents=True,exist_ok=True)
        self._db = sqlite3.connect(Path(data_dir)/'training-queue.sqlite3',check_same_thread=False,timeout=10)
        self._db.row_factory = sqlite3.Row
        self._db.executescript('''PRAGMA journal_mode=WAL;
            CREATE TABLE IF NOT EXISTS requests (
                id TEXT PRIMARY KEY, kind TEXT NOT NULL, status TEXT NOT NULL,
                payload TEXT NOT NULL, created_at TEXT NOT NULL, updated_at TEXT NOT NULL,
                phase TEXT NOT NULL DEFAULT '', message TEXT NOT NULL DEFAULT '', lease TEXT);
            CREATE TABLE IF NOT EXISTS metadata (key TEXT PRIMARY KEY, value TEXT NOT NULL);''')

    def close(self):
        with self._lock:self._db.close()

    @staticmethod
    def _public(row):
        if row is None:return None
        item = dict(row);item.pop('lease',None);item['payload'] = json.loads(item['payload']);return item

    def status(self):
        with self._lock:
            jobs = self._db.execute('''SELECT * FROM requests WHERE status IN ('queued','running') OR id IN
                (SELECT id FROM requests WHERE status NOT IN ('queued','running') ORDER BY created_at DESC,rowid DESC LIMIT 100)
                ORDER BY created_at DESC,rowid DESC''').fetchall()
            check = self._db.execute("SELECT value FROM metadata WHERE key='last_checked'").fetchone()
            return {'jobs':[self._public(row) for row in jobs], 'last_checked':check[0] if check else None,
                    'schedule':schedule_status(self.automation_dir),'poll_minutes':15}

    def enqueue(self, payload):
        if not isinstance(payload,dict):raise ValueError('Expected a request object.')
        kind = payload.get('kind')
        if kind not in ('retrain','schedule'):raise ValueError('Choose training or a schedule change.')
        allowed = {'kind'} if kind=='retrain' else {'kind','time','enabled'}
        if set(payload)!=allowed:raise ValueError('Unsupported request fields.')
        if kind=='schedule' and (type(payload['enabled']) is not bool or not isinstance(payload['time'],str)
                                or not re.fullmatch(r'(?:[01]\d|2[0-3]):[0-5]\d',payload['time'])):
            raise ValueError('Choose a valid daily time and enabled state.')
        with self._lock, self._db:
            self._db.execute('BEGIN IMMEDIATE')
            if kind=='retrain':
                existing = self._db.execute("SELECT * FROM requests WHERE kind='retrain' AND status='queued'").fetchone()
                if existing:return self._public(existing)
            stamp=utc()
            if kind=='schedule':
                self._db.execute("UPDATE requests SET status='superseded',updated_at=?,message='Replaced by a newer schedule request.' WHERE kind='schedule' AND status='queued'",(stamp,))
            if self._db.execute("SELECT COUNT(*) FROM requests WHERE status IN ('queued','running')").fetchone()[0]>=20:
                raise RuntimeError('The training queue is full.')
            job_id=uuid.uuid4().hex
            self._db.execute('INSERT INTO requests(id,kind,status,payload,created_at,updated_at) VALUES(?,?,?,?,?,?)',
                             (job_id,kind,'queued',json.dumps(payload),stamp,stamp))
            return self._public(self._db.execute('SELECT * FROM requests WHERE id=?',(job_id,)).fetchone())

    def cancel(self, job_id):
        with self._lock,self._db:
            changed=self._db.execute("UPDATE requests SET status='cancelled',updated_at=?,message='Cancelled before starting.' WHERE id=? AND status='queued'",(utc(),job_id)).rowcount
            if not changed:raise RuntimeError('Only a queued request can be cancelled. Refresh its status.')
            return self._public(self._db.execute('SELECT * FROM requests WHERE id=?',(job_id,)).fetchone())

    def claim(self):
        with self._lock,self._db:
            self._db.execute('BEGIN IMMEDIATE')
            stamp=utc()
            self._db.execute("INSERT OR REPLACE INTO metadata VALUES('last_checked',?)",(stamp,))
            if self._db.execute("SELECT 1 FROM requests WHERE status='running'").fetchone():return None
            row=self._db.execute("SELECT * FROM requests WHERE status='queued' ORDER BY created_at,rowid LIMIT 1").fetchone()
            if not row:return None
            lease=secrets.token_urlsafe(24)
            self._db.execute("UPDATE requests SET status='running',phase='starting',updated_at=?,lease=? WHERE id=?",(stamp,lease,row['id']))
            item=self._public(self._db.execute('SELECT * FROM requests WHERE id=?',(row['id'],)).fetchone())
            return {**item,'lease':lease}

    def current(self):
        """Local worker recovery only. Never exposed over HTTP."""
        with self._lock:
            row=self._db.execute("SELECT * FROM requests WHERE status='running' LIMIT 1").fetchone()
            return {**self._public(row),'lease':row['lease']} if row else None

    def update(self, job_id, lease, *, status='running', phase='', message=''):
        if status not in ('running','completed','failed'):raise ValueError('Invalid worker status.')
        if not isinstance(message,str) or len(message)>2000 or not isinstance(phase,str) or len(phase)>80:
            raise ValueError('Worker update is too long.')
        with self._lock,self._db:
            changed=self._db.execute("UPDATE requests SET status=?,phase=?,message=?,updated_at=? WHERE id=? AND status='running' AND lease=?",
                                     (status,phase,message,utc(),job_id,lease)).rowcount
            if not changed:raise RuntimeError('This worker does not own the running request.')
            return self._public(self._db.execute('SELECT * FROM requests WHERE id=?',(job_id,)).fetchone())
