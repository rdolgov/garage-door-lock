"""Fit a clear-only semantic reference bank under the frozen positive protocol.

No obstacle/closed/unknown image is read until encoder, bank and threshold have
been frozen. The threshold uses only the six declared real CLEAR validation
images. Model, geometry and numerical rule were preregistered in the protocol.
"""
import argparse
from collections import Counter
from datetime import datetime, timezone
from io import BytesIO
import hashlib
import json
from pathlib import Path
import sys
import time

import numpy as np
from PIL import Image, ImageEnhance
import torch
from torch import nn
from torch.nn import functional as F
from torchvision.models import mobilenet_v3_small, MobileNet_V3_Small_Weights

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'capture_service'))
from embedding_clearance import INPUT, ROIS, preprocess_image
from clear_embedding import ClearEmbedding, FEATURE_SCHEMA, SCORE_RULE, PATCH_COUNT, DIMENSIONS, score_features


class LocalEncoder(nn.Module):
    def __init__(self):
        super().__init__()
        self.features=mobilenet_v3_small(weights=MobileNet_V3_Small_Weights.IMAGENET1K_V1,progress=False).features[:9]

    def forward(self, images):
        lower=images
        for index,block in enumerate(self.features):
            lower=block(lower)
            if index==3:
                local=F.avg_pool2d(lower,4)
        semantic=F.avg_pool2d(lower,2)
        local=local/(local.square().sum(1,keepdim=True).sqrt()+1e-6)
        semantic=semantic/(semantic.square().sum(1,keepdim=True).sqrt()+1e-6)
        patches=torch.cat((local,semantic),dim=1)
        patches=patches/(patches.square().sum(1,keepdim=True).sqrt()+1e-6)
        return patches.permute(0,2,3,1).reshape(-1,70,DIMENSIONS)


def extract(encoder, images, batch_size=8):
    result=[]
    with torch.inference_mode():
        for offset in range(0,len(images),batch_size):
            inputs=np.concatenate([preprocess_image(image) for image in images[offset:offset+batch_size]])
            result.append(encoder(torch.from_numpy(inputs)).numpy().reshape(-1,PATCH_COUNT,DIMENSIONS))
    return np.concatenate(result).astype(np.float32)


def digest(path):return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def checked_image_bytes(row):
    data = Path(row['path']).read_bytes()
    if hashlib.sha256(data).hexdigest() != row.get('image_sha256'):
        raise ValueError('Image changed from reviewed protocol: '+row['id'])
    return data


def validate_positive_protocol(protocol):
    train, calibrate = protocol['fit_clear'], protocol['calibrate_clear']
    if len(train)!=14 or len(calibrate)!=6 or any(row['label']!='clear' for row in train+calibrate):
        raise ValueError('Positive-only protocol requires 14 fit CLEAR and 6 calibration CLEAR images.')
    if {row['event_id'] for row in train} & {row['event_id'] for row in calibrate}:
        raise ValueError('Clear training and calibration events overlap.')
    if {row['id'] for row in train} & {row['id'] for row in calibrate}:
        raise ValueError('Clear training and calibration images overlap.')
    if digest(protocol['source_manifest']) != protocol['source_manifest_sha256']:
        raise ValueError('Source split manifest changed from the positive-only protocol.')
    roles = {row['id']: row for row in protocol['cases']}
    for rows, permission in ((train, 'fit_allowed'), (calibrate, 'threshold_calibration_allowed')):
        if any(not roles[row['id']].get(permission) for row in rows):
            raise ValueError('Positive-only source is not permitted for this fitting role.')


def evaluate_uncertainty(runtime, protocol):
    """Descriptive branch outputs only: these labels are not hard truth."""
    rows=[]
    for row in protocol['cases']:
        if row.get('binary_hard_truth') or row.get('evaluation_tier')!='review_uncertainty':
            continue
        if row['label'] not in ('clear', 'blocked', 'ambiguous'):
            continue
        rows.append({'id':row['id'],'label':row['label'],'event':row['event_id'],
                     'object_family':row.get('object_family'),'tier':'review_uncertainty',
                     'hard_truth_accuracy_eligible':False,
                     **runtime.predict(checked_image_bytes(row))})
    return rows


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--protocol',type=Path,default=Path('data/training-clear-only-v1/protocol-manifest.json'))
    parser.add_argument('--output',type=Path,default=Path('data/models/clear-embedding-v1'))
    args=parser.parse_args();args.output.mkdir(parents=True,exist_ok=True)
    if (args.output/'model.json').exists():raise FileExistsError('Choose a new output path; frozen candidate exists.')
    protocol=json.loads(args.protocol.read_text());train=protocol['fit_clear'];calibrate=protocol['calibrate_clear']
    validate_positive_protocol(protocol)
    images=[];provenance=[]
    for row in train:
        source=Image.open(BytesIO(checked_image_bytes(row))).convert('RGB')
        images.append(source);provenance.append({'id':row['id'],'event':row['event_id'],'transform':'original'})
        for kind,factor in [('brightness',.7),('brightness',.85),('brightness',1.15),('brightness',1.3),('contrast',.7),('contrast',1.3)]:
            transform=ImageEnhance.Brightness if kind=='brightness' else ImageEnhance.Contrast
            changed=transform(source).enhance(factor);encoded=BytesIO();changed.save(encoded,'JPEG',quality=60)
            images.append(Image.open(BytesIO(encoded.getvalue())).convert('RGB'))
            provenance.append({'id':row['id'],'event':row['event_id'],'transform':kind,'factor':factor,'jpeg_quality':60})
    torch.set_num_threads(4)
    torch.hub.set_dir(str(Path('data/models/embedding-v1/pretrained-cache').resolve()))
    encoder=LocalEncoder().eval();references=extract(encoder,images)
    calibration_images=[Image.open(BytesIO(checked_image_bytes(row))).convert('RGB') for row in calibrate]
    calibration_features=extract(encoder,calibration_images)
    scores=[score_features(features,references)[0] for features in calibration_features]
    threshold=max(.02,max(scores)*1.2+.01)
    reference_path=args.output/'references.npz';np.savez_compressed(reference_path,references=references)
    encoder_path=args.output/'local-encoder.onnx'
    torch.onnx.export(encoder,torch.zeros(3,3,320,224),str(encoder_path),dynamo=False,opset_version=18,
      input_names=['images'],output_names=['patches'],dynamic_axes={'images':{0:'batch'},'patches':{0:'batch'}})
    now=datetime.now(timezone.utc).isoformat()
    payload={'schema_version':1,'feature_schema':FEATURE_SCHEMA,'input':INPUT,'rois':ROIS,'score_rule':SCORE_RULE,
      'encoder':{'file':encoder_path.name,'sha256':digest(encoder_path)},
      'references':{'file':reference_path.name,'sha256':digest(reference_path),'count':len(references)},
      'threshold':threshold,'model_id':'clear-only-local-mobilenet-'+now[:19].replace(':','').replace('-',''),
      'trained_at':now,'deployable':False,
      'training':{'protocol_sha256':digest(args.protocol),'fit_ids':[row['id'] for row in train],
        'calibration_ids':[row['id'] for row in calibrate],'fit_reference_count':len(references),'provenance':provenance,
        'calibration_scores':scores,'threshold_rule':'max(.02,1.2*max6CLEARcalibrationscores+.01)',
        'obstacle_labels_used':False,'pretrained_weights':'https://download.pytorch.org/models/mobilenet_v3_small-047dcff4.pth',
        'warnings':['Only conditioned on an independent fresh calibrated door-OPEN gate.',
                    'Empirical ROIs are not a physical sweep-volume calibration.',
                    'Failed matches mean clearance unconfirmed, not identified obstacle.',
                    'Clear-only fitting cannot guarantee rejection of low-contrast or subresolution objects.']}}
    artifact=args.output/'model.json';artifact.write_text(json.dumps(payload,separators=(',',':'),allow_nan=False)+'\n')
    frozen={'frozen_at':datetime.now(timezone.utc).isoformat(),'model_sha256':digest(artifact),
            'encoder_sha256':digest(encoder_path),'references_sha256':digest(reference_path),
            'protocol_sha256':digest(args.protocol),'obstacles_read_before_freeze':False}
    (args.output/'freeze.json').write_text(json.dumps(frozen,indent=2))
    print(json.dumps({'frozen':frozen,'threshold':threshold,'calibration_scores':scores}),flush=True)
    # All normality parameters are now immutable. Only positive parity checks
    # run before the evaluation-only obstacle paths below are opened.
    runtime=ClearEmbedding(artifact,threads=4)
    parity=[]
    for row,expected in zip(calibrate,scores):
        pred=runtime.predict(Path(row['path']).read_bytes());parity.append(abs(pred['score']-expected))
    if max(parity)>.0002:raise RuntimeError('ONNX and training embeddings differ.')
    results={}
    evaluation=[row for row in protocol['cases'] if row.get('binary_hard_truth')]
    rows=[]
    for row in evaluation:
        start=time.monotonic();pred=runtime.predict(Path(row['path']).read_bytes())
        rows.append({'id':row['id'],'label':row['label'],'event':row['event_id'],
          'role':row['training_role'],'milliseconds':(time.monotonic()-start)*1000,**pred})
    results['real']=rows
    results['manual_open_uncertainty']=evaluate_uncertainty(runtime,protocol)
    for name,folder in [('old90','development'),('old100','heldout')]:
        directory=Path('data/audit/frozen-cases-v1')/folder;manifest=json.loads((directory/'manifest.json').read_text());rows=[]
        for row in manifest['cases']:
            if row['expected']=='closed':continue
            rows.append({'id':row['case_id'],'label':'clear' if row['expected']=='open_clear' else 'blocked',
                         **runtime.predict((directory/row['image']).read_bytes())})
        results[name+'_development']=rows
    report={'model_id':payload['model_id'],'freeze':frozen,'threshold':threshold,
      'calibration_scores':scores,'onnx_score_max_error':max(parity),
      'encoder_bytes':encoder_path.stat().st_size,'reference_bytes':reference_path.stat().st_size,
      'summary':{key:dict(Counter((r.get('role','evaluation')+':'+r['label']+' -> '+r['state']) for r in rows)) for key,rows in results.items()},
      'results':results,'new120_opened':False,
      'limitations':protocol.get('reporting',[])+[
          'Uncertainty-tier manual labels are descriptive and excluded from hard-truth accuracy.',
          'Independent real-clear acceptance must be reported alongside obstacle rejection.',
          'Old90/consumed100 are development regressions, not independent test evidence.'],
      'primary_sources':['https://openaccess.thecvf.com/content/CVPR2022/html/Roth_Towards_Total_Recall_in_Industrial_Anomaly_Detection_CVPR_2022_paper.html',
                         'https://docs.pytorch.org/vision/stable/models/generated/torchvision.models.mobilenet_v3_small.html']}
    (args.output/'report.json').write_text(json.dumps(report,indent=2,allow_nan=False)+'\n')
    print(json.dumps({key:value for key,value in report.items() if key!='results'},indent=2))


if __name__=='__main__':main()
