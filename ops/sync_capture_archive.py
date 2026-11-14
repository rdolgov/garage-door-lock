"""Incrementally copy hash-verified Pi originals for local review; never label them.

Uses the existing strict SSH host-key authentication helper. No credentials are
stored here and no camera settings, model, audio or physical opener is changed.
"""
import argparse
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from ops.deploy_reviewed_model import Remote

SAFE_NAME = re.compile(r'^\d{8}T\d{6}_\d{6}Z_[a-f0-9]{8}\.jpg$')


def attach_open_capture_context(rows, receipts):
    """Match collection provenance by ID, name AND hash; never derive labels.

    Event IDs group nearby samples for subsequent review/partitioning. The
    detector's observation stays explicitly separate from authoritative reviews.
    A missing/rotated receipt never prevents the original image being copied.
    """
    by_identity = {}
    for receipt in receipts:
        if not isinstance(receipt, dict) or receipt.get('source') != 'auto_open':
            continue
        frame_id = receipt.get('frame_id')
        event_id = receipt.get('event_id')
        if (type(frame_id) is not int or not isinstance(event_id, str)
                or not re.fullmatch(r'[A-Za-z0-9_-]{1,160}', event_id)):
            continue
        key = (frame_id, receipt.get('filename'), receipt.get('image_sha256'))
        if not all(isinstance(value, (int, str)) for value in key):
            continue
        by_identity[key] = receipt
    for row in rows:
        context = by_identity.get((row['id'], row['filename'], row['image_sha256']))
        if context is not None:
            row['collection_source'] = 'auto_open'
            row['capture_session_group'] = context['event_id']
            row['capture_context'] = {key: context.get(key) for key in (
                'event_id', 'event_started_at', 'observed_at', 'observed_state',
                'observed_door_state', 'detection_frame_at', 'observed_model_id')}
    return rows


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--host',default='192.168.1.47')
    parser.add_argument('--username',default='robot')
    parser.add_argument('--project-root',type=Path,default=ROOT)
    args=parser.parse_args();root=args.project_root.resolve()
    state=root/'data/desktop-review/pi-sync-state.json'
    previous=json.loads(state.read_text(encoding='utf-8')) if state.exists() else {}
    if previous.get('host',args.host)!=args.host:raise ValueError('Sync state belongs to another host; reconcile it before changing hosts.')
    last=previous.get('last_frame_id',0)
    if type(last) is not int or last<0:raise ValueError('Invalid local archive sync watermark.')
    remote=Remote(args.host,args.username)
    try:
        rows=remote.python('SINCE='+repr(last)+'\n'+r'''
import hashlib,json,re,sqlite3
from pathlib import Path
db=sqlite3.connect('file:/var/lib/garage-capture/capture.sqlite3?mode=ro',uri=True,timeout=5);db.row_factory=sqlite3.Row
# Retention can remove even the latest retained row, but the sequence keeps its ID.
maximum=db.execute("SELECT COALESCE((SELECT seq FROM sqlite_sequence WHERE name='frames'),0)").fetchone()[0]
if maximum<SINCE:raise ValueError('Pi archive IDs are behind the sync watermark; reconcile a restored/replaced database.')
rows=[dict(r) for r in db.execute('SELECT * FROM frames WHERE id>? ORDER BY id',(SINCE,))];db.close()
for r in rows:
    name=r['filename']
    if not re.fullmatch(r'\d{8}T\d{6}_\d{6}Z_[a-f0-9]{8}\.jpg',name):raise ValueError('Unexpected archive filename')
    r['image_sha256']=hashlib.sha256((Path('/var/lib/garage-capture/images')/name).read_bytes()).hexdigest()
print(json.dumps(rows))
''',timeout=120)
        receipts=remote.python('SINCE='+repr(last)+'\n'+r'''
import json
from pathlib import Path
root=Path('/var/lib/garage-capture');out=[]
for name in ('open-door-snapshots.jsonl.1','open-door-snapshots.jsonl'):
    path=root/name
    if not path.is_file():continue
    if path.stat().st_size>2*1024*1024:raise ValueError('Unexpected Open-door receipt log size.')
    for line in path.read_text(encoding='utf-8').splitlines():
        try:item=json.loads(line)
        except ValueError:continue  # An interrupted final append is not an annotation.
        if isinstance(item,dict) and type(item.get('frame_id')) is int and item['frame_id']>SINCE:out.append(item)
print(json.dumps(out))
''',timeout=30)
        attach_open_capture_context(rows,receipts)
        stamp=datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')
        batch=root/'data/recordings'/('nightly-sync-'+stamp)
        canonical=root/'data/desktop-review/images'
        copied=[];deduplicated=0
        for row in rows:
            name=row['filename'];digest=row['image_sha256']
            if not SAFE_NAME.fullmatch(name) or not re.fullmatch('[a-f0-9]{64}',digest):raise ValueError('Invalid remote metadata.')
            existing=canonical/(digest+'.jpg')
            if existing.is_file() and hashlib.sha256(existing.read_bytes()).hexdigest()==digest:
                deduplicated+=1;continue
            target=batch/'images'/name;target.parent.mkdir(parents=True,exist_ok=True)
            temporary=target.with_suffix('.jpg.part')
            remote.sftp.get('/var/lib/garage-capture/images/'+name,str(temporary),
                            max_concurrent_prefetch_requests=8)
            if hashlib.sha256(temporary.read_bytes()).hexdigest()!=digest:raise ValueError('Image transfer checksum mismatch: '+name)
            os.replace(temporary,target)
            copied.append(dict(row,path=str(target),source_pi_frame_id=row['id'],
                               capture_session_group=row.get('capture_session_group',row['session_id']),review_status='unreviewed'))
        # Watermark only frames that are either copied or verified in the local catalog.
        if copied:
            (batch/'manifest.json').write_text(json.dumps({'items':copied,'label_policy':'Unreviewed originals; no model-generated ground truth.'},indent=2)+'\n',encoding='utf-8')
        result={'checked_at':datetime.now(timezone.utc).isoformat(),'host':args.host,
                'last_frame_id':max([last]+[r['id'] for r in rows]),'new_images':len(copied),
                'deduplicated':deduplicated,'batch':str(batch) if copied else None}
        state.parent.mkdir(parents=True,exist_ok=True)
        temporary=state.with_suffix('.json.next');temporary.write_text(json.dumps(result,indent=2)+'\n',encoding='utf-8');os.replace(temporary,state)
        print(json.dumps(result,indent=2))
    finally:remote.close()


if __name__=='__main__':main()
