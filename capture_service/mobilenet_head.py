"""Hash-verified, fixed-view MobileNet heads. CPU inference only; no controls."""
import base64
import hashlib
from io import BytesIO
import json
import math
from pathlib import Path
import sys

import numpy as np
from PIL import Image

INPUT = {'width':720,'height':1280,'rotation_degrees':90}
CONFIG = {
    'door': {'feature_schema':'mobilenetv3small-door-roi-v1','rois':[[0,38,288,512]],
             'size':[160,224],'classes':['closed','open','unknown']},
    'door_context': {'feature_schema':'mobilenetv3small-door-height-v1','rois':[[0,0,400,1280]],
                     'size':[192,320],'classes':['closed','open','unknown']},
    'clearance': {'feature_schema':'mobilenetv3small-clearance-rois-v1',
                  'rois':[[180,390,520,1280],[280,350,720,1000]],
                  'size':[192,320],'classes':['clear','blocked']},
    'clearance_context': {'feature_schema':'mobilenetv3small-clearance-context-rois-v1',
                         'rois':[[0,0,720,1280],[180,390,520,1280],[280,350,720,1000]],
                         'size':[192,320],'classes':['clear','blocked']}}
# Experimental variants keep the calibrated camera geometry and explicit ROIs.
for _task,_backbone,_channels,_size,_strip in (
        ('clearance_small_hr','mobilenet_v3_small',576,[256,448],False),
        ('clearance_large','mobilenet_v3_large',960,[192,320],False),
        ('clearance_large_hr','mobilenet_v3_large',960,[256,448],False),
        ('clearance_strip','mobilenet_v3_small',576,[160,448],True)):
    CONFIG[_task]={'feature_schema':'cnn-'+_task.replace('_','-')+'-v2',
        'rois':[list(r) for r in CONFIG['clearance_context']['rois']]+([[210,470,460,1280]] if _strip else []),
        'size':_size,'classes':['clear','blocked'],'backbone':_backbone,'channels':_channels}
MEAN = np.array([.485,.456,.406],dtype=np.float32)
STD = np.array([.229,.224,.225],dtype=np.float32)
_NORMALIZED_BYTES = ((np.arange(256, dtype=np.float32)[:, None]/255-MEAN)/STD).T.copy()
_PADDING_BYTES = tuple(round(float(value)*255) for value in MEAN)


def crops(image, task):
    """Letterbox every critical region in full; never center-crop obstacles away."""
    config=CONFIG[task]
    return letterboxed_regions(image, config['rois'], config['size'])


def letterboxed_regions(image, rois, size):
    if image.size!=(720,1280):raise ValueError('Camera dimensions differ from MobileNet calibration.')
    result=[]
    rgb = image.convert('RGB')
    for roi in rois:
        crop=rgb.crop(roi);crop.thumbnail(tuple(size),Image.Resampling.BILINEAR)
        canvas=Image.new('RGB',tuple(size),tuple(round(float(x)*255) for x in MEAN))
        canvas.paste(crop,((canvas.width-crop.width)//2,(canvas.height-crop.height)//2))
        result.append(np.asarray(canvas,dtype=np.uint8))
    return np.stack(result)


def normalized_letterboxed_regions(image, rois, size):
    """Return identical calibrated float32 inputs with fewer temporary images."""
    if image.size != (720, 1280):
        raise ValueError('Camera dimensions differ from MobileNet calibration.')
    width, height = size
    output = np.empty((len(rois), 3, height, width), dtype=np.float32)
    rgb = image if image.mode == 'RGB' else image.convert('RGB')
    for index, roi in enumerate(rois):
        crop = rgb.crop(roi)
        crop.thumbnail(tuple(size), Image.Resampling.BILINEAR)
        left, top = (width-crop.width)//2, (height-crop.height)//2
        pixels = np.asarray(crop, dtype=np.uint8)
        for channel in range(3):
            plane = output[index, channel]
            plane.fill(_NORMALIZED_BYTES[channel, _PADDING_BYTES[channel]])
            plane[top:top+crop.height, left:left+crop.width] = _NORMALIZED_BYTES[channel, pixels[..., channel]]
    return output


def quality_ok(image):
    gray=np.asarray(image.convert('L').crop(CONFIG['door']['rois'][0]),dtype=np.float32)/255
    contrast=float(np.quantile(gray,.95)-np.quantile(gray,.05))
    noise=float(np.abs(np.diff(gray,axis=1)).mean())
    return contrast>=.025 and noise<.18


class MobileNetHead:
    @classmethod
    def from_dict(cls,payload):
        task=payload.get('task');config=CONFIG.get(task) if isinstance(task,str) else None
        if (config is None or payload.get('schema_version')!=1 or type(payload.get('schema_version')) is not int
                or payload.get('input')!=INPUT or payload.get('feature_schema')!=config['feature_schema']
                or payload.get('rois')!=config['rois'] or payload.get('size')!=config['size']
                or payload.get('classes')!=config['classes']):raise ValueError('Invalid MobileNet calibration.')
        if any(payload.get(k)!=config[k] for k in ('backbone','channels') if k in config):raise ValueError('Invalid CNN backbone calibration.')
        encoded=payload.get('onnx_base64')
        limit=32 if 'backbone' in config else 16
        if not isinstance(encoded,str) or len(encoded)>limit*1024*1024:raise ValueError('Invalid MobileNet bytes.')
        try:raw=base64.b64decode(encoded,validate=True)
        except ValueError as exc:raise ValueError('Invalid MobileNet encoding.') from exc
        if not raw or hashlib.sha256(raw).hexdigest()!=payload.get('onnx_sha256'):raise ValueError('MobileNet checksum mismatch.')
        thresholds=payload.get('thresholds',{})
        is_door=task.startswith('door')
        names=('closed_min','open_min') if is_door else ('clear_max','blocked_min')
        if set(thresholds)!=set(names) or any(type(thresholds[k]) not in (int,float) or not math.isfinite(thresholds[k]) or not 0<thresholds[k]<1 for k in names):
            raise ValueError('Invalid MobileNet thresholds.')
        if is_door and min(thresholds.values())<.5:raise ValueError('Door confidence must exceed .5.')
        if not is_door and thresholds['clear_max']>=thresholds['blocked_min']:raise ValueError('Clearance thresholds overlap.')
        if any(not isinstance(payload.get(k),str) or not 1<=len(payload[k])<=200 for k in ('model_id','trained_at')):
            raise ValueError('MobileNet identity is missing.')
        vendor=Path(__file__).resolve().parent/'vendor'
        if vendor.is_dir() and str(vendor) not in sys.path:sys.path.insert(0,str(vendor))
        try:import onnxruntime as ort
        except ImportError as exc:raise ValueError('The MobileNet CPU runtime is unavailable.') from exc
        options=ort.SessionOptions();options.intra_op_num_threads=2;options.inter_op_num_threads=1
        options.add_session_config_entry('session.intra_op.allow_spinning','0')
        options.add_session_config_entry('session.inter_op.allow_spinning','0')
        try:session=ort.InferenceSession(raw,options,providers=['CPUExecutionProvider'])
        except Exception as exc:raise ValueError('Could not load the verified MobileNet graph.') from exc
        width,height=config['size']
        if (len(session.get_inputs())!=1 or session.get_inputs()[0].name!='images'
                or session.get_inputs()[0].shape!=[len(config['rois']),3,height,width]
                or len(session.get_outputs())!=1 or session.get_outputs()[0].name!='logits'
                or session.get_outputs()[0].shape!=[1,len(config['classes'])]):raise ValueError('Unexpected MobileNet graph interface.')
        result=cls();result.task=task;result.session=session;result.thresholds=thresholds
        result.min_confidence=min(thresholds.values()) if is_door else .5
        result.clear_max=thresholds.get('clear_max');result.payload={k:v for k,v in payload.items() if k!='onnx_base64'}
        return result

    def metadata(self):
        return {**json.loads(json.dumps(self.payload)),'available':True,'backend':'onnxruntime-cpu','threads':2}

    def predict(self,jpeg,*,rotation_degrees=90):
        try:
            if type(rotation_degrees) is not int or rotation_degrees!=90:raise ValueError('Camera rotation differs from MobileNet calibration.')
            with Image.open(BytesIO(jpeg)) as image:
                if image.size!=(720,1280) or not quality_ok(image):raise ValueError('Frame has unsupported dimensions or insufficient usable contrast.')
                array=crops(image,self.task).astype(np.float32)/255
            inputs=np.ascontiguousarray(((array-MEAN)/STD).transpose(0,3,1,2))
            logits=np.asarray(self.session.run(['logits'],{'images':inputs})[0],dtype=np.float64)
            if logits.shape!=(1,len(CONFIG[self.task]['classes'])) or not np.isfinite(logits).all():raise ValueError('Invalid MobileNet output.')
            ex=np.exp(logits[0]-logits.max());probabilities=ex/ex.sum()
            if self.task.startswith('door'):
                candidate=CONFIG['door']['classes'][int(np.argmax(probabilities))]
                confidence=float(probabilities.max())
                accepted=candidate in ('closed','open') and confidence>=self.thresholds[candidate+'_min']
                return {'state':candidate if accepted else 'unknown','candidate_state':candidate,'confidence':confidence,
                        'view_match':accepted,'reference_rms':None,'probabilities':dict(zip(CONFIG['door']['classes'],map(float,probabilities))),
                        'rejection_reason':None if accepted else 'low_confidence','error':None}
            score=float(probabilities[1])
            state='open_clear' if score<=self.clear_max else 'open_blocked' if score>=self.thresholds['blocked_min'] else 'unknown'
            return {'state':state,'blocked_score':score,'error':None}
        except Exception as exc:
            return {'state':'unknown','candidate_state':None,'confidence':None,'view_match':False,'reference_rms':None,
                    'blocked_score':None,'probabilities':{},'rejection_reason':'invalid_frame','error':str(exc)[:300]}
