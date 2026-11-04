"""Append bounded localized lighting derivatives to a verified training cache.

Training-only: no model fitting, runtime changes, labels, partitions or deployment.
Original images and cached rows remain unchanged. All new derivatives inherit
their source label/event; downstream fitting must exclude source events together.
"""
import argparse
from collections import Counter
from datetime import datetime, timezone
import hashlib
from io import BytesIO
import json
from pathlib import Path
import sys

import numpy as np
import PIL
from PIL import Image

ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT),str(ROOT/'capture_service')]
from spatial_clearance import FEATURE_COUNT, extract_features

SEED=20261104
ADDED_WEIGHT=.5
MIN_ATTENUATION=.55
MAX_REFLECTION=.12
MAX_NEW_CLIPPED=.01


def digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def clipping_fraction(original, changed):
    """Count newly fully black/white pixels, including quantization clipping."""
    old=(np.all(original<=0.,axis=2)|np.all(original>=1.,axis=2))
    new=(np.all(changed<=0.,axis=2)|np.all(changed>=1.,axis=2))
    return float(np.mean(new & ~old))


def validate_variant(original, changed):
    if (original.shape!=changed.shape or changed.ndim!=3 or changed.shape[2]!=3
            or not np.isfinite(changed).all() or np.min(changed)<0. or np.max(changed)>1.):
        raise ValueError('Photometric variant has invalid dimensions or values.')
    clipped=clipping_fraction(original, changed)
    if clipped>MAX_NEW_CLIPPED:
        raise ValueError('Photometric variant introduces excessive black/white clipping.')
    return clipped


def localized_variants(image, source_id, seed=SEED):
    """Return four geometry-preserving RGB variants and exact field parameters."""
    original=np.asarray(image.convert('RGB'),dtype=np.float64)/255.
    height,width=original.shape[:2]
    yy,xx=np.indices((height,width),dtype=np.float64)
    xx=(xx+.5)/width;yy=(yy+.5)/height
    token=hashlib.sha256((str(seed)+':'+source_id).encode()).digest()
    rng=np.random.default_rng(int.from_bytes(token[:8],'little'))
    presets=(('sharp_tall',.47,.69,.26,.85,-18.,.006,.38),
             ('sharp_diagonal',.52,.68,.83,.17,24.,.012,.42),
             ('soft_hatch',.65,.62,.38,.58,-34.,.045,.32))
    for name,cx,cy,bw,bh,angle,feather,depth in presets:
        cx+=float(rng.uniform(-.055,.055));cy+=float(rng.uniform(-.05,.05))
        angle+=float(rng.uniform(-9.,9.));depth+=float(rng.uniform(-.025,.025))
        depth=min(1.-MIN_ATTENUATION,depth)
        theta=np.deg2rad(angle)
        u=(xx-cx)*np.cos(theta)+(yy-cy)*np.sin(theta)
        v=-(xx-cx)*np.sin(theta)+(yy-cy)*np.cos(theta)
        distance=np.maximum(np.abs(u)-bw/2,np.abs(v)-bh/2)
        coverage=np.clip(.5-distance/feather,0.,1.)
        attenuation=1.-depth*coverage
        assert float(attenuation.min())>=MIN_ATTENUATION
        changed=original*attenuation[...,None]
        clipped=validate_variant(original,changed)
        spec={'kind':'localized_cast_shadow','name':name,'center':[cx,cy],
              'size':[bw,bh],'angle_degrees':angle,'transition_width_normalized':feather,
              'depth':depth,'minimum_attenuation':float(attenuation.min()),
              'geometry_unchanged':True,'source_dimensions':[width,height],
              'new_clipped_fraction':clipped}
        yield 'cast_shadow_v1_'+name,Image.fromarray(np.uint8(np.rint(changed*255.))),spec
    cx=float(rng.uniform(.43,.70));cy=float(rng.uniform(.54,.78))
    sx=float(rng.uniform(.14,.22));sy=float(rng.uniform(.14,.24))
    strength=float(rng.uniform(.08,MAX_REFLECTION))
    field=np.exp(-.5*(((xx-cx)/sx)**2+((yy-cy)/sy)**2))
    # Roll off toward white rather than clipping an additive bright patch.
    changed=original+strength*field[...,None]*(1.-original)
    clipped=validate_variant(original,changed)
    spec={'kind':'localized_reflection','name':'mild_reflection','center':[cx,cy],
          'sigma':[sx,sy],'strength':strength,'highlight_rolloff':True,
          'geometry_unchanged':True,'source_dimensions':[width,height],
          'new_clipped_fraction':clipped}
    yield 'cast_shadow_v1_mild_reflection',Image.fromarray(np.uint8(np.rint(changed*255.))),spec


def encoded_variants(raw, source_id, seed=SEED):
    with Image.open(BytesIO(raw)) as source:
        original=np.asarray(source.convert('RGB'),dtype=np.float64)/255.
        for name,changed,spec in localized_variants(source,source_id,seed):
            output=BytesIO();changed.save(output,'JPEG',quality=93)
            data=output.getvalue()
            with Image.open(BytesIO(data)) as decoded:
                pixels=np.asarray(decoded.convert('RGB'),dtype=np.float64)/255.
                spec={**spec,'jpeg_quality':93,
                      'encoded_new_clipped_fraction':validate_variant(original,pixels)}
            yield name,data,spec


def source_variants(row, raw, seed=SEED):
    """Lighting never supplies a target: retain the reviewed source's class."""
    if row['door_state']!='open' or row['clearance'] not in ('clear','blocked'):
        raise ValueError('Photometric source must have an Open/Clear or Open/Blocked label.')
    if hashlib.sha256(raw).hexdigest()!=row['id']:
        raise ValueError('Original bytes differ from the source ID.')
    for name,data,spec in encoded_variants(raw,row['id'],seed):
        yield name,data,spec,int(row['clearance']=='blocked')


def append_cache(x, y, weights, additions, labels):
    """Append independent buffers while preserving every prior row exactly."""
    extra_x=np.asarray(additions,dtype=x.dtype)
    extra_y=np.asarray(labels,dtype=y.dtype)
    if len(extra_x)!=len(extra_y) or not set(extra_y.tolist())<={0,1}:
        raise ValueError('Added cache labels are invalid.')
    return (np.concatenate((x,extra_x)),np.concatenate((y,extra_y)),
            np.concatenate((weights,np.full(len(extra_y),ADDED_WEIGHT,dtype=weights.dtype))))


def preview_sources(rows):
    """Choose two Clear/two Blocked appearances without changing their labels."""
    selected=[]
    for label,term in (('clear','morning'),('clear','night'),
                       ('blocked','hatch'),('blocked','person')):
        found=next((r for r in rows if r['clearance']==label
                    and term in r['group'] and r['id'] not in selected),None)
        if found is None:
            found=next(r for r in rows if r['clearance']==label and r['id'] not in selected)
        selected.append(found['id'])
    return set(selected)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    for name in ('manifest','cache','output','previews'):
        parser.add_argument('--'+name,type=Path,required=True)
    parser.add_argument('--cache-sha256',required=True,help='Frozen SHA256 of the source NPZ.')
    args=parser.parse_args()
    if PIL.__version__!='10.2.0':raise ValueError('Use Pi-compatible Pillow10.2.0.')
    if args.output.exists() or args.previews.exists():raise FileExistsError('Use fresh output and preview directories.')
    document=json.loads(args.manifest.read_bytes())
    rows=[r for r in document['items'] if r['clearance_eligible']]
    byid={r['id']:r for r in rows}
    if len(rows)!=len(byid) or {r['clearance'] for r in rows}!={'clear','blocked'}:
        raise ValueError('Unique reviewed Open sources from both classes are required.')
    if any(r['door_state']!='open' or r['review_status']!='reviewed' for r in rows):
        raise ValueError('Eligible source labels are inconsistent.')
    cache_path=args.cache/'fitting-features.npz';base_sha=digest(cache_path)
    if base_sha!=args.cache_sha256.lower():raise ValueError('Source cache SHA differs from the frozen plan.')
    provenance=json.loads((args.cache/'augmentation-provenance.json').read_bytes())
    if {p['source_id'] for p in provenance}!=set(byid):raise ValueError('Cache source IDs differ from frozen reviews.')
    with np.load(cache_path) as saved:x,y,weights=saved['x'],saved['y'],saved['weights']
    if not (len(x)==len(y)==len(weights)==len(provenance)) or x.shape[1]!=FEATURE_COUNT:
        raise ValueError('Cached feature/provenance dimensions differ.')
    originals={}
    for index,p in enumerate(provenance):
        row=byid[p['source_id']]
        if int(y[index])!=int(p['label']):raise ValueError('Cache target differs from provenance.')
        if p['augmentation']!='assumed_depth_occlusion' and int(y[index])!=int(row['clearance']=='blocked'):
            raise ValueError('Cached photometric label differs from current reviews.')
        if p['augmentation']=='original':
            if p['source_id'] in originals:raise ValueError('Duplicate cached original.')
            raw=Path(row['path']).read_bytes()
            if hashlib.sha256(raw).hexdigest()!=row['image_sha256'] or row['image_sha256']!=row['id']:
                raise ValueError('Original image hash differs from frozen reviews.')
            if not np.array_equal(extract_features(raw),x[index]):raise ValueError('Cached original features changed.')
            originals[row['id']]=index
    if set(originals)!=set(byid):raise ValueError('Missing cached original.')
    if not np.isfinite(x).all() or not np.isfinite(weights).all() or np.any(weights<=0):
        raise ValueError('Invalid cached feature values or weights.')
    additions=[];labels=[];extra=[];previews={};chosen=preview_sources(rows)
    for i,row in enumerate(rows):
        raw=Path(row['path']).read_bytes();label=int(row['clearance']=='blocked')
        if row['id'] in chosen:previews[row['id']+'-original.jpg']=raw
        count=0
        for name,data,spec,target in source_variants(row,raw):
            assert target==label
            additions.append(extract_features(data));labels.append(label);count+=1
            extra.append({'source_id':row['id'],'event_id':row['group'],
                          'augmentation':name,'label':label,'source_image_sha256':row['image_sha256'],
                          'derived_jpeg_sha256':hashlib.sha256(data).hexdigest(),
                          'seed':SEED,'base_weight':ADDED_WEIGHT,'photometric_only':True,'spec':spec})
            if row['id'] in chosen:previews[row['id']+'-'+name+'.jpg']=data
        assert count==4
        if i%25==0:print(json.dumps({'verified_sources':i+1,'new_variants':len(extra)}),flush=True)
    extended_x,extended_y,extended_weights=append_cache(x,y,weights,additions,labels)
    assert np.array_equal(extended_x[:len(x)],x) and np.array_equal(extended_y[:len(y)],y)
    assert np.array_equal(extended_weights[:len(weights)],weights)
    assert digest(cache_path)==base_sha
    if any(digest(row['path'])!=row['image_sha256'] for row in rows):raise ValueError('Original bytes changed during augmentation.')
    args.output.mkdir(parents=True);args.previews.mkdir(parents=True)
    np.savez_compressed(args.output/'fitting-features.npz',x=extended_x,y=extended_y,weights=extended_weights)
    (args.output/'augmentation-provenance.json').write_text(json.dumps(provenance+extra,indent=2),encoding='utf-8')
    for name,data in previews.items():(args.previews/name).write_bytes(data)
    prior=json.loads((args.cache/'feature-cache-report.json').read_bytes())
    report={'training':{**prior['training'],'manifest_sha256':digest(args.manifest),
                        'real_rows':len(rows),'examples':len(extended_y),'derived_from_cache_sha256':base_sha,
                        'feature_source_sha256':digest(ROOT/'capture_service/spatial_clearance.py'),
                        'lighting_profile':'garage-v2+localized-cast-shadows-v1',
                        'localized_lighting_seed':SEED,'localized_lighting_weight':ADDED_WEIGHT},
            'created_at':datetime.now(timezone.utc).isoformat(),'source_ids':sorted(byid),
            'source_counts':dict(Counter(r['clearance'] for r in rows)),
            'base_cache_rows':len(x),'new_rows':len(extra),'new_counts':dict(Counter('blocked' if y else 'clear' for y in labels)),
            'base_rows_and_provenance_preserved':True,'original_bytes_and_labels_unchanged':True,
            'attenuation_minimum':MIN_ATTENUATION,'reflection_maximum':MAX_REFLECTION,
            'maximum_new_clipped_fraction':MAX_NEW_CLIPPED,
            'actual_max_new_clipped_fraction':max(p['spec']['encoded_new_clipped_fraction'] for p in extra),
            'augmentation_source_sha256':digest(Path(__file__)),'new_cache_sha256':digest(args.output/'fitting-features.npz'),
            'base_provenance_sha256':digest(args.cache/'augmentation-provenance.json'),
            'previews':str(args.previews.resolve()),'variants_per_source':4,
            'geometry_changed':False,'fitting_performed':False,'runtime_changed':False,
            'limits':['Photometric simulations are fitting derivatives, not independent real observations.',
                      'Bounded shadows preserve pixel geometry; this does not prove physical obstacle visibility or clearance.']}
    (args.output/'feature-cache-report.json').write_text(json.dumps(report,indent=2),encoding='utf-8')
    print(json.dumps(report,indent=2),flush=True)


if __name__=='__main__':main()
