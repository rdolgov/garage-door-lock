"""Freeze current reviewed labels and whole-event splits before CNN fitting."""
import argparse
from collections import Counter,defaultdict
from datetime import datetime,timezone
import hashlib
import json
from pathlib import Path


def event_group(event):
    if event.startswith('clear-flicker-'):return 'night-flicker-cycle'
    if event.startswith('night-closed-'):return 'night-closed-cycle'
    if event=='unassigned' or event.startswith('closed-hourly-later-'):return 'closed-hourly-later'
    if event.startswith(('recent-v17-empty-closed-','recent-v19-dark-closed-')) or event=='recent-v15-dark-closed':return 'empty-closed-lighting-probes'
    if event in ('closed-empty-appearance-20261101T223858Z','closed-later-empty','closed-capture-20261102T001056Z'):return 'closed-empty-static'
    return event


CALIBRATION={'hatch-cycle-three','bike-and-person','night-open-interior-dim','night-closed-cycle','commissioning'}
EVALUATION={'night-flicker-cycle','hatch-cycle-four','recent-v16-morning-clear','closed-dusk-20261102T003819Z','closed-hourly-later','opening-two'}


def main():
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--export',type=Path,required=True);parser.add_argument('--output',type=Path,required=True)
    parser.add_argument('--holdout-group',action='append',default=[],metavar='NAME',
                        help='Force an entire canonical event group into evaluation; repeat for multiple groups.')
    args=parser.parse_args();raw=args.export.read_bytes();rows=[json.loads(line) for line in raw.splitlines()]
    holdout_groups=set(args.holdout_group)
    seen=set();items=[];counts=defaultdict(Counter)
    for row in rows:
        if row['id'] in seen:raise ValueError('Duplicate original.')
        seen.add(row['id']);path=Path(row['image_path']);sha=hashlib.sha256(path.read_bytes()).hexdigest()
        if sha!=row['id']:raise ValueError('Original image hash mismatch.')
        group=event_group(row['event_id'])
        split='evaluation' if group in holdout_groups else 'calibration' if group in CALIBRATION else 'evaluation' if group in EVALUATION else 'fit'
        label=row['door_state'] if row['door_state'] in ('open','closed') else 'unknown'
        item={**row,'path':str(path.resolve()),'image_sha256':sha,'group':group,'split':split,
              'door_label':label,'door_eligible':row['review_status']=='reviewed' and (row['width'],row['height'])==(720,1280),
              'clearance_eligible':row['review_status']=='reviewed' and row['door_state']=='open' and row['clearance'] in ('clear','blocked')}
        items.append(item);counts[split][row['door_state']+'/'+row['clearance']]+=1
    missing=holdout_groups-{r['group'] for r in items}
    if missing:raise ValueError('Requested holdout groups do not exist after canonical event mapping: '+', '.join(sorted(missing)))
    payload={'schema_version':1,'frozen_at':datetime.now(timezone.utc).isoformat(),'export_sha256':hashlib.sha256(raw).hexdigest(),
             'split_policy':'Fixed event groups declared before fitting; all photometric derivatives inherit their original split. Later hourly Closed block and complete night flicker cycle excluded from fitting/calibration.',
             'limits':['Existing project images have been inspected before; evaluation is withheld from this CNN fit, not a new blind real-world test.','No reserved future 120-case bank accessed.','No synthetic assumed-depth obstacles used for CNN fitting.'],
             'counts':{key:dict(value) for key,value in counts.items()},'items':items}
    if holdout_groups:
        payload['holdout_groups']=sorted(holdout_groups)
        payload['split_policy']+=' Requested complete event groups are forced into evaluation before counts are computed.'
    args.output.parent.mkdir(parents=True,exist_ok=True)
    with args.output.open('x',encoding='utf-8') as f:json.dump(payload,f,indent=2)
    print(json.dumps({'counts':payload['counts'],'groups':{split:sorted({r['group'] for r in items if r['split']==split}) for split in counts}},indent=2))


if __name__=='__main__':main()
