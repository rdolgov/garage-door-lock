"""Build a private, offline explainer from the exact deployed model/checkpoint.

No training, deployment, Pi control or network inference. Captured photos and
feature maps are written only to ignored local review artifacts.
"""
import argparse
import base64
from datetime import datetime, timezone
import hashlib
from html import escape
from io import BytesIO
import json
from pathlib import Path
import re
import sys

import numpy as np
import PIL
from PIL import Image, ImageDraw
import torch
from torch import nn

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT/'capture_service')]
from classifier import LinearSceneClassifier
from mobilenet_head import CONFIG, MEAN, STD, crops
from spatial_clearance import REGIONS, extract_features
from tools.train_mobilenet import Network


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def image_uri(image, *, photo=False):
    image = image.copy()
    if photo:
        image.thumbnail((300, 534))
    out = BytesIO()
    image.save(out, format='JPEG' if photo else 'PNG', **({'quality':79} if photo else {'optimize':True}))
    return 'data:image/'+('jpeg' if photo else 'png')+';base64,'+base64.b64encode(out.getvalue()).decode()


def atlas(values, channels):
    image = Image.new('RGB', (60*4, 104*2), '#1c3029')
    draw = ImageDraw.Draw(image)
    for index, channel in enumerate(channels):
        plane = values[channel]
        low, high = float(plane.min()), float(plane.max())
        gray = np.clip((plane-low)/max(high-low, 1e-8)*255, 0, 255).astype(np.uint8)
        tile = Image.fromarray(gray).resize((48,80), Image.Resampling.NEAREST if plane.shape[0]<80 else Image.Resampling.BILINEAR)
        x,y=(index%4)*60+6,(index//4)*104
        draw.text((x,y+4),'ch.'+str(channel),fill='#deeee5')
        image.paste(tile, (x,y+20))
    return image_uri(image)


def feature_name(index):
    cursor = 0
    for name, _, (width,height) in REGIONS:
        hog = (width//8-1)*(height//8-1)*36
        gray = width//4*(height//4)
        if cursor <= index < cursor+hog:
            return name+' edge feature '+str(index-cursor)
        cursor += hog
        if cursor <= index < cursor+gray:
            return name+' grayscale cell '+str(index-cursor)
        cursor += gray
    value = index-6076
    roi, within = divmod(value, 4608)
    pool, channel = divmod(within, 576)
    quadrant = ('top-left','top-right','bottom-left','bottom-right')[pool//2]
    return f'CNN view {roi+1} · {quadrant} '+('mean' if pool%2==0 else 'max')+f' · channel {channel}'


def forest_trace(model, features):
    z = ((features-model.mean)/model.scale).astype(np.float32)
    votes, paths = [], []
    selected = set(np.linspace(0,len(model.trees)-1,8,dtype=int).tolist())
    for tree_index, tree in enumerate(model.trees):
        node, path = 0, []
        while tree['feature'][node] != -2:
            feature = int(tree['feature'][node]); left = z[feature] <= tree['threshold'][node]
            if tree_index in selected:
                path.append({'node':node,'feature':feature,'name':feature_name(feature),
                             'value':float(z[feature]),'threshold':float(tree['threshold'][node]),'branch':'left' if left else 'right'})
            node = int(tree['left'][node] if left else tree['right'][node])
        vote = float(tree['blocked_probability'][node]); votes.append(vote)
        if tree_index in selected:
            paths.append({'tree':tree_index,'path':path,'leaf':node,'vote':vote})
    return {'votes':votes,'paths':paths,'average':float(np.mean(votes))}


def describe_layers(network):
    layers = []; x = torch.zeros(3,3,320,192)
    with torch.inference_mode():
        for index, module in enumerate(network.features):
            before = list(x.shape); x = module(x)
            blocks = []
            operations = list(module.block) if hasattr(module,'block') else [module]
            for op in operations:
                if type(op).__name__ == 'SqueezeExcitation':
                    blocks.append({'kind':'Channel gate (SE)','in':op.fc1.in_channels,'squeeze':op.fc1.out_channels,'out':op.fc2.out_channels})
                else:
                    conv = next((m for m in op.modules() if isinstance(m,nn.Conv2d)),None)
                    if conv is not None:
                        activation = next((type(m).__name__ for m in op.modules() if isinstance(m,(nn.ReLU,nn.Hardswish))), 'linear')
                        blocks.append({'kind':'Depthwise convolution' if conv.groups==conv.in_channels and conv.groups>1 else 'Pointwise convolution' if conv.kernel_size==(1,1) else 'Spatial convolution',
                                       'in':conv.in_channels,'out':conv.out_channels,'kernel':list(conv.kernel_size),'stride':list(conv.stride),'activation':activation,'groups':conv.groups,
                                       'normalization':'BatchNorm' if any(isinstance(m,nn.BatchNorm2d) for m in op.modules()) else None})
            layers.append({'index':index,'name':'Stem convolution' if index==0 else 'Final channel expansion' if index==12 else 'Inverted residual '+str(index),
                           'input':before,'output':list(x.shape),'parameters':sum(p.numel() for p in module.parameters()),
                           'residual':getattr(module,'use_res_connect',False),'fine_tuned':index>=9,'operations':blocks,
                           'channels':np.linspace(0,x.shape[1]-1,8,dtype=int).tolist()})
    return layers


def layer_diagram(data):
    """A shareable vector summary derived from the same inspected encoder."""
    svg = ['<svg xmlns="http://www.w3.org/2000/svg" width="1100" height="1290" viewBox="0 0 1100 1290" role="img" aria-label="Actual deployed garage model architecture">',
           '<defs><marker id="arrow" markerWidth="9" markerHeight="9" refX="8" refY="4" orient="auto"><path d="M0 0L8 4L0 8" fill="none" stroke="#6e8b7c"/></marker></defs>',
           '<rect width="1100" height="1290" fill="#f5f5ef"/>',
           '<g font-family="Segoe UI,Arial,sans-serif" fill="#183c39">']
    def text(x,y,value,size=16,color='#183c39',weight=400):
        svg.append(f'<text x="{x}" y="{y}" font-size="{size}" fill="{color}" font-weight="{weight}">{escape(str(value))}</text>')
    def box(x,y,w,h,title,lines,fill='#fff'):
        svg.append(f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="10" fill="{fill}" stroke="#c8d7cf"/>')
        text(x+18,y+31,title,18,weight=600)
        for i,line in enumerate(lines):text(x+18,y+57+22*i,line,14,'#526e66')
    def arrow(x,y,x1,y1):
        svg.append(f'<path d="M{x} {y}L{x1} {y1}" stroke="#6e8b7c" stroke-width="2" fill="none" marker-end="url(#arrow)"/>')
    text(40,46,'GARAGE LAB / DEPLOYED '+data['display_version'],13,'#14796d',700)
    text(40,96,'From pixels to a doorway assessment',34,weight=650)
    text(40,127,'A door-position head gates a MobileNetV3-Small + tree-ensemble clearance model.',17,'#526e66')
    box(40,160,280,112,'1 · Portrait input',['720 × 1280 RGB JPEG','90° rotation of 1280 × 720'])
    arrow(324,213,355,213)
    box(365,160,350,112,'2 · Door-position head',['10 × 15 gray + gradients → 425','Logistic regression + reference gate'])
    arrow(720,213,752,213)
    box(762,160,298,112,'3 · Confirm Open',['Closed → stop; Unknown → stop','Only confirmed Open continues'])
    text(40,303,'OPEN-DOOR BRANCH / 3 LETTERBOXED RGB VIEWS, EACH 192 × 320',13,'#14796d',700)
    svg.append('<rect x="40" y="325" width="1020" height="620" rx="12" fill="#e9f0e8"/>')
    text(62,359,'MobileNetV3-Small encoder · 927,008 parameters · one set of weights shared across crops',18,weight=600)
    for x,label in ((62,'STAGE'),(143,'OPERATION'),(483,'OUTPUT [VIEWS, C, H, W]'),(790,'PARAMETERS'),(930,'WEIGHTS')):text(x,393,label,11,'#526e66',700)
    for i,layer in enumerate(data['cnn']['layers']):
        y=424+i*36
        if i>=9:svg.append(f'<rect x="52" y="{y-23}" width="996" height="33" rx="4" fill="#d6e7db"/>')
        text(62,y,str(i).zfill(2),14)
        text(143,y,layer['name']+(' + skip' if layer['residual'] else ''),15)
        text(483,y,' × '.join(map(str,layer['output'])),15)
        text(790,y,f"{layer['parameters']:,}",14)
        text(930,y,'Fine-tuned' if layer['fine_tuned'] else 'Frozen',13)
    text(62,916,'ImageNet classification layer removed. Output is a visual descriptor, not an object label.',14,'#526e66')
    box(40,974,303,122,'4 · Spatial pooling',['2 × 2 cells · mean + max','3 × 4 × 2 × 576 = 13,824','+ 6,076 HOG / gray features'])
    arrow(347,1034,372,1034)
    box(382,974,335,122,'5 · Two tree ensembles',['19,900 features → 128 fusion trees','6,076 features → 128 veto trees','Both must accept Clear'])
    arrow(721,1034,751,1034)
    box(762,974,298,122,'6 · Fresh + stable',['Frame age ≤ 3 seconds','3 accepted Clear observations','Blocked warns immediately'])
    text(40,1140,'OUTPUT',12,'#14796d',700)
    for x,label,color in ((40,'Closed','#365e86'),(270,'Open · clear','#165940'),(500,'Open · blocked','#932e27'),(775,'Unknown','#7a5e29')):
        text(x,1176,label,24,color,600)
    text(40,1225,'Fixed-view scene classification. No object boxes or 3D clearance measurement. Advisory installation.',14,'#526e66')
    text(40,1255,data['model_id'],12,'#526e66')
    return ''.join(svg)+ '</g></svg>'


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, default=ROOT/'review/model-explorer')
    parser.add_argument('--deployment', type=Path, default=ROOT/'data/models/deployment.json',
                        help='A saved deployment record for the Small context encoder.')
    args = parser.parse_args()
    if PIL.__version__ != '10.2.0':
        raise ValueError('Use PYTHONPATH=data/pi-preprocessing to match Pi preprocessing.')
    deployment = json.loads(args.deployment.read_bytes())
    if deployment.get('operational_trial_verified') is True:
        parser.error('Pass a saved Small-model deployment record. See capture_service/DETECTOR_GUIDE.md for v40.')
    model_path = ROOT/'data/models'/deployment['model_folder']/'active.json'
    if digest(model_path) != deployment['model_sha256']:
        raise ValueError('Deployment record and model bytes differ.')
    payload = json.loads(model_path.read_bytes()); model = LinearSceneClassifier.load(model_path)
    head = payload['clearance_model']; task = head.get('task','clearance_context')
    if task != 'clearance_context':
        raise ValueError('This explainer currently describes the verified Small context encoder only.')
    source = ROOT/'data/models/gpu-v27-gentle'
    if digest(source/'head.json') != head['training']['encoder_source_head_sha256']:
        raise ValueError('The activation checkpoint does not match the deployed encoder source.')
    source_head = json.loads((source/'head.json').read_bytes())
    torch.set_num_threads(4); torch.hub.set_dir(str(ROOT/'data/models/embedding-v1/pretrained-cache'))
    network = Network(task); network.load_state_dict(torch.load(source/'weights.pt',weights_only=True)); network.eval()
    layers = describe_layers(network)
    audit_path = ROOT/deployment.get('comparison_path','data/audit/gpu-v27/final-tight-comparison.json')
    audit = json.loads(audit_path.read_bytes())
    if audit['models']['candidate'] != deployment['model_sha256']:
        raise ValueError('Example audit belongs to another model.')
    clear_group = deployment.get('explorer_clear_group','recent-v16-morning-clear')
    selections = [('Door closed','closed','closed-hourly-later'),('Open and clear','open_clear',clear_group),
                  ('Raised hatch','open_blocked','hatch-cycle-one'),('Person in doorway','open_blocked','bike-and-person'),
                  ('Door moving / uncertain','unknown','opening-two')]
    examples = []; maximum_error = 0
    for title,state,group in selections:
        requested_id = deployment.get('explorer_clear_id') if state=='open_clear' else None
        row = next(r for r in audit['results']['candidate'] if r['state']==state and r['group']==group
                   and (requested_id is None or r['id']==requested_id))
        raw = Path(row['path']).read_bytes()
        if hashlib.sha256(raw).hexdigest() != row['image_sha256']:
            raise ValueError('Example JPEG changed.')
        image = Image.open(BytesIO(raw)).convert('RGB'); pixels = crops(image,task)
        tensor = np.ascontiguousarray(((pixels.astype(np.float32)/255-MEAN)/STD).transpose(0,3,1,2))
        maps = []; x = torch.from_numpy(tensor)
        with torch.inference_mode():
            for spec,module in zip(layers,network.features):
                x = module(x); array = x.numpy()
                maps.append([atlas(array[roi],spec['channels']) for roi in range(3)])
            h,w = network.grid; parts = []
            for y0,y1 in ((0,h//2),(h//2,h)):
                for x0,x1 in ((0,w//2),(w//2,w)):
                    cell = x[:,:,y0:y1,x0:x1];parts.extend((cell.mean((2,3)),cell.amax((2,3))))
            torch_features = torch.cat(parts,dim=1).reshape(1,-1).numpy()
        embedding = model.clearance_model.session.run(['features'],{'images':tensor})[0]
        maximum_error = max(maximum_error,float(np.max(np.abs(embedding-torch_features))))
        # FP32 Torch/ORT kernels need not accumulate in the same order. Require
        # tight absolute+relative parity, then separately require exact forest
        # decisions/leaf averages below; do not round the exported evidence.
        np.testing.assert_allclose(embedding,torch_features,atol=2e-4,rtol=1e-4)
        detail = extract_features(raw); features = np.concatenate((detail,embedding.ravel()))
        fusion = forest_trace(model.clearance_model,features); guard = forest_trace(model.clearance_model.guard,detail)
        assessment = model.clearance_model.predict(raw,rotation_degrees=90)
        if (assessment.get('fusion_score') is not None and
                (abs(fusion['average']-assessment['fusion_score'])>1e-9 or abs(guard['average']-assessment['edge_guard_score'])>1e-9)):
            raise ValueError('Tree trace does not match deployed inference.')
        prediction = model.predict(raw,rotation_degrees=90); door = model.door_model.predict(raw,rotation_degrees=90)
        door_box = tuple(round(v*(image.width if i%2==0 else image.height)) for i,v in enumerate(payload['door_model']['roi']))
        examples.append({'title':title,'id':row['id'],'group':group,'expected':row['expected'],
                         'image':image_uri(image,photo=True),'cnn_crops':[image_uri(Image.fromarray(crop)) for crop in pixels],
                         'door_crop':image_uri(image.crop(door_box).convert('L').resize((10,15),Image.Resampling.BILINEAR)),
                         'maps':maps,'prediction':{k:prediction.get(k) for k in ('state','door_state','clearance_evaluated','clearance_score','rejection_reason')},
                         'door':{k:door.get(k) for k in ('state','candidate_state','confidence','reference_rms','probabilities','rejection_reason')},
                         'fusion':fusion,'guard':guard,'assessment':assessment})
    version = re.search(r'(?:^|-)v\d+(?:-|$)',deployment['model_folder'])
    display_version = deployment.get('display_version',version.group().strip('-') if version else deployment['model_folder'])
    guard_counts = head['guard_model'].get('training',{}).get('real_fit_counts',{})
    data = {'generated_at':datetime.now(timezone.utc).isoformat(),'model_id':payload['model_id'],'model_sha256':deployment['model_sha256'],'display_version':display_version,
            'encoder_sha256':head['onnx_sha256'],'activation_max_abs_error':maximum_error,'encoder_parameters':sum(l['parameters'] for l in layers),
            'door':{'roi':payload['door_model']['roi'],'features':425,'references':len(payload['door_model']['references']),**payload['door_model']['thresholds']},
            'cnn':{'task':task,'rois':CONFIG[task]['rois'],'size':CONFIG[task]['size'],'mean':MEAN.tolist(),'std':STD.tolist(),'layers':layers},
            'edges':[{'name':name,'roi':list(box),'size':list(size),'hog_count':(size[0]//8-1)*(size[1]//8-1)*36,'gray_count':size[0]//4*(size[1]//4)} for name,box,size in REGIONS],
            'thresholds':{'fusion':head['fusion_threshold'],'veto':head['guard_threshold'],**head['thresholds']},
            'feature_count':len(head['mean']),'fusion_trees':len(head['trees']),'veto_trees':len(head['guard_model']['trees']),
            'training':{'encoder_sources':source_head['training']['fit_originals'],'encoder_fit_counts':source_head['training']['fit_counts'],'final_open_sources':head['training']['fit_originals'],'fit_counts':head['training']['fit_counts'],
                        'veto_sources':sum(guard_counts.values()),'veto_fit_counts':guard_counts},
            'policy':{'clear_samples':3,'max_frame_age_seconds':3},'examples':examples}
    args.output.mkdir(parents=True,exist_ok=True)
    encoded = json.dumps(data,separators=(',',':'),allow_nan=False).replace('<','\\u003c')
    (args.output/'explorer-data.json').write_text(encoded+'\n',encoding='utf-8')
    static = ROOT/'desktop_review/static'
    template = (static/'model-explorer.html').read_text(encoding='utf-8')
    hosted = template.replace('MODEL_DATA_PLACEHOLDER',encoded)
    (args.output/'index.html').write_text(hosted,encoding='utf-8')
    standalone = hosted.replace('<link rel="stylesheet" href="/static/model-explorer.css">','<style>'+(static/'model-explorer.css').read_text(encoding='utf-8')+'</style>')
    standalone = standalone.replace('<script src="/static/model-explorer.js" defer></script>','<script defer>'+(static/'model-explorer.js').read_text(encoding='utf-8')+'</script>')
    standalone = standalone.replace('<script src="/static/model-guide.js" defer></script>','<script defer>'+(static/'model-guide.js').read_text(encoding='utf-8')+'</script>')
    (args.output/'garage-model-explorer.html').write_text(standalone,encoding='utf-8')
    (args.output/'garage-model-layers.svg').write_text(layer_diagram(data),encoding='utf-8')
    contact = Image.new('RGB',(len(examples)*180,345),'white');draw=ImageDraw.Draw(contact)
    for i,example in enumerate(examples):
        source_image=Image.open(BytesIO(base64.b64decode(example['image'].split(',')[1])));source_image.thumbnail((170,300));contact.paste(source_image,(i*180,30));draw.text((i*180+4,8),example['title'],fill='black')
    contact.save(args.output/'example-contact-sheet.jpg')
    print(json.dumps({'model_id':data['model_id'],'examples':len(examples),'layers':len(layers),'encoder_parameters':data['encoder_parameters'],
                      'torch_onnx_max_abs_error':maximum_error,'standalone_bytes':(args.output/'garage-model-explorer.html').stat().st_size,'output':str(args.output)}))


if __name__=='__main__':
    main()
