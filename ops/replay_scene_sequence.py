"""Replay ordered JPEGs through real policy without camera, audio or GPIO.

This tests temporal behavior; source-session calibration is not independent
physical validation. A case needs path, image_sha256, sampled_at and phase
(static_clear or closing). Each distinct supplied timestamp is observed once.
"""
import argparse
from collections import Counter
from datetime import datetime
import hashlib
import json
from pathlib import Path
import sys
import tempfile

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'capture_service'))
from classifier import LinearSceneClassifier
from detection import CLEAR_SAMPLES, DetectionManager


class Camera:
    data=None
    timestamp=0.
    def latest(self): return self.data,self.timestamp
    def status(self): return {'rotation_degrees':90,'connected':self.data is not None}


class Collection:
    def __init__(self): self.camera=Camera()
    def status(self): return {'capture':{'running':False}}
    def start(self): pass
    def stop(self): pass


def replay(model_path,cases):
    model=LinearSceneClassifier.load(model_path);collection=Collection();clock=[1000.];outputs=[]
    start=datetime.fromisoformat(cases[0]['sampled_at']).timestamp()
    with tempfile.TemporaryDirectory(prefix='garage-sequence-') as folder:
        directory=Path(folder);(directory/'models').mkdir();(directory/'models/active.json').write_text('{}')
        detector=DetectionManager(collection,directory,clock=lambda:clock[0],classifier_loader=lambda _:model)
        detector.set_mode('detect',return_status=False)
        try:
            for case in cases:
                data=Path(case['path']).read_bytes()
                if hashlib.sha256(data).hexdigest()!=case['image_sha256']:raise ValueError('Sequence JPEG changed.')
                clock[0]=1000.+datetime.fromisoformat(case['sampled_at']).timestamp()-start
                collection.camera.data=data;collection.camera.timestamp=clock[0]
                detector._observe_once();status=detector.status()
                outputs.append({**case,**{k:status[k] for k in ('state','can_close','raw_model_state','clearance_score','door_state')}})
        finally:detector.close()
    stable=[r for r in outputs if r['phase']=='static_clear'];closing=[r for r in outputs if r['phase']=='closing']
    confirmed=stable[CLEAR_SAMPLES-1:]
    return {'predictions':outputs,'metrics':{'static_frames':len(stable),'static_false_warnings':sum(r['state']=='open_blocked' for r in stable),
        'static_outcomes':dict(Counter(r['state'] for r in stable)),
        'stable_clear_after_warmup':sum(r['state']=='open_clear' for r in confirmed),'after_warmup_frames':len(confirmed),
        'state_changes_after_warmup':sum(a['state']!=b['state'] for a,b in zip(confirmed,confirmed[1:])),
        'closing_frames':len(closing),'closing_clear_permissions':sum(r['can_close'] is True for r in closing)}}


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    for name in ('manifest','baseline','candidate','output'):parser.add_argument('--'+name,type=Path,required=True)
    args=parser.parse_args()
    if args.output.exists():raise ValueError('Preserve existing sequence evidence; use a new output path.')
    manifest_bytes=args.manifest.read_bytes();cases=json.loads(manifest_bytes)['cases']
    if not cases:raise ValueError('Sequence must not be empty.')
    timestamps=[datetime.fromisoformat(r['sampled_at']).timestamp() for r in cases]
    if any(a>=b for a,b in zip(timestamps,timestamps[1:])):raise ValueError('Every observation must have a distinct increasing timestamp.')
    if any(r['phase'] not in ('static_clear','closing') for r in cases):raise ValueError('Unsupported sequence phase.')
    baseline=replay(args.baseline,cases);candidate=replay(args.candidate,cases);m=candidate['metrics']
    checks={'sufficient_static_sequence':m['after_warmup_frames']>=3,'no_false_warning':m['static_false_warnings']==0,
        'all_clear_after_warmup':m['stable_clear_after_warmup']==m['after_warmup_frames'],
        'no_repeated_state_changes':m['state_changes_after_warmup']==0,
        'closing_present':m['closing_frames']>0,'closing_never_retains_clear_permission':m['closing_clear_permissions']==0}
    report={'all_checks_passed':all(checks.values()),'checks':checks,'baseline':baseline,'candidate':candidate,
        'manifest_sha256':hashlib.sha256(manifest_bytes).hexdigest(),
        'model_sha256':{k:hashlib.sha256(p.read_bytes()).hexdigest() for k,p in (('baseline',args.baseline),('candidate',args.candidate))},
        'scope':'Ordered same-session development replay; timestamps approximate capture ordering. Not independent validation.',
        'hardware_actions':False,'audio_playback':False}
    args.output.parent.mkdir(parents=True,exist_ok=True);args.output.write_text(json.dumps(report,indent=2,allow_nan=False)+'\n')
    print(json.dumps({'all_checks_passed':report['all_checks_passed'],'checks':checks,'baseline':baseline['metrics'],'candidate':m}))
    if not report['all_checks_passed']:raise SystemExit(1)


if __name__=='__main__':main()
