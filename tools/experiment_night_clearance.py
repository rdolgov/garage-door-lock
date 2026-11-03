"""Compare deeper compatible forests using a verified reviewed-feature cache.

All event cross-validation and source-transform results are development data.
No camera, model deployment, or reserved test bank is accessed.
"""
import argparse
from collections import Counter
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import sys
import time

import numpy as np
import PIL
from sklearn.ensemble import ExtraTreesClassifier
from sklearn.model_selection import GroupKFold

ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT),str(ROOT/'capture_service')]
from spatial_clearance import SpatialClearanceClassifier, extract_features
from tools.train_reviewed_clearance import event_class_weights, predictions, reviewed_open_rows, runtime_scores
from tools.train_spatial_clearance import export_model, metrics


def model_for(trees, depth):
    return ExtraTreesClassifier(n_estimators=trees,max_depth=depth,min_samples_leaf=1,
        max_features=.25 if trees==80 else .5,n_jobs=4,random_state=17)


def obstacle_cost_weights(weights, labels, blocked_cost):
    """Apply a fitting loss cost after event/class balancing, never at inference."""
    if not np.isfinite(blocked_cost) or blocked_cost < 1:
        raise ValueError('Blocked training cost must be finite and at least one.')
    return weights*np.where(labels==1,blocked_cost,1.)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--manifest',type=Path,required=True)
    parser.add_argument('--cache',type=Path,required=True)
    parser.add_argument('--output',type=Path,required=True)
    parser.add_argument('--trees',type=int,choices=(80,128),required=True)
    parser.add_argument('--depth',type=int,default=18)
    parser.add_argument('--blocked-cost',type=float,default=1.,help='Training-only obstacle loss multiplier after event/class balancing; does not change runtime thresholds.')
    args=parser.parse_args(); started=time.monotonic()
    if not np.isfinite(args.blocked_cost) or args.blocked_cost < 1:
        parser.error('--blocked-cost must be finite and at least one.')
    if PIL.__version__!='10.2.0':raise ValueError('Use the Pi-compatible Pillow10.2.0 profile.')
    if (args.output/'refit-all-model.json').exists():raise ValueError('Preserve existing experiments; choose a new output directory.')
    raw=args.manifest.read_bytes(); document=json.loads(raw); rows=reviewed_open_rows(document)
    cache_report=args.cache/'feature-cache-report.json'
    if not cache_report.exists():cache_report=args.cache/'training-report.json'
    previous=json.loads(cache_report.read_text())
    if previous['training']['manifest_sha256']!=hashlib.sha256(raw).hexdigest():raise ValueError('Feature cache has a different frozen manifest.')
    if previous['training']['preprocessing_environment']['pillow']!=PIL.__version__:raise ValueError('Feature cache preprocessing differs.')
    with np.load(args.cache/'fitting-features.npz') as stored:x,y,base_weights=stored['x'],stored['y'],stored['weights']
    provenance=json.loads((args.cache/'augmentation-provenance.json').read_text())
    if len(x)!=len(provenance) or len(y)!=len(x):raise ValueError('Feature cache/provenance dimensions differ.')
    original=np.asarray([next(i for i,p in enumerate(provenance) if p['source_id']==r['id'] and p['augmentation']=='original') for r in rows])
    # Recompute every real source feature before accepting a prior cache.
    for row,index in zip(rows,original):
        if not np.allclose(x[index],extract_features(Path(row['path']).read_bytes()),rtol=0,atol=1e-12):
            raise ValueError('Feature cache does not reproduce the current real JPEG: '+row['filename'])
    index_by_id={r['id']:i for i,r in enumerate(rows)}
    source_indices=np.asarray([index_by_id[p['source_id']] for p in provenance])
    evaluate=np.asarray([p['augmentation']!='assumed_depth_occlusion' for p in provenance])
    events=np.asarray([r['event_id'] for r in rows]); targets=np.asarray([r['expected_state']=='open_blocked' for r in rows])
    scores=np.full(len(y),np.nan);fold_info=[]
    for fold,(train,valid) in enumerate(GroupKFold(n_splits=4).split(np.zeros(len(rows)),targets,events)):
        fit_mask=np.isin(source_indices,train);test=np.isin(source_indices,valid)&evaluate
        mean=x[fit_mask].mean(0);scale=np.maximum(x[fit_mask].std(0),.05)
        weights=event_class_weights([p for p,used in zip(provenance,fit_mask) if used],base_weights[fit_mask])
        weights=obstacle_cost_weights(weights,y[fit_mask],args.blocked_cost)
        model=model_for(args.trees,args.depth).fit((x[fit_mask]-mean)/scale,y[fit_mask],sample_weight=weights)
        scores[test]=model.predict_proba((x[test]-mean)/scale)[:,1]
        fold_info.append({'fold':fold,'train_events':sorted(set(events[train])),'validation_events':sorted(set(events[valid]))})
    weights=event_class_weights(provenance,base_weights);mean=x.mean(0);scale=np.maximum(x.std(0),.05)
    weights=obstacle_cost_weights(weights,y,args.blocked_cost)
    model=model_for(args.trees,args.depth).fit((x-mean)/scale,y,sample_weight=weights)
    training={'manifest':str(args.manifest.resolve()),'manifest_sha256':hashlib.sha256(raw).hexdigest(),
        'preprocessing_environment':previous['training']['preprocessing_environment'],
        'verified_cache_source':str(args.cache.resolve()),'cache_sha256':hashlib.sha256((args.cache/'fitting-features.npz').read_bytes()).hexdigest(),
        'trainer_sha256':hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
        'selected_kind':'ExtraTrees','trees':args.trees,'depth':args.depth,'min_samples_leaf':1,'blocked_training_cost':args.blocked_cost,
        'lighting_profile':previous['training'].get('lighting_profile','baseline'),
        'lighting_weight':previous['training'].get('lighting_weight',1.),
        'augmentation_counts':dict(Counter(p['augmentation'] for p in provenance)),
        'real_fit_counts':dict(Counter(r['expected_state'] for r in rows)),
        'weight_policy':'Equal event/class mass; all derivatives stay in the source event fold.',
        'fit':'All reviewed open sources and their fitting augmentations. All calibration checks are consumed development evidence.'}
    provisional=export_model(model,'forest',mean,scale,{'clear_max':.05,'blocked_min':.5},training)
    runtime=SpatialClearanceClassifier.from_dict(provisional);fitted=runtime_scores(runtime,x)
    choices=[]
    for cutoff in (.01,.02,.03,.04,.05,.06,.0625,.075,.1,.125,.15,.2,.25,.3):
        thresholds={'clear_max':cutoff,'blocked_min':cutoff+1e-6}
        fit=metrics(y[evaluate],fitted[evaluate],**thresholds)
        real=metrics(targets,fitted[original],**thresholds)
        cv=metrics(targets,scores[original],**thresholds)
        cv_photo=metrics(y[evaluate],scores[evaluate],**thresholds)
        admissible=fit['false_clear']==0 and real['clear_accepted']==len(rows)-int(targets.sum()) and fit['clear_accepted']>=.95*fit['clear_count']
        objective=(not admissible,cv['false_clear'],cv_photo['false_clear'],-cv['clear_accepted'],-cv_photo['clear_accepted'])
        choices.append({'thresholds':thresholds,'admissible':admissible,'objective':objective,'fitted':fit,'recorded':real,'cross_validation':cv,'cross_validation_photos':cv_photo})
    selected=min(choices,key=lambda c:c['objective']);provisional['thresholds']=selected['thresholds']
    provisional['model_id']=args.output.name+'-'+datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')
    provisional['training']['selection_policy']='Require zero fitting-transform false clear, all real clear accepted and >=95% fitting-transform clear coverage; then compare held-event development errors.'
    provisional['training']['assertive_policy']='For a confirmed open, supported view, the calibrated decision boundary separates clear from not-clear; only an extremely narrow numerical band remains uncertain.'
    limitation=['The same location/session is shared. Whole-event CV selects thresholds and is not independent validation.',
        'New night scenes include only two real person obstructions; no new nighttime raised-hatch examples.',
        'Assumed-depth synthetic fitting occlusions are not physical clearance measurements.']
    provisional['training']['limitations']=limitation
    args.output.mkdir(parents=True,exist_ok=True);path=args.output/'refit-all-model.json';path.write_text(json.dumps(provisional,separators=(',',':'),allow_nan=False)+'\n')
    report={'model_id':provisional['model_id'],'training':provisional['training'],'selection':selected,'experiments':choices,
        'folds':fold_info,'all_checks_passed':selected['admissible'],'model_sha256':hashlib.sha256(path.read_bytes()).hexdigest(),
        'evaluations':{'fit_all_replay_in_sample':{'metrics':selected['recorded'],'predictions':predictions(rows,fitted[original],selected['thresholds'])},
            'fit_photo_replay_in_sample':{'metrics':selected['fitted']},
            'event_cross_validation':{'metrics':selected['cross_validation'],'predictions':predictions(rows,scores[original],selected['thresholds'])},
            'event_cross_validation_photos':{'metrics':selected['cross_validation_photos']}},
        'limitations':limitation,'elapsed_seconds':time.monotonic()-started}
    (args.output/'training-report.json').write_text(json.dumps(report,indent=2));print(json.dumps({k:report[k] for k in ('model_id','model_sha256','all_checks_passed','selection','elapsed_seconds')}),flush=True)
    if not selected['admissible']:raise SystemExit('No admissible calibrated boundary; do not deploy.')


if __name__=='__main__':main()
