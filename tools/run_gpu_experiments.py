"""Run a frozen, bounded set of CUDA training trials under one queue owner.

Does not select thresholds, inspect evaluation images or deploy any model.
Each child has its own output directory and log; GPU samples are machine-wide.
"""
import argparse
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime,timezone
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import time

ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from desktop_review.training_queue import TrainingQueue


def stamp():return datetime.now(timezone.utc).isoformat()


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    for name in ('plan','python','context','output'):parser.add_argument('--'+name,type=Path,required=True)
    parser.add_argument('--max-parallel',type=int,default=3)
    args=parser.parse_args()
    if not 1<=args.max_parallel<=4:raise ValueError('Use one to four concurrent trials.')
    if args.output.exists():raise FileExistsError('Keep existing experiment receipts.')
    plan= json.loads(args.plan.read_bytes());context=json.loads(args.context.read_bytes())
    manifest=Path(plan['manifest']).resolve()
    if hashlib.sha256(manifest.read_bytes()).hexdigest()!=plan['manifest_sha256']:raise ValueError('Frozen plan manifest changed.')
    ids=[r['id'] for r in plan['trials']]
    if len(ids)!=len(set(ids)):raise ValueError('Trial IDs must be unique.')
    args.output.mkdir(parents=True);queue=TrainingQueue(ROOT/'data/desktop-review')
    owner=queue.current()
    if owner is None or owner['id']!=context['queue']['id'] or owner['lease']!=context['queue']['lease']:
        raise ValueError('The experiment coordinator must own the running queue job.')
    source_files=('tools/train_mobilenet.py','tools/train_clearance_embeddings.py','capture_service/mobilenet_head.py')
    frozen_sources={name:hashlib.sha256((ROOT/name).read_bytes()).hexdigest() for name in source_files}
    for name in source_files:
        copy=args.output/'source'/name;copy.parent.mkdir(parents=True,exist_ok=True);copy.write_bytes((ROOT/name).read_bytes())
    def sources_unchanged():return all(hashlib.sha256((ROOT/name).read_bytes()).hexdigest()==digest for name,digest in frozen_sources.items())
    environment={**os.environ,'PYTHONPATH':str(ROOT/'data/pi-preprocessing'),'OMP_NUM_THREADS':'2','MKL_NUM_THREADS':'2'}
    def trial(spec):
        if not sources_unchanged():raise ValueError('Training source changed after the experiment plan was frozen.')
        command=[str(args.python.resolve()),str(ROOT/'tools/train_mobilenet.py'),'--manifest',str(manifest),
                 '--output',str((ROOT/spec['output']).resolve()),'--device','cuda','--cpu-threads','2']
        for key,value in spec['parameters'].items():
            if isinstance(value,bool):
                if value:command.append('--'+key)
            else:command.extend(['--'+key,str(value)])
        record={'id':spec['id'],'started_at':stamp(),'command':command,'parameters':spec['parameters']}
        with (args.output/(spec['id']+'.log')).open('w',encoding='utf-8') as log:
            process=subprocess.Popen(command,cwd=ROOT,env=environment,stdout=log,stderr=subprocess.STDOUT,
                creationflags=subprocess.CREATE_NO_WINDOW if os.name=='nt' else 0)
            record['pid']=process.pid
            (args.output/(spec['id']+'-started.json')).write_text(json.dumps(record,indent=2))
            record['exit_code']=process.wait()
        if not sources_unchanged():record.update(exit_code=-1,error='Training source changed during the experiment.')
        record['finished_at']=stamp()
        (args.output/(spec['id']+'-result.json')).write_text(json.dumps(record,indent=2))
        return record
    started=stamp();report={'started_at':started,'plan_sha256':hashlib.sha256(args.plan.read_bytes()).hexdigest(),
        'manifest_sha256':plan['manifest_sha256'],'source_hashes':frozen_sources,'max_parallel':args.max_parallel,'hardware_actions':False,'installed':False}
    records=[];seen=set()
    with ThreadPoolExecutor(max_workers=args.max_parallel) as executor:
        pending={executor.submit(trial,spec):spec['id'] for spec in plan['trials']}
        while len(records)<len(pending):
            for future,name in pending.items():
                if future.done() and name not in seen:
                    try:record=future.result()
                    except Exception as exc:record={'id':name,'exit_code':-1,'error':str(exc),'finished_at':stamp()}
                    records.append(record);seen.add(name);print(json.dumps(record),flush=True)
            try:
                sample=subprocess.check_output(['nvidia-smi','--query-gpu=timestamp,utilization.gpu,memory.used,power.draw,temperature.gpu','--format=csv,noheader,nounits'],text=True,timeout=10).strip()
                with (args.output/'gpu-samples.jsonl').open('a') as file:file.write(json.dumps({'at':stamp(),'machine_wide_gpu_sample':sample})+'\n')
            except (OSError,subprocess.SubprocessError):pass
            queue.update(owner['id'],owner['lease'],phase='parallel GPU training',
                message=f"RTX 5090 experiment suite: {len(records)}/{len(pending)} trials finished, {sum(r['exit_code']!=0 for r in records)} failed. Up to {args.max_parallel} CUDA workers; each uses the same frozen event split. The live model is unchanged.")
            (args.output/'progress.json').write_text(json.dumps({**report,'updated_at':stamp(),'results':records},indent=2))
            if len(records)<len(pending):time.sleep(5)
    report.update(finished_at=stamp(),results=records,all_training_jobs_passed=all(r['exit_code']==0 for r in records))
    (args.output/'run-report.json').write_text(json.dumps(report,indent=2)+'\n')
    queue.update(owner['id'],owner['lease'],phase='validating GPU trials',message=f"GPU training finished: {sum(r['exit_code']==0 for r in records)}/{len(records)} successful trials. Comparing frozen event and obstacle regressions before any deployment.")
    queue.close()
    if not report['all_training_jobs_passed']:raise SystemExit(1)


if __name__=='__main__':main()
