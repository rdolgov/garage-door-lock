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
maximum=db.execute('SELECT COALESCE(MAX(id),0) FROM frames').fetchone()[0]
if maximum<SINCE:raise ValueError('Pi archive IDs are behind the sync watermark; reconcile a restored/replaced database.')
rows=[dict(r) for r in db.execute('SELECT * FROM frames WHERE id>? ORDER BY id',(SINCE,))];db.close()
for r in rows:
    name=r['filename']
    if not re.fullmatch(r'\d{8}T\d{6}_\d{6}Z_[a-f0-9]{8}\.jpg',name):raise ValueError('Unexpected archive filename')
    r['image_sha256']=hashlib.sha256((Path('/var/lib/garage-capture/images')/name).read_bytes()).hexdigest()
print(json.dumps(rows))
''',timeout=120)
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
            remote.sftp.get('/var/lib/garage-capture/images/'+name,str(temporary))
            if hashlib.sha256(temporary.read_bytes()).hexdigest()!=digest:raise ValueError('Image transfer checksum mismatch: '+name)
            os.replace(temporary,target)
            copied.append(dict(row,path=str(target),source_pi_frame_id=row['id'],
                               capture_session_group=row['session_id'],review_status='unreviewed'))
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
