"""Train a frozen official MobileNet encoder plus an experimental linear head.

Train and synthetic fitting inputs come only from strict train-source events.
Real validation alone selects the head and clearance threshold. Challenge/dev90
predictions run once after the artifact is frozen. Frozen100 is never opened.

Reproduction uses an isolated environment in ignored data/ml-env; install CPU
torch/torchvision from https://download.pytorch.org/whl/cpu and remaining desktop
packages from PyPI. Use a NEW --output path to preserve frozen artifacts.
"""
import argparse
from collections import Counter
from datetime import datetime, timezone
from io import BytesIO
import hashlib
import json
import math
from pathlib import Path
import sys
import time

import numpy as np
from PIL import Image, ImageDraw, ImageEnhance
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import log_loss
import torch
from torch import nn
from torchvision.models import mobilenet_v3_small, MobileNet_V3_Small_Weights

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/'capture_service'))
from embedding_clearance import FEATURE_SCHEMA, FEATURE_COUNT, INPUT, ROIS, preprocess_image


class Encoder(nn.Module):
    def __init__(self):
        super().__init__()
        self.features = mobilenet_v3_small(weights=MobileNet_V3_Small_Weights.IMAGENET1K_V1, progress=False).features

    def forward(self, images):
        features = self.features(images)
        # Static spatial pooling preserves localized responses and is exported
        # with primitive Slice/ReduceMean/ReduceMax operations, not custom ops.
        parts = []
        for y0, y1 in ((0, 5), (5, 10)):
            for x0, x1 in ((0, 4), (3, 7)):
                cell = features[:, :, y0:y1, x0:x1]
                parts += [cell.mean((2, 3)), cell.amax((2, 3))]
        return torch.cat(parts, dim=1)


def bytes_image(image, quality=92):
    stream = BytesIO(); image.save(stream, 'JPEG', quality=quality)
    return stream.getvalue()


def augment(image, rng):
    image = ImageEnhance.Brightness(image).enhance(float(rng.uniform(.7, 1.3)))
    image = ImageEnhance.Contrast(image).enhance(float(rng.uniform(.75, 1.3)))
    image = ImageEnhance.Color(image).enhance(float(rng.uniform(.75, 1.2)))
    # Different JPEG quantization is a nuisance transform, not a new event.
    with Image.open(BytesIO(bytes_image(image, int(rng.choice([35, 60, 90]))))) as encoded:
        return encoded.convert('RGB')


def overlay(image, rng, kind, blocked):
    image = image.copy(); draw = ImageDraw.Draw(image)
    if kind == 'bar':
        height, width = int(rng.integers(16, 80)), int(rng.integers(100, 280))
        bottom = int(rng.integers(850, 1200)); anchor_y = bottom-height//2
    elif kind == 'person':
        height, width = int(rng.integers(240, 650)), int(rng.integers(65, 180))
        bottom = int(rng.integers(980, 1275)); anchor_y = bottom
    elif kind == 'bike':
        height, width = int(rng.integers(80, 240)), int(rng.integers(140, 320))
        bottom = int(rng.integers(950, 1270)); anchor_y = bottom
    else:
        height, width = int(rng.integers(30, 250)), int(rng.integers(25, 190))
        bottom = int(rng.integers(880, 1270)); anchor_y = bottom
    line_x = 351+(anchor_y-843)*(255-351)/(1280-843)
    offset = min(25., width*.35)
    center = line_x + float(rng.uniform(-offset, offset)) if blocked else float(rng.choice([65, 650]))
    x0, x1 = max(0, int(center-width/2)), min(719, int(center+width/2))
    y0, y1 = max(260, bottom-height), bottom
    color = tuple(int(x) for x in rng.integers(25, 225, 3))
    if rng.random() < .35:
        sample = np.asarray(image)[min(y1, 1279), min(719, max(0, int(center)))].astype(int)
        color = tuple(int(x) for x in np.clip(sample+rng.integers(-12, 13, 3), 0, 255))
    if kind == 'person':
        cx = (x0+x1)//2; head = max(12, (x1-x0)//5)
        draw.ellipse((cx-head, y0, cx+head, y0+head*2), fill=color)
        torso = y0+head*2
        draw.polygon([(x0, torso), (x1, torso), (x1-5, y0+height*.65), (x0+5, y0+height*.65)], fill=color)
        draw.line((cx-12, y0+height*.6, cx-20, y1), fill=color, width=max(6, head))
        draw.line((cx+12, y0+height*.6, cx+20, y1), fill=color, width=max(6, head))
    elif kind == 'bike':
        radius = max(15, min(height//3, width//4))
        left, right = x0+radius, x1-radius; cy=y1-radius
        for cx in (left, right):draw.ellipse((cx-radius, cy-radius, cx+radius, cy+radius), outline=color, width=6)
        top=((left+right)//2, y0+height*.22); middle=((left+right)//2, cy)
        draw.line([left,cy,*top,right,cy,*middle,left,cy], fill=color, width=7)
        draw.line((top[0], top[1], top[0]+20, y0), fill=color, width=6)
    else:
        draw.rectangle((x0,y0,x1,y1), fill=color, outline=tuple(max(0,c-20) for c in color), width=2)
        if kind == 'box':draw.line((x0,y0+max(3,height//5),x1,y0+max(3,height//5)), fill=tuple(min(255,c+12) for c in color), width=2)
    return image, {'kind': kind, 'blocked_assumption': blocked, 'bbox': [x0,y0,x1,y1],
                   'actual_anchor_y': anchor_y, 'projected_line_x_at_anchor': line_x,
                   'placement_warning': 'Unmeasured projected image band; synthetic label is not physical clearance ground truth.'}


def extract(encoder, images, batch_size=8):
    outputs=[]
    with torch.inference_mode():
        for offset in range(0,len(images),batch_size):
            batch=np.concatenate([preprocess_image(im) for im in images[offset:offset+batch_size]])
            features=encoder(torch.from_numpy(batch)).numpy().reshape(-1,FEATURE_COUNT)
            outputs.append(features)
    return np.concatenate(outputs)


def selection(mode):
    indices=np.arange(FEATURE_COUNT)
    if mode=='details':return indices[4608:]
    if mode=='mean':return indices[(indices%1152)<576]
    return indices


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--manifest',type=Path,default=Path('data/training-v5/split-manifest.json'))
    parser.add_argument('--output',type=Path,default=Path('data/models/embedding-v1'))
    parser.add_argument('--dev',type=Path,default=Path('data/audit/frozen-cases-v1/development/manifest.json'))
    parser.add_argument('--synthetic-count',type=int,default=320)
    parser.add_argument('--seed',type=int,default=714039321)
    args=parser.parse_args();args.output.mkdir(parents=True,exist_ok=True)
    if (args.output/'head.json').exists():
        raise FileExistsError('Refusing to overwrite a frozen candidate. Choose a new --output directory.')
    manifest=json.loads(args.manifest.read_text());cases=manifest['cases']
    train=[c for c in cases if c['binary_hard_truth'] and c['split']=='train']
    validation=[c for c in cases if c['binary_hard_truth'] and c['split']=='validation']
    if len(train)!=23 or len(validation)!=15:raise ValueError('Expected frozen reviewed event splits.')
    rng=np.random.default_rng(args.seed);images=[];labels=[];weights=[];provenance=[]
    source_images={c['id']:Image.open(c['path']).convert('RGB') for c in train}
    for c in train:
        original=source_images[c['id']];label=int(c['label']=='blocked')
        images.append(original);labels.append(label);weights.append(8.)
        provenance.append({'source_id':c['id'],'source_event':c['event_id'],'kind':'original','label':label})
        for i in range(6):
            images.append(augment(original,rng));labels.append(label);weights.append(1.)
            provenance.append({'source_id':c['id'],'source_event':c['event_id'],'kind':'photometric','label':label,'variant':i})
    clear=[c for c in train if c['label']=='clear']
    for i in range(args.synthetic_count+args.synthetic_count//4):
        c=clear[int(rng.integers(len(clear)))];kind=('box','bar','person','bike')[i%4]
        blocked=i<args.synthetic_count
        im,details=overlay(source_images[c['id']],rng,kind,blocked)
        images.append(augment(im,rng));labels.append(int(blocked));weights.append(.5)
        provenance.append({'source_id':c['id'],'source_event':c['event_id'],'label':int(blocked),**details})
    (args.output/'training-provenance.json').write_text(json.dumps({'seed':args.seed,'items':provenance},indent=2))
    torch.set_num_threads(4);torch.hub.set_dir(str((args.output/'pretrained-cache').resolve()))
    encoder=Encoder().eval()
    start=time.monotonic();x=extract(encoder,images);print('Training features',x.shape,'seconds',time.monotonic()-start,flush=True)
    val_images=[Image.open(c['path']).convert('RGB') for c in validation];xv=extract(encoder,val_images)
    y=np.array(labels);yv=np.array([c['label']=='blocked' for c in validation],dtype=int);sw=np.array(weights)
    total_weight=sw.sum()
    for label in (0,1):sw[y==label]*=total_weight/2/sw[y==label].sum()
    candidates=[]
    for mode in ('all','details','mean'):
        indices=selection(mode);mean=x[:,indices].mean(0);scale=np.maximum(x[:,indices].std(0),.05)
        z=(x[:,indices]-mean)/scale;zv=(xv[:,indices]-mean)/scale
        for c in (.0001,.001,.01,.1,1.):
            model=LogisticRegression(C=c,solver='lbfgs',max_iter=2000).fit(z,y,sample_weight=sw)
            probabilities=model.predict_proba(zv)[:,1]
            loss=float(log_loss(yv,probabilities,sample_weight=np.where(yv==1,5.,1.),labels=[0,1]))
            candidates.append((loss,mode,c,indices,mean,scale,model,probabilities))
    loss,mode,c,indices,mean,scale,model,probabilities=min(candidates,key=lambda r:r[0])
    # Validation only, with an explicit conservative cap. Challenge predictions
    # are forbidden until this artifact and selection record have been written.
    clear_cutoff=min(.1,float(probabilities[yv==1].min())*.5)
    if not math.isfinite(clear_cutoff) or clear_cutoff <= 0:
        raise RuntimeError('Validation cannot support a positive clear-acceptance cutoff.')
    now=datetime.now(timezone.utc).isoformat();encoder_path=args.output/'mobilenet-features.onnx'
    torch.onnx.export(encoder,torch.zeros(3,3,320,224),str(encoder_path),dynamo=False,opset_version=18,
                      input_names=['images'],output_names=['features'],dynamic_axes={'images':{0:'batch'},'features':{0:'batch'}})
    payload={'schema_version':1,'feature_schema':FEATURE_SCHEMA,'input':INPUT,'rois':ROIS,
             'encoder_file':encoder_path.name,'encoder_sha256':hashlib.sha256(encoder_path.read_bytes()).hexdigest(),
             'feature_indices':indices.tolist(),'mean':mean.tolist(),'scale':scale.tolist(),
             'weights':model.coef_[0].tolist(),'bias':float(model.intercept_[0]),
             'thresholds':{'clear_max_blocked_probability':clear_cutoff,'blocked_min_probability':.5},
             'model_id':'mobilenet-clearance-'+now[:19].replace(':','').replace('-',''),'trained_at':now,'deployable':False,
             'training':{'manifest_sha256':hashlib.sha256(args.manifest.read_bytes()).hexdigest(),
              'train_ids':[c['id'] for c in train],'train_events':sorted({c['event_id'] for c in train}),
              'validation_ids':[c['id'] for c in validation],'validation_events':sorted({c['event_id'] for c in validation}),
              'samples':len(images),'real_train':len(train),'synthetic_count':args.synthetic_count,
              'seed':args.seed,'mode':mode,'regularization_C':c,'weighted_validation_log_loss':loss,
              'pretrained_weights':'https://download.pytorch.org/models/mobilenet_v3_small-047dcff4.pth',
              'preprocessing':'ImageNet RGBmean/std; empirical full/hatch/floor crops, padded resize224x320, no central crop.',
              'warnings':['Tiny single-scene development dataset; scores are not safety probabilities.',
                          'Synthetic geometry is assumed, not a calibrated door volume.',
                          'Independent door-position/view check required before clearance assessment.',
                          'Frozen100 heldout was never read or fitted.']}}
    artifact=args.output/'head.json';artifact.write_text(json.dumps(payload,separators=(',',':'),allow_nan=False)+'\n')
    freeze_sha=hashlib.sha256(artifact.read_bytes()).hexdigest()
    (args.output/'selection-before-challenge.json').write_text(json.dumps({'artifact_sha256':freeze_sha,
      'candidates':[{'loss':r[0],'mode':r[1],'C':r[2]} for r in candidates],
      'validation_probabilities':probabilities.tolist(),'selected':{'mode':mode,'C':c,'clear_cutoff':clear_cutoff}},indent=2))
    from embedding_clearance import EmbeddingClearance
    runtime=EmbeddingClearance(artifact,threads=4)
    ort_probabilities=np.array([runtime.predict(Path(c['path']).read_bytes())['probability_blocked'] for c in validation])
    parity_error=float(np.max(np.abs(ort_probabilities-probabilities)))
    if not np.allclose(ort_probabilities,probabilities,atol=.0002,rtol=.0002):
        raise RuntimeError('ONNX runtime differs from the selected validation head.')
    groups={'real_validation':validation,
            'real_challenge':[c for c in cases if c['binary_hard_truth'] and c['split']=='challenge']}
    results={}
    for group,items in groups.items():
        rows=[]
        for item in items:
            start=time.monotonic();pred=runtime.predict(Path(item['path']).read_bytes())
            rows.append({'id':item['id'],'event_id':item['event_id'],'expected':item['label'],
                         'milliseconds':(time.monotonic()-start)*1000,**pred})
        results[group]=rows
    # Development90 may share challenge sources. It is now evaluation-only,
    # after freezing; it is never used for any parameter or threshold choice.
    dev=json.loads(args.dev.read_text());rows=[]
    for item in dev['cases']:
        if item['expected']=='closed':continue
        pred=runtime.predict((args.dev.parent/item['image']).read_bytes())
        rows.append({'id':item['case_id'],'expected':'clear' if item['expected']=='open_clear' else 'blocked',**pred})
    results['development90_after_freeze']=rows
    report={'model_id':payload['model_id'],'artifact_sha256':freeze_sha,'training':payload['training'],
            'onnx_validation_probability_max_error':parity_error,
            'encoder_bytes':encoder_path.stat().st_size,'head_bytes':artifact.stat().st_size,
            'summary':{k:dict(Counter(r['expected']+' -> '+r['state'] for r in v)) for k,v in results.items()},
            'results':results,'frozen100_opened':False,
            'primary_sources':['https://docs.pytorch.org/vision/stable/models/generated/torchvision.models.mobilenet_v3_small.html',
                               'https://onnxruntime.ai/docs/install/']}
    (args.output/'report.json').write_text(json.dumps(report,indent=2,allow_nan=False)+'\n')
    print(json.dumps({k:v for k,v in report.items() if k!='results'},indent=2))


if __name__=='__main__':main()
