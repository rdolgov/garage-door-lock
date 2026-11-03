"""Curate a completed local experiment ledger without model bytes or queue leases."""
import argparse
from datetime import datetime,timezone
import hashlib
import json
from pathlib import Path
import sys

ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from tools.audit_mobilenet import summarize


def read(path):return json.loads(path.read_bytes())
def sha(path):return hashlib.sha256(path.read_bytes()).hexdigest()


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    for name in ('run-directory','audit-directory','decision','output'):parser.add_argument('--'+name,type=Path,required=True)
    parser.add_argument('--ledger-id',default='garage-gpu-experiment-ledger-v27')
    args=parser.parse_args();plan=read(args.run_directory/'plan.json');run=read(args.run_directory/'parallel/run-report.json');decision=read(args.decision)
    if run['plan_sha256']!=sha(args.run_directory/'plan.json') or not run['all_training_jobs_passed']:
        raise ValueError('The complete training receipt must match this frozen plan.')
    gpu=read(args.run_directory/'gpu-runtime.json');trials=[];evaluations={};sources={}
    for spec in plan['trials']:
        report_path=ROOT/spec['output']/'training-report.json';report=read(report_path);training=report['training']
        history=next(row for row in report['history'] if row['epoch']==training['selected_epoch'])
        trials.append({'trial':spec['id'],'parameters':spec['parameters'],'selected_epoch':training['selected_epoch'],
            **{key:training[key] for key in ('architecture','encoder_parameters','input_pixels_per_assessment','embedding_count') if key in training},
            'encoder_fine_tuned':training['encoder_fine_tuned'],'calibration_argmax_correct':history['calibration_correct'],
            'calibration_loss':history['calibration_loss'],'peak_gpu_allocated_mib':training['peak_gpu_allocated_mib'],
            'torch_onnx_max_logit_error':report['torch_onnx_max_logit_error']})
        sources[spec['id']+'_training']=sha(report_path)
    for file in sorted(args.audit_directory.glob('*.json')):
        audit=read(file)
        if not all(key in audit for key in ('models','results','summary')):continue
        sources[file.stem]=sha(file)
        candidate=audit['results']['candidate']
        final='final' in file.stem
        scope='Final all-Open-source refit; original replay overlaps fitting.' if final else 'See the frozen plan for matched fitting sources and the component changed in each experiment.'
        evaluations[file.stem+'_originals']={'predictions':[r for r in candidate if r['state']!=r['expected']],'metrics':summarize(candidate),
            'kind':'in_sample' if final else 'development','scope':'Metrics cover all common frozen originals; case list shows label disagreements only. Fitting and consumed events are included. '+scope+' Not independent accuracy.'}
        if audit['lighting'].get('candidate'):
            evaluations[file.stem+'_lighting']={'metrics':audit['lighting_summary']['candidate'],'kind':'regression',
                'scope':'Consumed common lighting grid; conditional clearance. Compare accepted Clear views and missed obstacles together.'}
        if audit['banks'].get('candidate'):
            evaluations[file.stem+'_obstacle_bank']={'predictions':[r for r in audit['banks']['candidate'] if r['state']!=r['expected']],'metrics':audit['bank_summary']['candidate'],
                'kind':'regression','scope':'Metrics cover the full consumed synthetic bank; case list shows label disagreements only. No future reserved cases or new physical measurements.'}
    duration=(datetime.fromisoformat(run['finished_at'])-datetime.fromisoformat(run['started_at'])).total_seconds()
    samples=[json.loads(line)['machine_wide_gpu_sample'].split(', ') for line in (args.run_directory/'parallel/gpu-samples.jsonl').read_text().splitlines()]
    limits=[*decision.get('limitations',[]),'Calibration argmax scores are not gated operational accuracy.',
        'All historical Open events and synthetic banks are consumed development data. Final all-source refits overlap fitting.',
        'The new Closed hourly photo remains outside fitting/calibration; it cannot validate open-door obstruction reliability.']
    report={'model_id':args.ledger_id,'trained_at':run['finished_at'],
        'training':{'gpu':gpu['gpu'],'torch':gpu['torch'],'cuda_runtime':gpu['cuda_runtime'],
            'parallel_workers':run['max_parallel'],'training_export_jobs':len(trials),'training_export_jobs_seconds':round(duration,3),
            'selection_outcome':decision.get('outcome','See the recorded selection decision.'),
            'peak_sampled_machine_gpu_utilization_percent':max(float(s[1]) for s in samples),
            'veto_trial_parameters':read(args.run_directory/'guard-protocol.json')['guard_trials'],
            'trials':trials,'selection_decision':decision,'limitations':limits},
        'evaluations':evaluations,'limitations':limits,'source_hashes':{**sources,'plan':sha(args.run_directory/'plan.json'),
            'run':sha(args.run_directory/'parallel/run-report.json'),'decision':sha(args.decision)}}
    args.output.mkdir(parents=True,exist_ok=True)
    (args.output/'training-report.json').write_text(json.dumps(report,indent=2,allow_nan=False)+'\n',encoding='utf-8')
    print(json.dumps({'report':str(args.output/'training-report.json'),'trials':len(trials),'evaluations':len(evaluations)}))


if __name__=='__main__':main()
