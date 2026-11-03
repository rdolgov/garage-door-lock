"""Fit-only CNN/HOG fusion experiment; calibration selects its decision boundary."""
import argparse
import base64
from collections import Counter
from datetime import datetime,timezone
import hashlib
from io import BytesIO
import json
from pathlib import Path
import sys

import numpy as np
import PIL
from PIL import Image,ImageDraw,ImageEnhance
import torch
from torch import nn
import onnxruntime as ort

ROOT=Path(__file__).resolve().parents[1];sys.path[:0]=[str(ROOT),str(ROOT/'capture_service')]
from tools.train_mobilenet import Network,normalized
from mobilenet_head import crops,MEAN,STD,CONFIG
from mobilenet_fusion import MobileNetFusion,FEATURE_SCHEMA,VARIABLE_FEATURE_SCHEMA
from spatial_clearance import extract_features
from tools.experiment_night_clearance import model_for
from tools.train_reviewed_clearance import event_class_weights
from tools.train_spatial_clearance import export_model


class Encoder(nn.Module):
    def __init__(self,network):super().__init__();self.network=network
    def forward(self,images):
        return self.network.spatial_features(images)


def encoded(image):
    out=BytesIO();image.save(out,'JPEG',quality=93);return out.getvalue()


def variants(row,rng):
    with Image.open(row['path']) as source:image=source.convert('RGB')
    yield 'original',Path(row['path']).read_bytes(),1.,None
    for brightness in (.45,.7,1.3):yield 'brightness_'+str(brightness),encoded(ImageEnhance.Brightness(image).enhance(brightness)),.5,None
    pixels=np.asarray(image,dtype=np.float32)/255
    for gamma in (.65,1.6):yield 'gamma_'+str(gamma),encoded(Image.fromarray(np.uint8(pixels**gamma*255))),.5,None
    for side in (0,1):
        field=np.linspace(.4,1.,720)[None,:,None]
        if side:field=field[:,::-1]
        yield 'shadow_'+str(side),encoded(Image.fromarray(np.uint8(np.clip(pixels*field*255,0,255)))),.35,None
    if row['clearance']=='clear' and row['door_state']=='open':
        for i in range(24):
            changed=image.copy();bottom=int(rng.integers(650,1250));width=int(rng.integers(50,260));height=int(rng.integers(3,20) if i%2==0 else rng.integers(30,180))
            center=351+(bottom-843)*(255-351)/(1280-843)
            box=[max(0,int(center-width/2)),bottom-height,min(719,int(center+width/2)),bottom]
            color=tuple(int(v) for v in rng.integers(25,225,3));ImageDraw.Draw(changed).rectangle(box,fill=color)
            yield 'assumed_band_intervention_'+str(i),encoded(changed),.35,{'bbox':box,'kind':'thin_bar' if i%2==0 else 'box','label_assumption':'2D projected band; no physical depth guarantee.'}


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    for name in ('manifest','encoder-source','output'):parser.add_argument('--'+name,type=Path,required=True)
    args=parser.parse_args()
    if args.output.exists():raise FileExistsError('Use a fresh experiment directory.')
    if PIL.__version__!='10.2.0':raise ValueError('Use Pi-compatible Pillow10.2.0.')
    args.output.mkdir(parents=True);torch.set_num_threads(8)
    torch.hub.set_dir(str(ROOT/'data/models/embedding-v1/pretrained-cache'))
    source_head=json.loads((args.encoder_source/'head.json').read_bytes());task=source_head['task']
    if not task.startswith('clearance'):raise ValueError('Fusion requires a clearance encoder.')
    config=CONFIG[task]
    network=Network(task);network.load_state_dict(torch.load(args.encoder_source/'weights.pt',weights_only=True));network.eval()
    encoder=Encoder(network).eval();encoder_path=args.output/'encoder.onnx'
    torch.onnx.export(encoder,torch.zeros(len(config['rois']),3,config['size'][1],config['size'][0]),str(encoder_path),input_names=['images'],output_names=['features'],opset_version=18,dynamo=False)
    options=ort.SessionOptions();options.intra_op_num_threads=2;options.inter_op_num_threads=1
    session=ort.InferenceSession(str(encoder_path),options,providers=['CPUExecutionProvider'])
    def features(raw):
        with Image.open(BytesIO(raw)) as image:a=crops(image,task).astype(np.float32)/255
        tensor=np.ascontiguousarray(((a-MEAN)/STD).transpose(0,3,1,2))
        return np.concatenate((extract_features(raw),session.run(['features'],{'images':tensor})[0].ravel()))
    document=json.loads(args.manifest.read_bytes());fit=[r for r in document['items'] if r['split']=='fit' and r['clearance_eligible']]
    cal=document.get('calibration_items') or [r for r in document['items'] if r['split']=='calibration' and r['clearance_eligible']]
    x=[];y=[];weights=[];provenance=[];rng=np.random.default_rng(6277)
    for index,row in enumerate(fit):
        raw=Path(row['path']).read_bytes()
        if hashlib.sha256(raw).hexdigest()!=row['id']:raise ValueError('Frozen source changed.')
        for name,data,weight,intervention in variants(row,rng):
            label=int(row['clearance']=='blocked' or intervention is not None)
            x.append(features(data));y.append(label);weights.append(weight)
            provenance.append({'source_id':row['id'],'event_id':row['group'],'label':label,'variant':name,'jpeg_sha256':hashlib.sha256(data).hexdigest(),'synthetic':intervention})
        if index%10==0:print(json.dumps({'sources':index+1,'examples':len(x)}),flush=True)
    x=np.asarray(x,dtype=np.float32);y=np.asarray(y);weights=event_class_weights(provenance,np.asarray(weights))
    np.savez_compressed(args.output/'features.npz',x=x,y=y,weights=weights)
    (args.output/'fitting-provenance.json').write_text(json.dumps(provenance,indent=2))
    mean=x.mean(0);scale=np.maximum(x.std(0),.05);estimator=model_for(128,24);estimator.fit((x-mean)/scale,y,sample_weight=weights)
    xc=np.asarray([features(Path(r['path']).read_bytes()) for r in cal]);yc=np.asarray([r['clearance']=='blocked' for r in cal]);p=estimator.predict_proba((xc-mean)/scale)[:,1]
    cutoff=max(.000001,min(.25,float(p[yc].min())*.75))
    raw=encoder_path.read_bytes();now=datetime.now(timezone.utc).isoformat()
    training={'architecture':network.backbone+' spatial features + detailed HOG/grayscale + 128 ExtraTrees','task':task,
              'encoder_parameters':sum(p.numel() for p in network.features.parameters()),'embedding_count':network.embedding_count,
              'fit_originals':len(fit),'fit_examples':len(x),'fit_counts':dict(Counter(r['clearance'] for r in fit)),
              'fit_groups':sorted({r['group'] for r in fit}),'calibration_originals':len(cal),'calibration_groups':sorted({r['group'] for r in cal}),
              'manifest_sha256':hashlib.sha256(args.manifest.read_bytes()).hexdigest(),'encoder_source_head_sha256':hashlib.sha256((args.encoder_source/'head.json').read_bytes()).hexdigest(),
              'selection':'Fixed 128-tree depth24 recipe; final refit if calibration sources overlap fitting, otherwise calibration-only selection. Do not claim overlapping calibration as validation.',
              'calibration_overlaps_fit':bool({r['id'] for r in fit}&{r['id'] for r in cal}),
              'limits':document['limits'],'warnings':['Synthetic interventions assume a 2D closing band and do not establish physical clearance.','Calibration/evaluation have been consumed by earlier project development.']}
    payload=export_model(estimator,'forest',mean,scale,{'clear_max':cutoff,'blocked_min':cutoff+.000001},training)
    payload.update(feature_schema=FEATURE_SCHEMA if task=='clearance_context' else VARIABLE_FEATURE_SCHEMA,
        task=task,onnx_base64=base64.b64encode(raw).decode(),onnx_sha256=hashlib.sha256(raw).hexdigest(),model_id='garage-mobilenet-fusion-'+now[:26].replace('-','').replace(':','').replace('.',''))
    if task!='clearance_context':payload.update({k:config[k] for k in ('backbone','channels','size','rois')})
    runtime=MobileNetFusion.from_dict(payload)
    error=max(abs(runtime.score(v)-float(prob)) for v,prob in zip(xc,p))
    if error>1e-8:raise RuntimeError('Exported forest differs from sklearn.')
    (args.output/'head.json').write_text(json.dumps(payload,separators=(',',':'))+'\n')
    report={'model_id':payload['model_id'],'trained_at':payload['trained_at'],'training':training,'thresholds':payload['thresholds'],
            'fit_confusion':dict(Counter(str(int(label))+' -> '+str(int(prob>cutoff)) for label,prob in zip(y,estimator.predict_proba((x-mean)/scale)[:,1]))),
            'calibration_predictions':[{'id':r['id'],'expected':r['clearance'],'blocked_score':float(v)} for r,v in zip(cal,p)],'export_max_score_error':error,'evaluation_opened':False}
    (args.output/'training-report.json').write_text(json.dumps(report,indent=2)+'\n');print(json.dumps(report,indent=2),flush=True)


if __name__=='__main__':main()
