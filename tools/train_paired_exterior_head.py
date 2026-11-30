"""Fit a paired exterior-appearance head without changing the active warning head."""
import argparse
from collections import Counter
from pathlib import Path
import math
import sys

import numpy as np
import torch
from torch.nn import functional as F

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from tools import train_active_scene_head as train

RECIPES={
    'matched-margin': (600,.003,1.0,2.,(.6,.9,1.15,1.4,.40,.45,1.,1.25,.50,.85,1.4,1.6)),
    'hard-matched': (900,.003,2.4,4.,(.6,.9,1.15,1.4,.40,.45,1.,1.25,.50,.85,1.4,1.6)),
    'all-cells': (750,.004,1.8,3.,(1.,)*12),
    'doorway-cells': (900,.002,2.,3.,(.18,.80,1.5,2.,.08,.16,1.,1.3,.4,.75,1.5,2.)),
    'floor-cells': (850,.002,2.,4.,(.17,.25,1.5,2.,.08,.10,.6,.9,.22,.48,1.6,2.5)),
    'high-strict': (1050,.002,3.4,5.,(.25,.47,1.4,1.8,.10,.20,.65,1.,.25,.60,1.5,2.3)),
}


def select_and_fit(doc, report, wide, features, lighting, *, lighting_scope=False):
    index = {r['sha256']:r for r in report['rows']}
    originals = [r for r in doc['rows'] if r['split'] in ('fit','calibration','test','morning') and r['expected']!='closed']
    pair_fit = [r for r in doc['rows'] if r['split']=='paired_fit']
    targets = [r for r in originals if r['event']==doc['opening'] and r['split']=='fit' and r['expected']=='open_clear']
    old_fit = [r for r in originals if r['split']=='fit' and r not in targets]
    old_cal = [r for r in originals if r['split']=='calibration']
    target_keys = {r['sha256'] for r in targets}
    old_wide = [r for r in wide if r['sha256'] not in target_keys]
    if not torch.cuda.is_available():
        raise ValueError('Expected the desktop NVIDIA GPU.')
    if not targets or not pair_fit:
        raise ValueError('The fitting event must include verified Clear scenes and paired obstacle probes.')
    torch.manual_seed(20261130)
    device = 'cuda'
    X = torch.as_tensor(features,device=device)
    def pick(rows):
        return X[[index[r['sha256']]['index'] for r in rows]]
    active_f = [r for r in old_fit if index[r['sha256']]['index'] is not None]
    active_cal = [r for r in old_cal if index[r['sha256']]['index'] is not None]
    pos = pick(targets)
    pair = pick(pair_fit)
    parents = X[[index[r['parent']]['index'] for r in pair_fit]]
    real = pick(active_f)
    cal = pick(active_cal)
    sign = torch.tensor([1. if r['expected']=='open_clear' else -1. for r in active_f],device=device)
    exp_cal = torch.tensor([1. if r['expected']=='open_clear' else -1. for r in active_cal],device=device)
    views = torch.tensor(lighting[[index[r['sha256']]['lighting_index'] for r in targets],1:],device=device).flatten(0,1)
    spread = real.std(0).clamp_min(.11)
    center = real.mean(0)
    neg_cal = exp_cal<0
    # Exact observed originals set target support. Pair probes, held originals
    # and historical wide banks are used only after all models are fitted.
    full_fits = []
    for name,(epochs,lr,pair_weight,raw_gate,spatial) in RECIPES.items():
        prior = torch.tensor(spatial,dtype=torch.float32,device=device).sqrt().repeat_interleave(1920)
        scale = prior/spread
        zpos,zpair,zparents,zreal,zcal,zlight = ((v-center)*scale for v in (pos,pair,parents,real,cal,views))
        w = torch.nn.Parameter(torch.zeros((1,features.shape[1]),device=device))
        b = torch.nn.Parameter(torch.zeros(1,device=device))
        optimizer = torch.optim.AdamW([w,b],lr=lr,weight_decay=.033)
        scheduler = torch.optim.lr_scheduler.CosineAnnealingLR(optimizer,epochs,eta_min=lr/18)
        def f(z):
            return F.linear(z,w,b)[:,0]
        best=(math.inf,0,None)
        for ep in range(epochs):
            xp,xn,xh,xi = f(zpos),f(zpair),f(zreal),f(zlight)
            risk = F.softplus(2.5+xn)
            margin = F.softplus(4.5-(f(zparents)-xn))
            far = F.softplus(2.-sign*xh)
            clear_ce = F.softplus(3.-xp)
            loss = (2.4*clear_ce.mean()+.55*clear_ce.max()+.36*F.softplus(1.-xi).mean()
                    +pair_weight*(.65*risk.mean()+.35*risk.topk(24).values.mean()+.36*margin.mean())
                    +.80*far[sign<0].mean()+.34*far[sign>0].mean()+.12*w.square().sum())
            optimizer.zero_grad(set_to_none=True)
            loss.backward()
            optimizer.step()
            scheduler.step()
            if ep%10==0 or ep==epochs-1:
                with torch.no_grad():
                    score = f(zcal)
                    vloss = F.softplus(-score*exp_cal).mean().item()
                    sep = f(zpos).min().item()-max(f(zpair).max().item(),score[neg_cal].max().item())
                    criterion = vloss+4.*max(.20-sep,0.)
                    if criterion<best[0]:
                        params = (w*scale).detach()
                        bias = (b-(params@center)).detach()
                        best = (criterion,ep+1,(params.cpu().numpy()[0],float(bias.item()),vloss,sep))
        ww,bb,val,sep = best[2]
        weight = torch.tensor(ww,device=device)
        with torch.no_grad():
            p = (pos@weight+bb).cpu().numpy()
            n = (pair@weight+bb).cpu().numpy()
            c = (cal[neg_cal]@weight+bb).cpu().numpy()
        low,high = float(p.min()),float(max(n.max(),c.max()))
        # The selection policy preserves the gaps found on fitted negatives.
        # Require genuine logit margin and select agreement with local scope.
        support = (prior/spread).cpu().numpy()
        centers = pos.cpu().numpy()
        full_fits.append(dict(name=name,epochs=epochs,epoch=best[1],loss=float(val),separation=float(sep),
                              min_clear=low,max_cal_obstacle=high,raw_margin_pad=raw_gate,
                              metric=support,centers=centers,weights=ww,bias=bb))
        print(name,'calibration CE',round(val,4),'fit margin',round(sep,4),'epoch',best[1],flush=True)
    scores = []
    original_blocked = [r for r in targets if index[r['sha256']]['state']=='open_blocked']
    if not original_blocked:
        raise ValueError('The reviewed fitting event has no active false warnings to correct.')
    rows = [r for r in doc['rows'] if index[r['sha256']]['index'] is not None]
    incident_guards = tuple(r for r in rows if r['split']=='incident_control')
    other_rows = [r for r in rows if r['sha256'] not in target_keys]
    controls = other_rows+old_wide
    fit_points = pick(targets)
    light_rows = [r for r in other_rows if r['split']=='lighting_probe']
    light_keys = {r['sha256'] for r in light_rows}
    tune_lighting = {r['sha256'] for r in light_rows if r.get('effect') in ('dark-outside','bright-outside')}
    for arm in full_fits:
        vector = torch.tensor(arm['weights'],device=device)
        metric = torch.tensor(arm['metric'],device=device)
        values = (X@vector+arm['bias']).cpu().numpy()
        # Use input features expected to be stable in the scene. The norm scope
        # remains fitted on the current opening and earlier calibration only.
        if lighting_scope:
            scopes = [('real',fit_points),('real-with-fit-lighting',torch.cat((fit_points,views),dim=0))]
        else:
            scopes = [('real',fit_points)]
        for scope_name,centers_gpu in scopes:
            widths=(256,768,1536,4096) if scope_name=='real' else (256,768,1536)
            scores.extend(scope_sweep(arm,report,controls,targets,other_rows,original_blocked,active_cal,index,
                                      vector,metric,values,X,centers_gpu,scope_name,widths,light_keys,tune_lighting))
    return scores, full_fits, index, targets, incident_guards


def scope_sweep(arm,report,controls,targets,other_rows,original_blocked,active_cal,index,
                vector,metric,values,X,centers,scope_name,widths,light_keys,tune_lighting):
    scores=[]
    target_keys={r['sha256'] for r in targets}
    for width in widths:
        selected = torch.topk(vector.abs()/metric.clamp_min(.03),width).indices
        distance = torch.cdist(X[:,selected]*metric[selected],centers[:,selected]*metric[selected]).min(1).values
        dist = (distance / math.sqrt(width)).cpu().numpy()
        cal_pos = [r for r in active_cal if r['expected']=='open_clear' and index[r['sha256']]['state']=='open_clear']
        fit_dist = float(max(dist[index[r['sha256']]['index']] for r in targets))
        scope_anchor = float(np.percentile([dist[index[r['sha256']]['index']] for r in cal_pos],10))
        margin_sources = [index[r['sha256']] for r in original_blocked if not index[r['sha256']].get('reviewable_floor_veto')]
        weakest_raw = min((rec['logits'][1]-rec['logits'][2] for rec in margin_sources), default=0.)
        floor = float(weakest_raw-arm['raw_margin_pad'])
        for radius in (.09,.18,min(.32,scope_anchor*.55),min(.55,scope_anchor*.76)):
            if radius <= fit_dist:
                continue
            for cutoff in (arm['min_clear']-.55,arm['min_clear']-.22):
                ready = {}
                for rec in report['rows']:
                    i = rec['index']
                    if i is not None and rec['state']=='open_blocked' and not rec['veto'] and values[i]>=cutoff and dist[i]<=radius:
                        if rec.get('reviewable_floor_veto') or rec['logits'][1]-rec['logits'][2]>=floor:
                            ready[rec['sha256']] = True
                fails = Counter()
                for row in controls:
                    if row['sha256'] in ready and row['expected']!='open_clear':
                        fails[row.get('split','wide')]+=1
                success = sum(r['sha256'] in ready or index[r['sha256']]['state']=='open_clear' for r in targets)
                support_count = sum(r['sha256'] in ready for r in other_rows if r['expected']=='open_clear' and
                                    r['split'] in ('test','morning'))
                scores.append({
                    'arm':arm['name'],'scope':scope_name,'width':width,'radius':float(radius),'cutoff':float(cutoff),'floor':floor,
                    'recovered':int(success),'new_nonclear_to_clear':dict(fails),'new_held_clear':support_count,
                    'old_changes':len(ready.keys()-target_keys-light_keys),'loss':arm['loss'],'ready':sorted(ready),
                    'lighting_tune_improved':len(ready.keys() & tune_lighting),
                    'lighting_final_improved':len(ready.keys() & (light_keys-tune_lighting)),
                    'indices':selected.cpu().numpy()})
    return scores


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--run', type=Path, required=True, help='Frozen dataset and feature-cache directory')
    parser.add_argument('--prior-regressions', type=Path, required=True, help='Frozen historical regression rows')
    parser.add_argument('--lighting-scope',action='store_true',
                        help='Try training-only lighting vectors as scope anchors and rank on development lights')
    args = parser.parse_args()
    run = args.run
    doc = train.read(run/'dataset.json')
    embedded = train.read(run/'embeddings.json')
    assert train.digest((run/'dataset.json').read_bytes())==embedded['dataset_sha256']
    past = train.read(args.prior_regressions)
    with np.load(run/'embeddings.npz') as data:
        scores,arms,index,targets,guard = select_and_fit(doc,embedded,past,data['features'],data['light'],lighting_scope=args.lighting_scope)
        aug=data['light'][[index[r['sha256']]['lighting_index'] for r in targets],1:]
        aug=aug.reshape(-1,data['features'].shape[1])
    ordered = sorted(scores,key=lambda r:(sum(r['new_nonclear_to_clear'].values()),-r['recovered'],r['old_changes'],
                                         -r['lighting_tune_improved'],r['loss'],-r['radius']))
    def serialize(row):
        return {k:v for k,v in row.items() if k not in ('indices','ready')}
    fitting = {'fitting_scene_count':len(targets),'device':torch.cuda.get_device_name(),
               'recipes':[{k:v for k,v in arm.items() if k not in ('metric','centers','weights')} for arm in arms],
               'candidates':[serialize(row) for row in ordered],
               'historic_checks':len(past),'control_ids':[r['pi_id'] for r in guard],
               'masked_targets':[r['pi_id'] for r in targets if index[r['sha256']]['veto']]}
    winner=next((r for r in ordered if r['recovered']==len(targets)
                 and not r['new_nonclear_to_clear'] and r['old_changes']==0),None)
    if winner:
        fit = next(arm for arm in arms if arm['name']==winner['arm'])
        cols = winner['indices']
        centers=fit['centers'] if winner['scope']=='real' else np.concatenate((fit['centers'],aug))
        np.savez(run/'selected.npz',weights=fit['weights'],bias=fit['bias'],metric=fit['metric'][cols],
                 centers=centers[:,cols],indices=cols,radius=winner['radius'],cutoff=winner['cutoff'],floor=winner['floor'])
        fitting['selected']=serialize(winner) | {'changed':winner['ready']}
    train.write(run/'fitting.json',fitting)
    print('Release candidate',serialize(winner) if winner else None,flush=True)
    print('Best alternatives',[serialize(r) for r in ordered[:5]],flush=True)


if __name__=='__main__':
    main()
