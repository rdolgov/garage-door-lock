"""Post-freeze CNN/current-pipeline comparison; no fitting or threshold tuning."""
import argparse
from collections import Counter
from datetime import datetime,timezone
import hashlib
from io import BytesIO
import json
from pathlib import Path
import sys
import time

import numpy as np
from PIL import Image

ROOT=Path(__file__).resolve().parents[1];sys.path[:0]=[str(ROOT),str(ROOT/'capture_service')]
from classifier import LinearSceneClassifier
from ops.audit_clearance_lighting import lighting_grid


def summarize(rows):
    clear=[r for r in rows if r['expected']=='open_clear'];blocked=[r for r in rows if r['expected']=='open_blocked']
    return {'count':len(rows),'confusion':dict(Counter(r['expected']+' -> '+r['state'] for r in rows)),
            'clear_count':len(clear),'clear_accepted':sum(r['state']=='open_clear' for r in clear),
            'false_warning':sum(r['state']=='open_blocked' for r in clear),'clear_unknown':sum(r['state']=='unknown' for r in clear),
            'blocked_count':len(blocked),'false_clear':sum(r['state']=='open_clear' for r in blocked),
            'false_closed_on_blocked':sum(r['state']=='closed' for r in blocked),
            'blocked_unknown':sum(r['state']=='unknown' for r in blocked),
            'unknown_false_clear':sum(r['state']=='open_clear' and r['expected']=='unknown' for r in rows)}


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    for name in ('manifest','baseline','candidate','output'):parser.add_argument('--'+name,type=Path,required=True)
    parser.add_argument('--lighting',action='store_true');parser.add_argument('--banks',action='store_true')
    args=parser.parse_args()
    if args.output.exists():raise FileExistsError('Preserve prior audit reports.')
    manifest=json.loads(args.manifest.read_bytes());models={name:LinearSceneClassifier.load(path) for name,path in [('baseline',args.baseline),('candidate',args.candidate)]}
    report={'started_at':datetime.now(timezone.utc).isoformat(),'scope':__doc__,'manifest_sha256':hashlib.sha256(args.manifest.read_bytes()).hexdigest(),
            'models':{name:hashlib.sha256(path.read_bytes()).hexdigest() for name,path in [('baseline',args.baseline),('candidate',args.candidate)]},
            'results':{name:[] for name in models},'conditional_clearance':{name:[] for name in models},'lighting':{name:[] for name in models},'banks':{name:[] for name in models}}
    for item in manifest['items']:
        raw=Path(item['path']).read_bytes()
        if hashlib.sha256(raw).hexdigest()!=item['image_sha256']:raise ValueError('Source changed.')
        expected='closed' if item['door_state']=='closed' else 'open_'+item['clearance'] if item['clearance'] in ('clear','blocked') and item['door_state']=='open' else 'unknown'
        for name,model in models.items():
            started=time.monotonic();p=model.predict(raw,rotation_degrees=90)
            row={'id':item['id'],'path':item['path'],'image_sha256':item['image_sha256'],'group':item['group'],'split':item['split'],'expected':expected,
                 'milliseconds':(time.monotonic()-started)*1000,**{k:p.get(k) for k in ('state','door_state','door_confidence','clearance_evaluated','clearance_score','rejection_reason')}}
            report['results'][name].append(row)
            if item['clearance_eligible']:
                c=model.clearance_model.predict(raw,rotation_degrees=90)
                report['conditional_clearance'][name].append({**row,'state':c['state'],'score':c.get('blocked_score'),
                    'fusion_score':c.get('fusion_score'),'edge_guard_score':c.get('edge_guard_score')})
        if args.lighting and item['clearance_eligible']:
            for variant,data in lighting_grid(raw):
                for name,model in models.items():
                    c=model.clearance_model.predict(data,rotation_degrees=90)
                    report['lighting'][name].append({'id':item['id'],'group':item['group'],'split':item['split'],'expected':expected,'variant':variant,'state':c['state'],'score':c.get('blocked_score'),
                        'fusion_score':c.get('fusion_score'),'edge_guard_score':c.get('edge_guard_score')})
    if args.banks:
        # These are already consumed project banks. The future120 directory is never traversed.
        for bank in ('data/audit/frozen-cases-v1/development/manifest.json','data/audit/frozen-cases-v1/heldout/manifest.json'):
            path=ROOT/bank
            if not path.exists():
                report.setdefault('missing_banks',[]).append(bank);continue
            document=json.loads(path.read_bytes())
            for item in document.get('cases',document.get('items',[])):
                expected=item.get('expected',item.get('expected_state'))
                if expected not in ('open_clear','open_blocked'):continue
                image=path.parent/item['image'];raw=image.read_bytes()
                for name,model in models.items():
                    c=model.clearance_model.predict(raw,rotation_degrees=90)
                    report['banks'][name].append({'id':item.get('case_id',item.get('id')),'bank':bank,'path':str(image),'expected':expected,'state':c['state'],'score':c.get('blocked_score'),
                        'fusion_score':c.get('fusion_score'),'edge_guard_score':c.get('edge_guard_score')})
    report['summary']={name:{split:summarize([r for r in rows if r['split']==split]) for split in ('fit','calibration','evaluation')} for name,rows in report['results'].items()}
    report['conditional_summary']={name:{split:summarize([r for r in rows if r['split']==split]) for split in ('fit','calibration','evaluation')} for name,rows in report['conditional_clearance'].items()}
    report['lighting_summary']={name:summarize(rows) for name,rows in report['lighting'].items()}
    report['bank_summary']={name:summarize(rows) for name,rows in report['banks'].items()}
    report['finished_at']=datetime.now(timezone.utc).isoformat()
    args.output.parent.mkdir(parents=True,exist_ok=True);args.output.write_text(json.dumps(report,indent=2)+'\n')
    print(json.dumps({k:report[k] for k in ('summary','conditional_summary','lighting_summary','bank_summary','missing_banks') if k in report},indent=2))


if __name__=='__main__':main()
