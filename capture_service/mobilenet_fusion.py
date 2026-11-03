"""MobileNet context plus detailed HOG features, with an exported tree head."""
import base64
import hashlib
from io import BytesIO
import json
import math
from pathlib import Path
import sys

import numpy as np
from PIL import Image

from mobilenet_head import CONFIG,INPUT,MEAN,STD,crops,quality_ok
from spatial_clearance import extract_features,FEATURE_COUNT as HOG_COUNT,SpatialClearanceClassifier

FEATURE_SCHEMA='mobilenetv3small-hog-fusion-v1'
VARIABLE_FEATURE_SCHEMA='cnn-spatial-hog-fusion-v2'
FEATURE_COUNT=HOG_COUNT+3*4608


class MobileNetFusion:
    @classmethod
    def from_dict(cls,payload):
        schema=payload.get('feature_schema')
        if (payload.get('schema_version')!=1 or type(payload.get('schema_version')) is not int
                or schema not in (FEATURE_SCHEMA,VARIABLE_FEATURE_SCHEMA) or payload.get('input')!=INPUT):raise ValueError('Invalid fusion model calibration.')
        task=payload.get('task','clearance_context')
        if schema==FEATURE_SCHEMA:
            if task!='clearance_context':raise ValueError('Legacy fusion requires its original calibration.')
        elif task not in CONFIG or 'backbone' not in CONFIG[task] or any(payload.get(k)!=CONFIG[task][k] for k in ('backbone','channels','size','rois')):
            raise ValueError('Invalid variable CNN calibration.')
        config=CONFIG[task];embedding_count=len(config['rois'])*config.get('channels',576)*8
        feature_count=HOG_COUNT+embedding_count
        result=cls();result.mean=np.asarray(payload['mean'],dtype=np.float64);result.scale=np.asarray(payload['scale'],dtype=np.float64)
        result.task=task;result.embedding_count=embedding_count;result.feature_count=feature_count
        if (result.mean.shape!=(feature_count,) or result.scale.shape!=(feature_count,) or not np.isfinite(result.mean).all()
                or not np.isfinite(result.scale).all() or np.any(result.scale<1e-6)):raise ValueError('Invalid fusion normalization.')
        thresholds=payload.get('thresholds',{});result.clear_max=thresholds.get('clear_max');result.blocked_min=thresholds.get('blocked_min')
        if (type(result.clear_max) not in (int,float) or type(result.blocked_min) not in (int,float)
                or not 0<result.clear_max<result.blocked_min<1):raise ValueError('Invalid fusion thresholds.')
        result.guard=None;result.fusion_threshold=None;result.guard_threshold=None
        if 'guard_model' in payload:
            result.guard=SpatialClearanceClassifier.from_dict(payload['guard_model'])
            result.fusion_threshold=payload.get('fusion_threshold');result.guard_threshold=payload.get('guard_threshold')
            if any(type(v) not in (int,float) or not math.isfinite(v) or not 0<v<1 for v in (result.fusion_threshold,result.guard_threshold)):
                raise ValueError('Invalid independent edge veto thresholds.')
            if result.clear_max!=.5:raise ValueError('Guarded fusion uses normalized evidence at .5.')
        result.trees=[]
        if not isinstance(payload.get('trees'),list) or not 1<=len(payload['trees'])<=256:raise ValueError('Invalid fusion forest.')
        for tree in payload['trees']:
            count=len(tree['feature'])
            if not 1<=count<=10000:raise ValueError('Invalid fusion tree size.')
            arrays={k:np.asarray(tree[k],dtype=np.float64) for k in ('feature','threshold','left','right','blocked_probability')}
            if any(a.shape!=(count,) or not np.isfinite(a).all() for a in arrays.values()):raise ValueError('Invalid fusion tree arrays.')
            if np.any((arrays['blocked_probability']<0)|(arrays['blocked_probability']>1)):raise ValueError('Invalid fusion leaf values.')
            for i,feature in enumerate(arrays['feature']):
                if feature==-2:continue
                if feature!=int(feature) or not 0<=feature<feature_count:raise ValueError('Invalid fusion feature index.')
                if any(arrays[k][i]!=int(arrays[k][i]) or not i<arrays[k][i]<count for k in ('left','right')):raise ValueError('Invalid fusion tree branch.')
            result.trees.append(arrays)
        encoded=payload.get('onnx_base64')
        if not isinstance(encoded,str) or len(encoded)>(32 if schema==VARIABLE_FEATURE_SCHEMA else 16)*1024*1024:raise ValueError('Invalid fusion encoder bytes.')
        raw=base64.b64decode(encoded,validate=True)
        if hashlib.sha256(raw).hexdigest()!=payload.get('onnx_sha256'):raise ValueError('Fusion encoder checksum mismatch.')
        try:
            vendor=Path(__file__).resolve().parent/'vendor'
            if vendor.is_dir() and str(vendor) not in sys.path:sys.path.insert(0,str(vendor))
            import onnxruntime as ort
            options=ort.SessionOptions();options.intra_op_num_threads=2;options.inter_op_num_threads=1
            options.add_session_config_entry('session.intra_op.allow_spinning','0');options.add_session_config_entry('session.inter_op.allow_spinning','0')
            result.session=ort.InferenceSession(raw,options,providers=['CPUExecutionProvider'])
        except Exception as exc:raise ValueError('Fusion CPU runtime could not load the verified encoder.') from exc
        if (len(result.session.get_inputs())!=1 or result.session.get_inputs()[0].name!='images'
                or result.session.get_inputs()[0].shape!=[len(config['rois']),3,config['size'][1],config['size'][0]] or len(result.session.get_outputs())!=1
                or result.session.get_outputs()[0].name!='features' or result.session.get_outputs()[0].shape!=[1,embedding_count]):raise ValueError('Invalid fusion encoder interface.')
        result.payload={k:v for k,v in payload.items() if k not in ('onnx_base64','trees','mean','scale','guard_model')}
        if result.guard:result.payload['guard_model']=result.guard.metadata()
        return result

    def metadata(self):
        return {**json.loads(json.dumps(self.payload)),'available':True,'backend':'onnxruntime-cpu+numpy-forest','threads':2}

    def score(self,features):
        if features.shape!=(self.feature_count,) or not np.isfinite(features).all():raise ValueError('Invalid fusion features.')
        z=((features-self.mean)/self.scale).astype(np.float32);scores=[]
        for tree in self.trees:
            node=0
            while tree['feature'][node]!=-2:
                index=int(tree['feature'][node]);node=int(tree['left'][node] if z[index]<=tree['threshold'][node] else tree['right'][node])
            scores.append(tree['blocked_probability'][node])
        return float(np.mean(scores))

    def predict(self,jpeg,*,rotation_degrees=90):
        try:
            if type(rotation_degrees) is not int or rotation_degrees!=90:raise ValueError('Fusion rotation differs from calibration.')
            with Image.open(BytesIO(jpeg)) as image:
                if image.size!=(720,1280) or not quality_ok(image):raise ValueError('Frame quality does not support a clearance assessment.')
                array=crops(image,self.task).astype(np.float32)/255
            tensor=np.ascontiguousarray(((array-MEAN)/STD).transpose(0,3,1,2))
            embedding=np.asarray(self.session.run(['features'],{'images':tensor})[0],dtype=np.float64)
            if embedding.shape!=(1,self.embedding_count):raise ValueError('Unexpected fusion embedding shape.')
            detail=extract_features(jpeg);raw_score=self.score(np.concatenate((detail,embedding.ravel())))
            score=raw_score;guard_score=None
            if self.guard:
                guard_score=self.guard.score_features(detail)
                score=min(1.,max(raw_score/self.fusion_threshold*.5,guard_score/self.guard_threshold*.5))
                if guard_score>=self.guard_threshold:score=max(score,self.blocked_min)
            return {'state':'open_clear' if score<=self.clear_max else 'open_blocked' if score>=self.blocked_min else 'unknown',
                    'blocked_score':score,'fusion_score':raw_score,'edge_guard_score':guard_score,'error':None}
        except Exception as exc:return {'state':'unknown','blocked_score':None,'error':str(exc)[:300]}
