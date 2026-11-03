"""Test a gradient-only veto using a verified fitting-event feature cache.

Raw grayscale columns are constant during fitting and forbidden in exported
trees. The Pi can use its existing full-vector runtime without a feature change.
"""
import argparse
from datetime import datetime,timezone
import hashlib
import json
from pathlib import Path
import sys

import numpy as np
import PIL
from sklearn.ensemble import ExtraTreesClassifier

ROOT=Path(__file__).resolve().parents[1];sys.path[:0]=[str(ROOT),str(ROOT/'capture_service')]
from spatial_clearance import SpatialClearanceClassifier,extract_features
from tools.feature_masks import gradient_columns
from tools.train_spatial_clearance import export_model,metrics
from tools.train_reviewed_clearance import event_class_weights


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    for name in ('manifest','cache','output'):parser.add_argument('--'+name,type=Path,required=True)
    parser.add_argument('--trees',type=int,choices=(128,256),default=128)
    parser.add_argument('--fit-all-reviewed',action='store_true')
    args=parser.parse_args()
    if args.output.exists():raise FileExistsError('Preserve previous experiments.')
    if PIL.__version__!='10.2.0':raise ValueError('Pi-compatible Pillow 10.2.0 is required.')
    document=json.loads(args.manifest.read_bytes())
    rows=[r for r in document['items'] if r['clearance_eligible'] and (args.fit_all_reviewed or r['split']=='fit')]
    original={r['id']:r for r in rows}
    provenance=json.loads((args.cache/'augmentation-provenance.json').read_bytes())
    if {r['source_id'] for r in provenance}!=set(original):raise ValueError('Cache sources differ from the frozen fitting set.')
    with np.load(args.cache/'fitting-features.npz') as data:x,y,base=data['x'],data['y'],data['weights']
    if len(x)!=len(provenance) or len(y)!=len(x):raise ValueError('Cache rows are inconsistent.')
    for i,p in enumerate(provenance):
        if p['augmentation']!='original':continue
        row=original[p['source_id']];raw=Path(row['path']).read_bytes()
        if hashlib.sha256(raw).hexdigest()!=row['id'] or not np.allclose(extract_features(raw),x[i],rtol=0,atol=1e-12):raise ValueError('Original feature cache changed.')
        if int(y[i])!=int(row['clearance']=='blocked'):raise ValueError('Cached labels differ from current reviews.')
    keep=gradient_columns();x=x.copy();x[:,~keep]=0.
    weights=event_class_weights(provenance,base);mean=x.mean(0);scale=np.maximum(x.std(0),.05)
    estimator=ExtraTreesClassifier(n_estimators=args.trees,max_depth=24,min_samples_leaf=1,max_features=.5,n_jobs=6,random_state=17)
    estimator.fit((x-mean)/scale,y,sample_weight=weights)
    now=datetime.now(timezone.utc).isoformat();training={'architecture':'Gradient-only ExtraTrees veto','trees':args.trees,'depth':24,'min_samples_leaf':1,
        'grayscale_columns_disabled':int((~keep).sum()),'gradient_columns':int(keep.sum()),'fit_originals':len(rows),'fit_examples':len(x),
        'manifest_sha256':hashlib.sha256(args.manifest.read_bytes()).hexdigest(),'cache_sha256':hashlib.sha256((args.cache/'fitting-features.npz').read_bytes()).hexdigest(),
        'feature_mask_source_sha256':hashlib.sha256((ROOT/'tools/feature_masks.py').read_bytes()).hexdigest(),
        'selection':'Predeclared gradient-only feature ablation; fixed veto boundary .3. All later event/lighting/bank comparisons remain development evidence.',
        'limitations':['Fitting excludes evaluation events unless explicit final all-source refit.','Synthetic fitting interventions assume a projected band; no physical depth validation.']}
    payload=export_model(estimator,'forest',mean,scale,{'clear_max':.299999,'blocked_min':.3},training)
    payload['model_id']='gradient-veto-'+now[:26].replace('-','').replace(':','').replace('.','')
    for tree in payload['trees']:
        if any(int(index)>=0 and not keep[int(index)] for index in tree['feature']):raise RuntimeError('A grayscale feature leaked into the exported guard.')
    runtime=SpatialClearanceClassifier.from_dict(payload);sample_indices=np.linspace(0,len(x)-1,min(24,len(x)),dtype=int)
    expected=estimator.predict_proba((x[sample_indices]-mean)/scale)[:,1]
    actual=np.asarray([runtime.score_features(x[i]) for i in sample_indices])
    changed=x[sample_indices].copy();changed[:,~keep]=.93
    invariance=max(abs(runtime.score_features(row)-value) for row,value in zip(changed,actual))
    if np.max(np.abs(expected-actual))>1e-8 or invariance!=0:raise RuntimeError('Export or grayscale invariance check failed.')
    args.output.mkdir(parents=True)
    (args.output/'refit-all-model.json').write_text(json.dumps(payload,separators=(',',':'))+'\n')
    report={'model_id':payload['model_id'],'trained_at':now,'training':training,'export_max_error':float(np.max(np.abs(expected-actual))),
        'grayscale_only_change_max_score_delta':invariance,'fit_metrics':metrics(y,estimator.predict_proba((x-mean)/scale)[:,1],.299999,.3),
        'evaluation_opened':False}
    (args.output/'training-report.json').write_text(json.dumps(report,indent=2)+'\n')
    print(json.dumps(report,indent=2))


if __name__=='__main__':main()
