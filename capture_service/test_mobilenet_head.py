import base64
from copy import deepcopy
import hashlib
from io import BytesIO
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import numpy as np
from PIL import Image,ImageDraw

from mobilenet_head import CONFIG,INPUT,MEAN,STD,MobileNetHead,crops,letterboxed_regions,normalized_letterboxed_regions
from mobilenet_fusion import MobileNetFusion,FEATURE_COUNT as FUSION_COUNT,FEATURE_SCHEMA as FUSION_SCHEMA,VARIABLE_FEATURE_SCHEMA


def picture(color=None):
    image=Image.new('RGB',(720,1280),color or 'white')
    if color is None:ImageDraw.Draw(image).rectangle((0,0,140,1280),fill='gray')
    data=BytesIO();image.save(data,'JPEG');return data.getvalue()


def payload(task='clearance_context'):
    raw=b'fixture-network';thresholds={'closed_min':.99,'open_min':.9} if task.startswith('door') else {'clear_max':.1,'blocked_min':.100001}
    return {'schema_version':1,'task':task,**deepcopy(CONFIG[task]),'input':dict(INPUT),
            'model_id':'test-cnn','trained_at':'2026-11-02','onnx_base64':base64.b64encode(raw).decode(),
            'onnx_sha256':hashlib.sha256(raw).hexdigest(),'thresholds':thresholds}


class Session:
    def __init__(self,task,logits):self.task=task;self.logits=logits;self.inputs=[]
    def get_inputs(self):
        config=CONFIG[self.task];w,h=config['size'];return [SimpleNamespace(name='images',shape=[len(config['rois']),3,h,w])]
    def get_outputs(self):return [SimpleNamespace(name='logits',shape=[1,len(CONFIG[self.task]['classes'])])]
    def run(self,names,inputs):
        self.inputs.append(inputs['images'])
        if isinstance(self.logits,Exception):raise self.logits
        return [np.array([self.logits],dtype=np.float32)]


class Options:
    def add_session_config_entry(self,*args):pass


def loaded(task,logits):
    session=Session(task,logits);runtime=SimpleNamespace(SessionOptions=Options,InferenceSession=lambda *a,**k:session)
    with patch.dict('sys.modules',{'onnxruntime':runtime}):model=MobileNetHead.from_dict(payload(task))
    return model,session


class MobileNetTests(unittest.TestCase):
    def test_fast_inputs_are_bit_identical_including_padding_and_color_conversion(self):
        pixels = (np.arange(720*1280*3, dtype=np.uint32) % 256).astype(np.uint8).reshape(1280,720,3)
        for mode in ('RGB','L','RGBA'):
            image = Image.fromarray(pixels).convert(mode)
            for task in ('door','clearance_context','clearance_large_hr','clearance_strip'):
                config = CONFIG[task]
                old = letterboxed_regions(image,config['rois'],config['size']).astype(np.float32)/255
                expected = np.ascontiguousarray(((old-MEAN)/STD).transpose(0,3,1,2))
                actual = normalized_letterboxed_regions(image,config['rois'],config['size'])
                self.assertTrue(np.array_equal(expected,actual),(mode,task))
                self.assertEqual(actual.dtype,np.float32)
                self.assertTrue(actual.flags.c_contiguous)

    def test_fast_inputs_reject_uncalibrated_camera_geometry(self):
        with self.assertRaisesRegex(ValueError,'dimensions'):
            normalized_letterboxed_regions(Image.new('RGB',(1280,720)),[[0,0,720,1280]],[192,320])

    def test_tampered_bytes_or_calibration_never_load(self):
        for key,value in [('onnx_sha256','bad'),('onnx_base64','%%%'),('size',[128,128]),('rois',[[0,0,720,1280]]),('classes',['blocked','clear'])]:
            p=payload();p[key]=value
            with self.assertRaises(ValueError):MobileNetHead.from_dict(p)
        p=payload();p['thresholds']={'clear_max':.6,'blocked_min':.5}
        with self.assertRaises(ValueError):MobileNetHead.from_dict(p)

    def test_clearance_threshold_and_no_weights_in_public_metadata(self):
        model,session=loaded('clearance_context',[6.,0.]);prediction=model.predict(picture())
        self.assertEqual(prediction['state'],'open_clear');self.assertNotIn('onnx_base64',model.metadata())
        self.assertEqual(session.inputs[0].shape,(3,3,320,192));self.assertTrue(session.inputs[0].flags.c_contiguous)
        model,_=loaded('clearance_context',[0.,6.]);self.assertEqual(model.predict(picture())['state'],'open_blocked')

    def test_door_classes_and_closed_confidence_gate(self):
        model,_=loaded('door_context',[5.,0.,0.]);self.assertEqual(model.predict(picture())['state'],'unknown')
        model,_=loaded('door_context',[8.,0.,0.]);self.assertEqual(model.predict(picture())['state'],'closed')
        model,_=loaded('door_context',[0.,8.,0.]);self.assertEqual(model.predict(picture())['state'],'open')
        model,_=loaded('door_context',[0.,0.,8.]);self.assertEqual(model.predict(picture())['state'],'unknown')

    def test_invalid_quality_rotation_and_backend_errors_revoke_clearance(self):
        model,session=loaded('clearance_context',[6.,0.])
        for raw,angle in [(picture('black'),90),(picture('white'),90),(picture('gray'),90),(b'broken',90),(picture(),0)]:
            self.assertEqual(model.predict(raw,rotation_degrees=angle)['state'],'unknown')
        self.assertEqual(len(session.inputs),0)
        for output in ([float('nan'),0.],RuntimeError('backend failed')):
            model,_=loaded('clearance_context',output);result=model.predict(picture())
            self.assertEqual(result['state'],'unknown');self.assertIsNone(result['blocked_score']);self.assertTrue(result['error'])

    def test_full_context_retains_pixels_outside_narrow_obstacle_crops(self):
        a=Image.open(BytesIO(picture()));b=a.copy();ImageDraw.Draw(b).rectangle((0,600,150,1100),fill='red')
        before=crops(a,'clearance_context');after=crops(b,'clearance_context')
        self.assertFalse(np.array_equal(before[0],after[0]));self.assertTrue(np.array_equal(before[1:],after[1:]))

    def test_larger_and_detail_heads_preserve_declared_input_geometry(self):
        for task in ('clearance_large','clearance_large_hr','clearance_small_hr','clearance_strip'):
            model,session=loaded(task,[6.,0.]);self.assertEqual(model.predict(picture())['state'],'open_clear')
            config=CONFIG[task];self.assertEqual(session.inputs[0].shape,(len(config['rois']),3,config['size'][1],config['size'][0]))
            p=payload(task);p['channels']=123
            with self.assertRaises(ValueError):MobileNetHead.from_dict(p)


class FusionTests(unittest.TestCase):
    def payload(self):
        p=payload();p.update(feature_schema=FUSION_SCHEMA,mean=[0.]*FUSION_COUNT,scale=[1.]*FUSION_COUNT,
            trees=[{'feature':[6076,-2,-2],'threshold':[.5,-2,-2],'left':[1,-1,-1],'right':[2,-1,-1],'blocked_probability':[.5,0.,1.]}])
        return p

    def load(self,value=0):
        session=Session('clearance_context',[0.,0.])
        session.get_outputs=lambda:[SimpleNamespace(name='features',shape=[1,3*4608])]
        session.run=lambda *args:[np.full((1,3*4608),value,dtype=np.float32)]
        with patch.dict('sys.modules',{'onnxruntime':SimpleNamespace(SessionOptions=Options,InferenceSession=lambda *a,**k:session)}):
            return MobileNetFusion.from_dict(self.payload())

    def test_fusion_uses_neural_features_and_rejects_invalid_frames(self):
        self.assertEqual(self.load(0).predict(picture())['state'],'open_clear')
        self.assertEqual(self.load(1).predict(picture())['state'],'open_blocked')
        self.assertEqual(self.load(0).predict(picture('black'))['state'],'unknown')
        self.assertEqual(self.load(0).predict(b'broken')['state'],'unknown')
        self.assertNotIn('onnx_base64',self.load(0).metadata())
        self.assertNotIn('trees',self.load(0).metadata())

    def test_cyclic_or_out_of_range_forest_cannot_load(self):
        for feature,left in [(6076,0),(FUSION_COUNT,1)]:
            p=self.payload();p['trees'][0]['feature'][0]=feature;p['trees'][0]['left'][0]=left
            with self.assertRaises(ValueError):MobileNetFusion.from_dict(p)

    def test_nonfinite_network_features_withhold_clearance(self):
        self.assertEqual(self.load(float('nan')).predict(picture())['state'],'unknown')

    def test_edge_veto_only_withdraws_clear(self):
        from spatial_clearance import FEATURE_SCHEMA,FEATURE_COUNT
        p=self.payload();p.update(fusion_threshold=.64,guard_threshold=.4,thresholds={'clear_max':.5,'blocked_min':.500001})
        p['guard_model']={'schema_version':1,'feature_schema':FEATURE_SCHEMA,'input':dict(INPUT),'kind':'forest',
            'mean':[0.]*FEATURE_COUNT,'scale':[1.]*FEATURE_COUNT,'thresholds':{'clear_max':.25,'blocked_min':.250001},
            'trees':[{'feature':[-2],'threshold':[-2.],'left':[-1],'right':[-1],'blocked_probability':[.8]}]}
        session=Session('clearance_context',[0.,0.]);session.get_outputs=lambda:[SimpleNamespace(name='features',shape=[1,3*4608])]
        session.run=lambda *args:[np.zeros((1,3*4608),dtype=np.float32)]
        with patch.dict('sys.modules',{'onnxruntime':SimpleNamespace(SessionOptions=Options,InferenceSession=lambda *a,**k:session)}):model=MobileNetFusion.from_dict(p)
        result=model.predict(picture());self.assertEqual(result['state'],'open_blocked');self.assertEqual(result['fusion_score'],0.)
        self.assertGreater(result['blocked_score'],.5)

    def test_variable_fusion_validates_width_and_retains_large_embedding_features(self):
        for task in ('clearance_large','clearance_large_hr','clearance_small_hr','clearance_strip'):
            config=CONFIG[task];width=len(config['rois'])*config['channels']*8;count=6076+width
            p=self.payload();p.update(feature_schema=VARIABLE_FEATURE_SCHEMA,task=task,
                **{k:config[k] for k in ('backbone','channels','size','rois')},mean=[0.]*count,scale=[1.]*count)
            p['trees'][0]['feature'][0]=count-1
            session=Session(task,[0.,0.]);session.get_outputs=lambda:[SimpleNamespace(name='features',shape=[1,width])]
            session.run=lambda *args:[np.ones((1,width),dtype=np.float32)]
            fake=SimpleNamespace(SessionOptions=Options,InferenceSession=lambda *a,**k:session)
            with patch.dict('sys.modules',{'onnxruntime':fake}):model=MobileNetFusion.from_dict(p)
            self.assertEqual(model.predict(picture())['state'],'open_blocked')
            wrong=deepcopy(p);wrong['channels']=576 if config['channels']==960 else 960
            with self.assertRaises(ValueError):MobileNetFusion.from_dict(wrong)


if __name__=='__main__':unittest.main()
