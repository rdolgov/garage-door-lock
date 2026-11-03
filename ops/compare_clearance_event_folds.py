"""Compare an accepted clearance recipe and a refit on identical held events.

The accepted recipe uses its original frozen fitting cache, excluding each held
event. The candidate uses its report's matching whole-event folds. All thresholds
are development selections; these results are not an independent accuracy claim.
"""
import argparse
import hashlib
import json
from pathlib import Path
import sys

import numpy as np
import PIL

ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT),str(ROOT/'capture_service')]
from tools.experiment_night_clearance import model_for
from tools.train_reviewed_clearance import event_class_weights,reviewed_open_rows
from tools.train_spatial_clearance import metrics


def aligned_provenance(provenance,source_events):
    # Reviewers may merge/rename an event after the accepted model was trained.
    # Holding out the current event must still exclude that exact source and all derivatives.
    return [dict(row,event_id=source_events.get(row['source_id'],row['event_id'])) for row in provenance]


def compare_scores(baseline,candidate,baseline_thresholds,candidate_thresholds):
    left={r['id']:r for r in baseline};right={r['id']:r for r in candidate}
    if not left or len(left)!=len(baseline) or len(right)!=len(candidate) or set(left)!=set(right):
        raise ValueError('Both predictions must cover the same unique source IDs.')
    if any(left[key]['expected']!=right[key]['expected'] for key in left):
        raise ValueError('The compared source labels differ.')
    def state(row,limits):
        value=row['blocked_score']
        if not np.isfinite(value) or not 0<=value<=1:raise ValueError('Invalid clearance score.')
        return 'open_clear' if value<=limits['clear_max'] else 'open_blocked' if value>=limits['blocked_min'] else 'unknown'
    labels=np.asarray([left[key]['expected']=='open_blocked' for key in left])
    output={name:metrics(labels,np.asarray([rows[key]['blocked_score'] for key in left]),**limits)
            for name,rows,limits in [('baseline',left,baseline_thresholds),('candidate',right,candidate_thresholds)]}
    added=[key for key in left if left[key]['expected']=='open_blocked'
           and state(right[key],candidate_thresholds)=='open_clear'
           and state(left[key],baseline_thresholds)!='open_clear']
    output.update(new_obstacle_miss_ids=added,no_new_obstacle_misses=not added,
                  clear_coverage_not_reduced=output['candidate']['clear_accepted']>=output['baseline']['clear_accepted'])
    return output


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    for name in ('manifest','candidate-cache','candidate-report','baseline-model','output'):
        parser.add_argument('--'+name,type=Path,required=True)
    args=parser.parse_args()
    if args.output.exists():raise ValueError('Preserve prior evidence; choose a new output path.')
    if PIL.__version__!='10.2.0':raise ValueError('Use Pi-compatible Pillow 10.2.0.')
    raw=args.manifest.read_bytes();rows=reviewed_open_rows(json.loads(raw));candidate=json.loads(args.candidate_report.read_bytes());baseline=json.loads(args.baseline_model.read_bytes())
    if candidate['training']['manifest_sha256']!=hashlib.sha256(raw).hexdigest():raise ValueError('Candidate report has another manifest.')
    current_cache=args.candidate_cache/'fitting-features.npz'
    if hashlib.sha256(current_cache.read_bytes()).hexdigest()!=candidate['training']['cache_sha256']:raise ValueError('Candidate cache checksum differs.')
    prior_cache=Path(baseline['training']['verified_cache_source'])
    if hashlib.sha256((prior_cache/'fitting-features.npz').read_bytes()).hexdigest()!=baseline['training']['cache_sha256']:raise ValueError('Accepted fitting cache checksum differs.')
    with np.load(prior_cache/'fitting-features.npz') as stored:old_x,old_y,old_w=stored['x'],stored['y'],stored['weights']
    old_provenance=json.loads((prior_cache/'augmentation-provenance.json').read_text())
    with np.load(current_cache) as stored:new_x=stored['x']
    new_provenance=json.loads((args.candidate_cache/'augmentation-provenance.json').read_text())
    original={p['source_id']:i for i,p in enumerate(new_provenance) if p['augmentation']=='original'}
    events={r['id']:r['event_id'] for r in rows};scores={};folds=[]
    old_provenance=aligned_provenance(old_provenance,events)
    for split in candidate['folds']:
        held=set(split['validation_events']);train_events=set(split['train_events'])
        if held & train_events:raise ValueError('Candidate event leakage.')
        fit=np.asarray([p['event_id'] not in held for p in old_provenance])
        actual_train={p['event_id'] for p,used in zip(old_provenance,fit) if used}
        if actual_train & held:raise ValueError('Baseline event leakage.')
        test=[r for r in rows if r['event_id'] in held]
        if {p['source_id'] for p,used in zip(old_provenance,fit) if used} & {r['id'] for r in test}:
            raise ValueError('A held source leaked through an older event name.')
        mean=old_x[fit].mean(0);scale=np.maximum(old_x[fit].std(0),.05)
        weights=event_class_weights([p for p,used in zip(old_provenance,fit) if used],old_w[fit])
        estimator=model_for(baseline['training']['trees'],baseline['training']['depth'])
        estimator.fit((old_x[fit]-mean)/scale,old_y[fit],sample_weight=weights)
        values=estimator.predict_proba((new_x[[original[r['id']] for r in test]]-mean)/scale)[:,1]
        for row,value in zip(test,values):
            if row['id'] in scores:raise ValueError('A source is evaluated in multiple folds.')
            scores[row['id']]=float(value)
        folds.append({'fold':split['fold'],'validation_events':sorted(held),'baseline_train_events':sorted(actual_train)})
    if set(scores)!=set(events):raise ValueError('The held events do not cover all current sources.')
    baseline_rows=[{'id':r['id'],'path':r['path'],'expected':r['expected_state'],'event_id':r['event_id'],'blocked_score':scores[r['id']]} for r in rows]
    candidate_rows=candidate['evaluations']['event_cross_validation']['predictions']
    choices=[dict(thresholds=e['thresholds'],fitting_admissible=e['admissible'],comparison=compare_scores(baseline_rows,candidate_rows,baseline['thresholds'],e['thresholds'])) for e in candidate['experiments']]
    report={'scope':__doc__,'baseline_model_sha256':hashlib.sha256(args.baseline_model.read_bytes()).hexdigest(),
            'candidate_report_sha256':hashlib.sha256(args.candidate_report.read_bytes()).hexdigest(),
            'manifest_sha256':hashlib.sha256(raw).hexdigest(),'folds':folds,
            'baseline_predictions':baseline_rows,'candidate_predictions':candidate_rows,'boundaries':choices}
    args.output.parent.mkdir(parents=True,exist_ok=True);args.output.write_text(json.dumps(report,indent=2,allow_nan=False)+'\n')
    print(json.dumps({'boundaries':choices}))


if __name__=='__main__':main()
