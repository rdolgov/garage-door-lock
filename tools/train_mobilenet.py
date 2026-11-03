"""Fine-tune independent official MobileNetV3-Small heads on frozen reviews.

Only fitting/calibration partitions are opened here. Held-event evaluation and
consumed robustness banks are read by separate post-freeze audit tools.
"""
import argparse
import base64
from collections import Counter
from datetime import datetime,timezone
import hashlib
from io import BytesIO
import json
from pathlib import Path
import random
import sys
import time

import numpy as np
import PIL
from PIL import Image
from PIL import ImageDraw
import torch
from torch import nn
from torchvision.models import mobilenet_v3_small,MobileNet_V3_Small_Weights,mobilenet_v3_large,MobileNet_V3_Large_Weights

ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT/'capture_service'))
sys.path.insert(0,str(ROOT))
from mobilenet_head import CONFIG,INPUT,MEAN,STD,crops
TRAINER_SHA256=hashlib.sha256(Path(__file__).read_bytes()).hexdigest()


class Network(nn.Module):
    def __init__(self,task):
        super().__init__();config=CONFIG[task];self.regions=len(config['rois']);self.channels=config.get('channels',576)
        self.backbone=config.get('backbone','mobilenet_v3_small')
        factory,weights=(mobilenet_v3_large,MobileNet_V3_Large_Weights.IMAGENET1K_V2) if self.backbone=='mobilenet_v3_large' else (mobilenet_v3_small,MobileNet_V3_Small_Weights.IMAGENET1K_V1)
        self.pretrained_name=weights.name;self.pretrained_filename=weights.url.rsplit('/',1)[-1]
        self.features=factory(weights=weights,progress=False).features
        width,height=CONFIG[task]['size'];self.grid=(int(np.ceil(height/32)),int(np.ceil(width/32)))
        self.embedding_count=self.regions*self.channels*8
        self.head=nn.Sequential(nn.Dropout(.15),nn.Linear(self.embedding_count,len(CONFIG[task]['classes'])))

    def spatial_features(self,images):
        features=self.features(images);h,w=self.grid;parts=[]
        for y0,y1 in ((0,h//2),(h//2,h)):
            for x0,x1 in ((0,w//2),(w//2,w)):
                cell=features[:,:,y0:y1,x0:x1];parts.extend((cell.mean((2,3)),cell.amax((2,3))))
        return torch.cat(parts,dim=1).reshape(-1,self.embedding_count)

    def forward(self,images):return self.head(self.spatial_features(images))


def load_partition(document,task,split):
    eligible='door_eligible' if task.startswith('door') else 'clearance_eligible'
    rows=[r for r in document['items'] if r['split']==split and r[eligible]]
    images=[];targets=[]
    for row in rows:
        path=Path(row['path']);raw=path.read_bytes()
        if hashlib.sha256(raw).hexdigest()!=row['image_sha256']:raise ValueError('Frozen source changed.')
        with Image.open(path) as image:images.append(crops(image,task))
        targets.append(CONFIG[task]['classes'].index(row['door_label'] if task.startswith('door') else row['clearance']))
    return rows,torch.from_numpy(np.stack(images)).permute(0,1,4,2,3).float()/255,torch.tensor(targets,dtype=torch.long)


def sample_weights(rows,targets):
    counts=Counter((r['group'],int(y)) for r,y in zip(rows,targets));groups=Counter(label for _,label in counts)
    weights=torch.tensor([1/(counts[r['group'],int(y)]*groups[int(y)]) for r,y in zip(rows,targets)],dtype=torch.float32)
    return weights/weights.mean()


def augment(images,strength=1.):
    # Each source's crops share a coherent exposure. Never flip/crop geometry.
    b,r,c,h,w=images.shape;rand=lambda *s:torch.rand(*s,device=images.device)
    exposure=torch.exp((rand(b,1,1,1,1)*2-1)*.75*strength)
    gamma=1+(.65+rand(b,1,1,1,1)*.95-1)*strength;contrast=1+(.65+rand(b,1,1,1,1)*.8-1)*strength
    result=images.clamp(0,1).pow(gamma)*exposure
    center=result.mean((2,3,4),keepdim=True);result=(result-center)*contrast+center
    balance=1+(.85+rand(b,1,3,1,1)*.3-1)*strength;result=result*balance
    if random.random()<.6:
        x=torch.linspace(0,1,w,device=images.device).view(1,1,1,1,w);y=torch.linspace(0,1,h,device=images.device).view(1,1,1,h,1)
        field=x if random.random()<.5 else y
        if random.random()<.5:field=1-field
        shadow=rand(b,1,1,1,1)*min(.9,.55*strength);result=result*(1-shadow+shadow*field)
    if random.random()<.2:result=result+torch.randn_like(result)*.008*strength
    return result.clamp(0,1)


def normalized(images):
    return ((images-torch.as_tensor(MEAN,device=images.device).view(1,1,3,1,1))/torch.as_tensor(STD,device=images.device).view(1,1,3,1,1)).flatten(0,1)


def probabilities(model,images,batch=12):
    model.eval();outputs=[];device=next(model.parameters()).device
    with torch.inference_mode():
        for start in range(0,len(images),batch):outputs.append(model(normalized(images[start:start+batch].to(device))).softmax(1).cpu())
    return torch.cat(outputs)


def thresholds(task,probabilities,targets):
    p=probabilities.numpy();y=targets.numpy()
    if task.startswith('door'):
        result={}
        for index,label in enumerate(('closed','open')):
            wrong=p[y!=index,index];boundary=max(.99 if label=='closed' else .90,float(wrong.max())+.02)
            result[label+'_min']=min(.9999,boundary)
        return result
    blocked=p[y==1,1]
    if not len(blocked):raise ValueError('Calibration requires obstacles.')
    cutoff=max(.000001,min(.25,float(blocked.min())*.5))
    return {'clear_max':cutoff,'blocked_min':cutoff+.000001}


def add_not_open_sources(document,rows,x,y,task):
    if task.startswith('door'):raise ValueError('Auxiliary negatives are for clearance only.')
    groups={}
    for row in document['items']:
        if row['split']=='fit' and row['door_eligible'] and row['door_state']!='open':groups.setdefault(row['group'],[]).append(row)
    selected=[]
    for group in sorted(groups):
        sources=groups[group];indices=np.unique(np.linspace(0,len(sources)-1,min(6,len(sources)),dtype=int))
        selected.extend({**sources[i],'auxiliary_not_open':True} for i in indices)
    images=[]
    for row in selected:
        raw=Path(row['path']).read_bytes()
        if hashlib.sha256(raw).hexdigest()!=row['id']:raise ValueError('Auxiliary source changed.')
        with Image.open(BytesIO(raw)) as image:images.append(crops(image,task))
    tensor=torch.from_numpy(np.stack(images)).permute(0,1,4,2,3).float()/255
    return rows+selected,torch.cat((x,tensor)),torch.cat((y,torch.ones(len(selected),dtype=torch.long)))


def add_synthetic_sources(rows,x,y,task,count,seed):
    if not count:return rows,x,y
    from tools.train_clearance_embeddings import overlay
    rng=np.random.default_rng(seed);images=[];extra=[];labels=[]
    for row,label in zip(rows,y):
        if int(label)!=0:continue
        with Image.open(row['path']) as source:
            for i in range(count):
                # Fit-only synthetic interventions, never images from audit banks.
                blocked=i%5!=0
                changed,geometry=overlay(source.convert('RGB'),rng,('bar','box','bike','person')[i%4],blocked)
                if i%4==0:
                    changed=source.convert('RGB').copy();bottom=int(rng.integers(650,1240));height=int(rng.integers(4,20));width=int(rng.integers(70,280))
                    center=351+(bottom-843)*(255-351)/(1280-843) if blocked else float(rng.choice([65,650]))
                    box=[max(0,int(center-width/2)),bottom-height,min(719,int(center+width/2)),bottom]
                    color=tuple(int(z) for z in rng.integers(25,225,3));ImageDraw.Draw(changed).rectangle(box,fill=color)
                    geometry={'kind':'thin_bar','blocked_assumption':blocked,'bbox':box,'placement_warning':'Assumed 2D projected band, not measured physical clearance.'}
                images.append(crops(changed,task));labels.append(int(blocked))
                extra.append({**row,'synthetic':geometry,'source_id':row['id']})
    tensor=torch.from_numpy(np.stack(images)).permute(0,1,4,2,3).float()/255
    return rows+extra,torch.cat((x,tensor)),torch.cat((y,torch.tensor(labels)))


def train(args):
    if PIL.__version__!='10.2.0':raise ValueError('Use PYTHONPATH=data/pi-preprocessing for Pi-matched Pillow10.2.0.')
    if args.output.exists():raise FileExistsError('Use a new candidate directory.')
    args.output.mkdir(parents=True);torch.set_num_threads(args.cpu_threads);torch.set_num_interop_threads(1)
    device=torch.device('cuda' if args.device=='auto' and torch.cuda.is_available() else 'cpu' if args.device=='auto' else args.device)
    if device.type=='cuda' and not torch.cuda.is_available():raise RuntimeError('CUDA was requested but is unavailable; no silent CPU fallback.')
    mixed=device.type=='cuda' and not args.no_amp
    if device.type=='cuda':
        torch.cuda.manual_seed_all(args.seed);torch.cuda.reset_peak_memory_stats()
    if not .1<=args.augmentation_strength<=1.5:raise ValueError('Augmentation strength must be between .1 and 1.5.')
    random.seed(args.seed);np.random.seed(args.seed);torch.manual_seed(args.seed)
    torch.hub.set_dir(str(ROOT/'data/models/embedding-v1/pretrained-cache'))
    document=json.loads(args.manifest.read_bytes())
    fit,x,y=load_partition(document,args.task,'fit');cal,xc,yc=load_partition(document,args.task,'calibration')
    fit_open_originals=len(fit)
    if args.auxiliary_not_open:fit,x,y=add_not_open_sources(document,fit,x,y,args.task)
    original_fit=len(fit)
    if args.task.startswith('door') and args.synthetic_per_clear:raise ValueError('Synthetic clearance objects cannot train door position.')
    fit,x,y=add_synthetic_sources(fit,x,y,args.task,args.synthetic_per_clear,args.seed)
    (args.output/'fitting-provenance.json').write_text(json.dumps([{'source_id':r['id'],'image_sha256':r['image_sha256'],'group':r['group'],'label':int(label),'auxiliary_not_open':r.get('auxiliary_not_open',False),'synthetic':r.get('synthetic')} for r,label in zip(fit,y)],indent=2))
    weights=sample_weights(fit,y);cal_weights=sample_weights(cal,yc)
    if args.synthetic_per_clear:
        weights=weights*torch.tensor([.25 if r.get('synthetic') else 1. for r in fit]);weights=weights/weights.mean()
    if len(set(y.tolist()))!=len(CONFIG[args.task]['classes']):raise ValueError('Fitting classes missing.')
    model=Network(args.task).to(device);model.eval()
    for parameter in model.features.parameters():parameter.requires_grad=False
    criterion=nn.CrossEntropyLoss(reduction='none');history=[];best=float('inf');best_state=None;best_epoch=None
    scaler=torch.amp.GradScaler('cuda',enabled=mixed)
    print(json.dumps({'device':str(device),'gpu':torch.cuda.get_device_name() if device.type=='cuda' else None,'mixed_precision':mixed,'fit_sources':original_fit,'examples':len(fit)}),flush=True)
    started=time.monotonic()
    for epoch in range(args.warmup+args.epochs):
        if epoch==0:optimizer=torch.optim.AdamW(model.head.parameters(),lr=args.head_lr,weight_decay=.01)
        if epoch==args.warmup:
            for block in model.features[-args.blocks:]:
                for parameter in block.parameters():parameter.requires_grad=True
            optimizer=torch.optim.AdamW([{'params':model.head.parameters(),'lr':args.head_lr*.3},{'params':[p for p in model.features.parameters() if p.requires_grad],'lr':args.lr}],weight_decay=.01)
        # Frozen ImageNet BN statistics are kept fixed on this small dataset.
        model.eval();model.head.train();epoch_loss=0
        order=torch.randperm(len(x))
        for offset in range(0,len(x),args.batch):
            indices=order[offset:offset+args.batch];batch=augment(x[indices].to(device),args.augmentation_strength)
            with torch.autocast(device_type=device.type,dtype=torch.float16,enabled=mixed):
                logits=model(normalized(batch));loss=(criterion(logits,y[indices].to(device))*weights[indices].to(device)).mean()
            optimizer.zero_grad();scaler.scale(loss).backward();scaler.unscale_(optimizer)
            nn.utils.clip_grad_norm_(model.parameters(),5.);scaler.step(optimizer);scaler.update()
            epoch_loss+=float(loss.detach())*len(indices)
        p=probabilities(model,xc,batch=args.batch);cal_loss=float(((-torch.log(p[torch.arange(len(yc)),yc].clamp_min(1e-10)))*cal_weights).mean())
        fit_p=probabilities(model,x[:original_fit],batch=args.batch);fit_misses=int(((fit_p[:,1]<=.25)&(y[:original_fit]==1)).sum()) if not args.task.startswith('door') else 0
        record={'epoch':epoch+1,'phase':'head' if epoch<args.warmup else 'fine_tune','fit_loss':epoch_loss/len(x),
                'calibration_loss':cal_loss,'calibration_correct':int((p.argmax(1)==yc).sum()),'fit_false_clear_at_025':fit_misses,'elapsed_seconds':time.monotonic()-started}
        history.append(record);print(json.dumps(record),flush=True)
        objective=(fit_misses,cal_loss) if args.require_fit_obstacles else (0,cal_loss)
        eligible=args.minimum_finetune_epochs==0 or epoch+1>=args.warmup+args.minimum_finetune_epochs
        if eligible and (best_state is None or objective<best):
            best=objective;best_state={name:value.detach().cpu().clone() for name,value in model.state_dict().items()};best_epoch=epoch+1
    if best_state is None:raise ValueError('No epoch met the minimum fine-tuning requirement.')
    model.load_state_dict(best_state);model.eval();p=probabilities(model,xc,batch=args.batch);boundary=thresholds(args.task,p,yc)
    gpu_peak=torch.cuda.max_memory_allocated()/1024**2 if device.type=='cuda' else None
    model.cpu()
    torch.save(best_state,args.output/'weights.pt')
    width,height=CONFIG[args.task]['size'];dummy=torch.zeros(len(CONFIG[args.task]['rois']),3,height,width)
    destination=args.output/'network.onnx'
    torch.onnx.export(model,dummy,str(destination),input_names=['images'],output_names=['logits'],opset_version=18,dynamo=False)
    raw=destination.read_bytes();now=datetime.now(timezone.utc).isoformat()
    payload={'schema_version':1,'task':args.task,**CONFIG[args.task],'input':INPUT,'model_id':'garage-mobilenet-'+args.task+'-'+now[:26].replace('-','').replace(':','').replace('.',''),
             'trained_at':now,'thresholds':boundary,'onnx_sha256':hashlib.sha256(raw).hexdigest(),'onnx_base64':base64.b64encode(raw).decode(),
             'training':{'manifest_sha256':hashlib.sha256(args.manifest.read_bytes()).hexdigest(),'architecture':model.backbone+' '+model.pretrained_name+' + spatial mean/max2x2 + linear task head',
                         'encoder_parameters':sum(p.numel() for p in model.features.parameters()),'classifier_parameters':sum(p.numel() for p in model.head.parameters()),
                         'input_pixels_per_assessment':len(CONFIG[args.task]['rois'])*width*height,'embedding_count':model.embedding_count,
                         'seed':args.seed,'warmup_epochs':args.warmup,'fine_tune_epochs':args.epochs,'fine_tune_last_blocks':args.blocks,'feature_lr':args.lr,'head_lr':args.head_lr,
                         'training_device':str(device),'gpu':torch.cuda.get_device_name() if device.type=='cuda' else None,'mixed_precision':mixed,'peak_gpu_allocated_mib':gpu_peak,
                         'augmentation_strength':args.augmentation_strength,'minimum_finetune_epochs':args.minimum_finetune_epochs,'batch_size':args.batch,'trainer_sha256':TRAINER_SHA256,
                         'selected_epoch':best_epoch,'encoder_fine_tuned':best_epoch>args.warmup,'fit_originals':original_fit,'fit_task_originals':fit_open_originals,'auxiliary_not_open_originals':original_fit-fit_open_originals,'synthetic_fitting_examples':len(fit)-original_fit,'fit_counts':dict(Counter(CONFIG[args.task]['classes'][int(i)] for i in y[:original_fit])),
                         'calibration_originals':len(cal),'fit_groups':sorted({r['group'] for r in fit}),'calibration_groups':sorted({r['group'] for r in cal}),
                         'selection':'Minimum original fitting obstacle misses at fixed .25 bound, then balanced calibration loss.' if args.require_fit_obstacles else 'Minimum event/class-balanced calibration cross-entropy. Evaluation never opened by trainer.',
                         'augmentations':'Coherent exposure/gamma/contrast/color/directional shadows/noise on all classes; no camera geometry changes.',
                         'synthetic_policy':'Fit-only clear-source 2D projected-band interventions, .25 weight; assumed depth is development training, never physical evidence.' if args.synthetic_per_clear else 'No synthetic object fitting examples.',
                         'pillow':PIL.__version__,'torch':torch.__version__,'torchvision_pretrained_sha256':hashlib.sha256((ROOT/'data/models/embedding-v1/pretrained-cache/checkpoints'/model.pretrained_filename).read_bytes()).hexdigest(),
                         'limitations':document['limits']}}
    (args.output/'head.json').write_text(json.dumps(payload,separators=(',',':'))+'\n')
    from mobilenet_head import MobileNetHead
    runtime=MobileNetHead.from_dict(payload)
    import onnxruntime as ort
    inputs=normalized(xc[:1]).numpy();actual=runtime.session.run(['logits'],{'images':inputs})[0]
    with torch.inference_mode():expected=model(torch.from_numpy(inputs)).numpy()
    if not np.allclose(actual,expected,atol=.0002,rtol=.0002):raise RuntimeError('Exported ONNX differs from PyTorch.')
    report={'model_id':payload['model_id'],'training':payload['training'],'thresholds':boundary,'history':history,
            'calibration_predictions':[{'id':r['id'],'group':r['group'],'expected':int(label),'probabilities':v.tolist()} for r,label,v in zip(cal,yc,p)],
            'onnx_bytes':len(raw),'head_sha256':hashlib.sha256((args.output/'head.json').read_bytes()).hexdigest(),
            'torch_onnx_max_logit_error':float(np.max(np.abs(actual-expected))),'evaluation_opened':False}
    (args.output/'training-report.json').write_text(json.dumps(report,indent=2)+'\n')
    print(json.dumps({k:v for k,v in report.items() if k not in ('history','calibration_predictions','training')},indent=2),flush=True)


def main():
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--manifest',type=Path,required=True);parser.add_argument('--output',type=Path,required=True)
    parser.add_argument('--task',choices=CONFIG,required=True);parser.add_argument('--seed',type=int,default=9157)
    parser.add_argument('--warmup',type=int,default=6);parser.add_argument('--epochs',type=int,default=18)
    parser.add_argument('--blocks',type=int,default=4);parser.add_argument('--lr',type=float,default=.00003);parser.add_argument('--batch',type=int,default=12)
    parser.add_argument('--head-lr',type=float,default=.001)
    parser.add_argument('--device',choices=('auto','cpu','cuda'),default='auto');parser.add_argument('--no-amp',action='store_true')
    parser.add_argument('--cpu-threads',type=int,default=8);parser.add_argument('--augmentation-strength',type=float,default=1.)
    parser.add_argument('--minimum-finetune-epochs',type=int,default=0)
    parser.add_argument('--synthetic-per-clear',type=int,default=0);parser.add_argument('--require-fit-obstacles',action='store_true')
    parser.add_argument('--auxiliary-not-open',action='store_true')
    train(parser.parse_args())


if __name__=='__main__':main()
