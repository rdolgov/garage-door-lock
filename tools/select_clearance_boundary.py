"""Select the smallest fitting-admissible boundary with paired event non-regression.

No learned weights change. This is consumed development calibration; full image,
quality, sequence, lighting and Pi replay gates are still required for deployment.
"""
import argparse
import copy
from datetime import datetime,timezone
import hashlib
import json
from pathlib import Path


def select_boundary(experiments,boundaries):
    paired={r['thresholds']['clear_max']:r for r in boundaries}
    eligible=[]
    for experiment in experiments:
        limits=experiment['thresholds'];row=paired.get(limits['clear_max'])
        if (experiment.get('admissible') is True and row and row['thresholds']==limits
                and row.get('fitting_admissible') is True
                and row['comparison'].get('no_new_obstacle_misses') is True
                and row['comparison'].get('clear_coverage_not_reduced') is True):
            eligible.append(experiment)
    if not eligible:raise ValueError('No admissible boundary preserves paired obstacle and clear coverage.')
    return min(eligible,key=lambda row:row['thresholds']['clear_max'])


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    for name in ('source-model','source-report','paired-report','baseline-model','output'):
        parser.add_argument('--'+name,type=Path,required=True)
    args=parser.parse_args()
    if args.output.exists():raise ValueError('Preserve prior artifacts; choose a new output directory.')
    raw=args.source_model.read_bytes();report_raw=args.source_report.read_bytes()
    model=json.loads(raw);report=json.loads(report_raw);paired=json.loads(args.paired_report.read_bytes())
    if hashlib.sha256(raw).hexdigest()!=report['model_sha256']:raise ValueError('Source model/report checksum differs.')
    if hashlib.sha256(report_raw).hexdigest()!=paired['candidate_report_sha256']:raise ValueError('Paired report describes another candidate.')
    if hashlib.sha256(args.baseline_model.read_bytes()).hexdigest()!=paired['baseline_model_sha256']:raise ValueError('Paired baseline checksum differs.')
    if paired['manifest_sha256']!=report['training']['manifest_sha256']:raise ValueError('Frozen manifests differ.')
    selected=select_boundary(report['experiments'],paired['boundaries'])
    comparison=next(r['comparison'] for r in paired['boundaries'] if r['thresholds']==selected['thresholds'])
    evidence={'source_model_sha256':hashlib.sha256(raw).hexdigest(),
        'paired_report_sha256':hashlib.sha256(args.paired_report.read_bytes()).hexdigest(),
        'automatic_thresholds':model['thresholds'],'selected_thresholds':selected['thresholds'],
        'method':'Smallest existing fitting-admissible boundary with no new held-event obstacle misses and no reduction in held-event Clear coverage.',
        'paired_comparison':comparison,'limitation':'Consumed development calibration, not independent accuracy.'}
    model=copy.deepcopy(model);model['thresholds']=selected['thresholds'];model['training']['boundary_selection']=evidence
    model['model_id']=args.output.name+'-'+datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')
    args.output.mkdir(parents=True);target=args.output/'refit-all-model.json'
    target.write_text(json.dumps(model,separators=(',',':'),allow_nan=False)+'\n',encoding='utf-8')
    report['automatic_selection']=report['selection'];report['selection']=selected;report['model_id']=model['model_id'];report['training']=model['training'];report['model_sha256']=hashlib.sha256(target.read_bytes()).hexdigest();report['all_checks_passed']=True;report['deployment_approved']=False
    for name,node in report['evaluations'].items():
        metric_key={'fit_all_replay_in_sample':'recorded','fit_photo_replay_in_sample':'fitted','event_cross_validation':'cross_validation','event_cross_validation_photos':'cross_validation_photos'}[name]
        node['metrics']=selected[metric_key]
        for row in node.get('predictions',[]):
            row['state']='open_clear' if row['blocked_score']<=model['thresholds']['clear_max'] else 'open_blocked' if row['blocked_score']>=model['thresholds']['blocked_min'] else 'unknown'
    (args.output/'training-report.json').write_text(json.dumps(report,indent=2)+'\n',encoding='utf-8')
    print(json.dumps({'model_id':model['model_id'],'sha256':report['model_sha256'],'evidence':evidence}))


if __name__=='__main__':main()
