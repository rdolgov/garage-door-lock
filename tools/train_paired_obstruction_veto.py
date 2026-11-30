"""Fit and screen scope-limited obstacle evidence on paired doorway scenes."""
from collections import Counter
import argparse
from hashlib import sha256
from pathlib import Path
import json

import numpy as np
import torch
from torch.nn import functional as F

def read(path):
    return json.loads(path.read_bytes())


def save(path, data):
    with path.open('x', encoding='utf-8') as output:
        json.dump(data, output, indent=2, allow_nan=False)


def plan(data,cache,active):
    by_key={r['sha256']:r for r in cache['rows']}
    pairs=[r for r in data['rows'] if r['split'] in ('paired_fit','paired_probe')]
    clear=[r for r in data['rows'] if r['event']==data['opening'] and r['split']=='fit']
    light=[r for r in data['rows'] if r['split']=='lighting_probe' and r['effect'] in ('dark-outside','bright-outside')]
    elsewhere=[r for r in data['rows'] if r['split']=='fit' and r['event']!=data['opening'] and r['expected']!='closed'
               and by_key[r['sha256']]['index'] is not None]
    cal=[r for r in data['rows'] if r['split']=='calibration' and r['expected']=='open_clear'
         and by_key[r['sha256']]['index'] is not None]
    missed=[r for r in pairs if active[r['sha256']]['state']=='open_clear']
    training=[r for r in pairs if r['split']=='paired_fit']
    counter=Counter(r['kind'] for r in missed)
    if not all((clear, training, missed, cal, elsewhere)):
        raise RuntimeError('Expected reviewed Clear parents, paired fitting inserts, existing misses and earlier reference cases.')
    only_new={r['sha256'] for r in pairs}
    controls=[r for r in cache['rows'] if r['sha256'] not in only_new and active[r['sha256']]['state']=='open_clear'
              and r['index'] is not None]
    def indexes(rows):
        return np.asarray([by_key[r['sha256']]['index'] for r in rows],dtype=np.int64)
    return clear,light,elsewhere,cal,training,missed,controls,indexes,by_key,counter


def models(train_x,parents,positive,older,sign,scale,center,weights):
    old_weights,old_bias=weights
    yield 'existing-paired-score',old_weights,old_bias,None
    positive=(positive-center)*scale
    background=(older-center)*scale
    obstructed=(train_x-center)*scale
    paired_clear=(parents-center)*scale
    torch.manual_seed(20261130)
    dims=train_x.shape[1]
    for name,epochs,lr,penalty,hard in (('contrast',440,.003,.06,.30),('hard-pairs',650,.0016,.14,.65),
                                       ('regularized',740,.0018,.36,.45),('long',950,.0023,.10,.55)):
        w=torch.nn.Parameter(torch.zeros((1,dims),device='cuda'))
        bias=torch.nn.Parameter(torch.zeros(1,device='cuda'))
        optimizer=torch.optim.AdamW((w,bias),lr=lr,weight_decay=.03)
        schedule=torch.optim.lr_scheduler.CosineAnnealingLR(optimizer,epochs,eta_min=lr/15)
        def f(z):
            return F.linear(z,w,bias)[:,0]
        for _ in range(epochs):
            good=f(positive)
            bad=f(obstructed)
            held_score=f(background)
            loss_good=F.softplus(3.75-good)
            loss_bad=F.softplus(3.5+bad)
            paired=F.softplus(5.5-f(paired_clear)+bad)
            anchors=F.softplus(2.0-sign*held_score)
            loss=(loss_good.mean()+hard*loss_good.topk(min(10,len(loss_good))).values.mean()+loss_bad.mean()
                  +hard*loss_bad.topk(min(30,len(loss_bad))).values.mean()+.42*paired.mean()+.18*anchors.mean()
                  +penalty*w.square().sum())
            optimizer.zero_grad(set_to_none=True)
            loss.backward()
            optimizer.step()
            schedule.step()
        with torch.no_grad():
            linear=(w[0]*scale).detach()
            offset=(bias-linear@center).item()
            print(name,'epochs',epochs,'fitting score range',float(good.min()),float(bad.max()),flush=True)
        yield name,linear,offset,epochs


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--run', type=Path, required=True, help='Frozen output directory with frozen.json')
    parser.add_argument('--reference', type=Path, required=True, help='Prior model dataset, cache and decisions directory')
    parser.add_argument('--with-lighting', action='store_true', help='Use additional matched fitting-only exposures')
    args=parser.parse_args()
    run, reference = args.run, args.reference
    output=run/'lighting-fit' if args.with_lighting else run
    if args.with_lighting:
        output.mkdir(exist_ok=False)
    frozen=read(run/'frozen.json')
    if sha256((reference/'dataset.json').read_bytes()).hexdigest()!=frozen['source_dataset_sha256'] or not torch.cuda.is_available():
        raise RuntimeError('Requires the frozen reviewed split and desktop CUDA.')
    dataset=read(reference/'dataset.json')
    cache=read(reference/'embeddings.json')
    active=read(reference/'desktop-predictions.json')
    clear,light,other,cal,training,missed,controls,ix,by_key,counts=plan(dataset,cache,active)
    with np.load(reference/'embeddings.npz') as z:
        x=torch.from_numpy(z['features']).cuda()
        fitting_lights=torch.from_numpy(z['light'][[by_key[r['sha256']]['lighting_index'] for r in clear],1:]).cuda().flatten(0,1)
    with np.load(reference/'selected.npz') as z:
        previous=(torch.from_numpy(z['weights']).cuda(),float(z['bias']))
    origins=x[ix(clear)]
    fit=x[ix(training)]
    pairs=x[[by_key[r['parent']]['index'] for r in training]]
    prior=x[ix(other)]
    validation=x[ix(cal)]
    signs=torch.tensor([1. if r['expected']=='open_clear' else -1. for r in other],device='cuda')
    shift=prior.mean(0)
    std=prior.std(0).clamp_min(.12)
    previous_score=(x@previous[0]+previous[1]).cpu().numpy()
    source_scores={split:[float(previous_score[i]) for i in ix([r for r in missed if r['split']==split])]
                   for split in ('paired_fit','paired_probe')}
    save(output/'diagnosis.json',{
        'old_clear_count':len(missed),'miss_kinds':dict(counts),
        'direct_clear_probability_range':[min(active[r['sha256']]['probabilities'][1] for r in missed),
                                          max(active[r['sha256']]['probabilities'][1] for r in missed)],
        'paired_head_clear_score_range':{k:[min(v),max(v)] for k,v in source_scores.items()},
        'actual_clear_score_range':[float(previous_score[ix(clear)].min()),float(previous_score[ix(clear)].max())],
        'decision_source':'All misses were already direct Open/Clear. The earlier paired score only entered the runtime when amending Blocked to Clear.'})
    # Center matching uses features which stay stable under the 221 generated
    # doorway changes. Earlier clear backgrounds provide a separation reference.
    fit_lighting=torch.cat((origins,x[ix(light)],fitting_lights),dim=0)
    scoped_lights=x[ix(light)]
    if args.with_lighting:
        with np.load(run/'more-light-features.npz') as joined:
            fit=torch.cat((fit,torch.from_numpy(joined['obstacles']).cuda()))
            pairs=torch.cat((pairs,torch.from_numpy(joined['parents']).cuda()))
            fit_lighting=torch.cat((fit_lighting,torch.from_numpy(joined['positives']).cuda()))
    paired_delta=(fit-pairs).square().mean(0).sqrt()
    distinct=(origins.mean(0)-validation.mean(0)).abs()/std
    effect=paired_delta/std
    ranks={'background':distinct/(.10+effect),'stable':1/(.10+effect),
           'mixed':(distinct+.35)/(.12+effect)**.72}
    candidate_metrics=[]
    # Calibrating mild lighting against all-old revisions is separate from model
    # fitting. The held synthetic shape/lighting samples are scored afterwards.
    choices=[('',origins)]
    if args.with_lighting:
        choices.append(('-with-lights',torch.cat((origins,scoped_lights),dim=0)))
    for tag,center_views in choices:
        for metric,rank in ranks.items():
            for width in (128,256,512,1024):
                cols=rank.topk(width).indices
                scale=std[cols].reciprocal().clamp_max(6.)
                ref=center_views[:,cols]
                dist=(torch.cdist(x[:,cols]*scale,ref*scale).min(1).values/np.sqrt(width)).cpu().numpy()
                fit_d=dist[ix(training)]
                radii=np.unique(np.round(np.quantile(fit_d,[.75,.90,.97,1.])+np.array([.065,.09,.12,.15]),4))
                if args.with_lighting:
                    radii=np.unique(np.append(radii,np.quantile(fit_d,[.9,.98])+[.22,.33]))
                candidate_metrics.append((metric+tag,width,cols,scale,ref,dist,radii.tolist()))
    targets=ix(missed)
    fit_target=np.array([r['split']=='paired_fit' for r in missed])
    controls_i=(np.asarray([r['index'] for r in controls],dtype=np.int64))
    current_i=ix(clear)
    results=[]
    winner=None
    for name,w,b,epochs in models(fit,pairs,fit_lighting,prior,signs,std.reciprocal(),shift,previous):
        score=(x@w+b).cpu().numpy()
        minima=float(score[current_i].min())
        thresholds=sorted(set([-1.,0.,1.,2.,3.,3.4,4.,4.5,5.1,5.8,minima-.40,minima-.75]))
        for metric,width,cols,scale,ref,dist,radii in candidate_metrics:
            for radius in radii:
                for cutoff in thresholds:
                    bad=(dist[controls_i]<=radius)&(score[controls_i]<=cutoff)
                    drift=(dist[controls_i]<=radius+.07)&(score[controls_i]<=cutoff+.30)
                    found=(dist[targets]<=radius)&(score[targets]<=cutoff)
                    sturdy=(dist[targets]<=radius-.05)&(score[targets]<=cutoff-.25)
                    row={'head':name,'epochs':epochs,'scope':metric,'scope_dims':width,'radius':radius,'cutoff':cutoff,
                         'new_false_warnings':int(bad.sum()),'near_boundary_controls':int(drift.sum()),
                         'fit_recovered':int((found&fit_target).sum()),'probe_recovered':int((found&~fit_target).sum()),
                         'robust_proxy_recovered':int(sturdy.sum()),'recovered':int(found.sum())}
                    results.append(row)
                    if not (row['new_false_warnings']==0 and row['near_boundary_controls']==0):
                        continue
                    key=(row['recovered'],row['robust_proxy_recovered'],row['probe_recovered'],-width)
                    if not winner or key>winner[0]:
                        winner=(key,row,found,w,b,cols,scale,ref)
    ordered=sorted(results,key=lambda a:(a['new_false_warnings'],a['near_boundary_controls'],-a['recovered'],-a['robust_proxy_recovered']))
    save(output/'sweep.json',{'device':torch.cuda.get_device_name(),'results':ordered,'swept_arms':len(results)})
    if winner is None:
        raise RuntimeError('No stable non-regressing paired obstruction correction qualified.')
    _,row,found,w,b,cols,scale,ref=winner
    select=[r['sha256'] for r,applies in zip(missed,found,strict=True) if applies]
    np.savez(output/'selected.npz',weights=w.cpu().numpy(),bias=b,indices=cols.cpu().numpy(),metric=scale.cpu().numpy(),
             centers=ref.cpu().numpy(),radius=row['radius'],cutoff=row['cutoff'])
    save(output/'selection.json',{**row,'changed_sha256':select,'all_current_misses':len(missed),
          'probe_misses_before':int((~fit_target).sum()),'development_fit_count':len(training),'historical_clear_control_count':len(controls)})
    print(row,flush=True)


if __name__=='__main__':
    main()
