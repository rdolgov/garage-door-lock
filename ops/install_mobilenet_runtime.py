"""Install optional CNN code/runtime in a new Pi release, preserving the model.

Clones the current release, verifies source/wheel hashes, preflights both models,
then performs a normal service restart with automatic source rollback on failure.
No global Python packages, service units, settings, speaker tests or GPIO changes.
"""
import argparse
from datetime import datetime,timezone
import hashlib
import json
from pathlib import Path
import sys
import time

ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from ops.deploy_reviewed_model import Remote,INVENTORY,STATUS,assessment_healthy

PREPARE=r'''
import hashlib,json,os,shutil,zipfile
from pathlib import Path
stage=Path(CONFIG['stage']);base=Path('/opt/garage-capture');releases=(base/'releases').resolve()
current=base/'current';old=current.resolve(strict=True);new=releases/CONFIG['release_name']
if not current.is_symlink() or not old.is_relative_to(releases) or not new.resolve().is_relative_to(releases):raise ValueError('Unexpected release layout.')
if hashlib.sha256(Path('/var/lib/garage-capture/models/active.json').read_bytes()).hexdigest()!=CONFIG['baseline_sha256']:raise ValueError('The live model changed; stop deployment.')
for name,digest in CONFIG['sources'].items():
    if Path(name).name!=name or hashlib.sha256((stage/name).read_bytes()).hexdigest()!=digest:raise ValueError('Source checksum mismatch.')
wheel=stage/CONFIG['wheel']['filename']
if hashlib.sha256(wheel.read_bytes()).hexdigest()!=CONFIG['wheel']['sha256']:raise ValueError('Wheel checksum mismatch.')
if new.exists():raise ValueError('Release directory already exists; preserve it and choose a new release receipt.')
shutil.copytree(old,new,ignore=shutil.ignore_patterns('__pycache__'))
for name in CONFIG['sources']:shutil.copy2(stage/name,new/name)
vendor=new/'vendor';vendor.mkdir(exist_ok=True)
with zipfile.ZipFile(wheel) as archive:
    if any(not (vendor/name).resolve().is_relative_to(vendor.resolve()) for name in archive.namelist()):raise ValueError('Invalid wheel path.')
    archive.extractall(vendor)
(new/'mobilenet-runtime-receipt.json').write_text(json.dumps(CONFIG,indent=2))
print(json.dumps({'previous_release':str(old),'new_release':str(new)}))
'''

ACTIVATE=r'''
import json,os,subprocess
from pathlib import Path
base=Path('/opt/garage-capture');releases=(base/'releases').resolve();target=Path(TARGET).resolve(strict=True)
if not target.is_relative_to(releases) or not (base/'current').is_symlink():raise ValueError('Invalid release target.')
temporary=base/'current.mobilenet-next'
if temporary.exists() or temporary.is_symlink():raise ValueError('An activation is already pending.')
os.symlink(str(target),temporary);os.replace(temporary,base/'current')
subprocess.run(['systemctl','restart','garage-capture.service'],check=True,timeout=40)
print(json.dumps({'release':str(target),'service_restart':True}))
'''


def main():
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--candidate',type=Path,required=True);parser.add_argument('--report',type=Path,required=True)
    args=parser.parse_args()
    if args.report.exists():raise FileExistsError('Preserve previous deployment receipts.')
    files={name:ROOT/'capture_service'/name for name in ('door_first.py','mobilenet_head.py','mobilenet_fusion.py')}
    sources={name:hashlib.sha256(path.read_bytes()).hexdigest() for name,path in files.items()}
    provenance=ROOT/'data/pi-mobilenet-wheels/provenance.json';wheel=json.loads(provenance.read_text());stamp=datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')
    report={'started_at':stamp,'hardware_actions':False,'model_changed':False,'all_checks_passed':False};remote=Remote('pi3-robot.local','robot');activated=False;prepared=None
    args.report.parent.mkdir(parents=True,exist_ok=True)
    try:
        before=remote.python(INVENTORY);report['before']={k:v for k,v in before.items() if k!='files'}
        stage='/home/robot/garage-mobilenet-runtime/'+stamp;remote.run(['mkdir','-p',stage])
        for name,path in files.items():remote.sftp.put(str(path),stage+'/'+name)
        remote.sftp.put(str(provenance.parent/wheel['filename']),stage+'/'+wheel['filename']);remote.sftp.put(str(args.candidate),stage+'/candidate.json')
        config={'stage':stage,'release_name':'mobilenet-'+stamp.lower(),'sources':sources,'wheel':wheel,'baseline_sha256':before['active_model_sha256']}
        print('Preparing an isolated release and pinned runtime.',flush=True)
        prepared=json.loads(remote.run(['sudo','-n','/usr/bin/python3','-'],'CONFIG='+repr(config)+'\n'+PREPARE))
        report['prepared']=prepared
        preflight='''import sys,json,hashlib
from pathlib import Path
sys.path.insert(0,RELEASE)
from classifier import LinearSceneClassifier
active=Path('/var/lib/garage-capture/models/active.json')
baseline=LinearSceneClassifier.load(active);candidate=LinearSceneClassifier.load(Path(STAGE)/'candidate.json')
print(json.dumps({'baseline_model_id':baseline.metadata()['model_id'],'baseline_sha256':hashlib.sha256(active.read_bytes()).hexdigest(),'candidate_model_id':candidate.metadata()['model_id']}))'''
        report['preflight']=remote.python('RELEASE='+repr(prepared['new_release'])+'\nSTAGE='+repr(stage)+'\n'+preflight,timeout=60)
        if report['preflight']['baseline_sha256']!=before['active_model_sha256']:raise RuntimeError('Preflight baseline changed.')
        activated=True;print('Preflight passed. Restarting normally with the existing model.',flush=True)
        remote.run(['sudo','-n','/usr/bin/python3','-'],'TARGET='+repr(prepared['new_release'])+'\n'+ACTIVATE,timeout=60)
        deadline=time.monotonic()+45
        while True:
            try:
                status=remote.python(STATUS,timeout=12)
                if status['camera']['connected'] and assessment_healthy(status):break
            except Exception:pass
            if time.monotonic()>=deadline:raise RuntimeError('Camera/detector did not recover after source installation.')
            time.sleep(1)
        after=remote.python(INVENTORY);report['after']={k:v for k,v in after.items() if k!='files'}
        checks={'model_preserved':after['active_model_sha256']==before['active_model_sha256'],'release_selected':after['release']==prepared['new_release'],
                'service_active_enabled':after['service_active']=='active' and after['service_enabled']=='enabled',
                'settings_preserved':after['status']['settings']==before['status']['settings'] and after['config']==before['config'],
                'mode_preserved':after['status']['detection']['operation_mode']==before['status']['detection']['operation_mode'],
                'audio_preference_preserved':after['status']['detection'].get('audio_enabled')==before['status']['detection'].get('audio_enabled'),
                'images_preserved':all(after['files'].get(k)==v for k,v in before['files'].items()),
                'detector_healthy':assessment_healthy(after['status'])}
        report['checks']=checks;report['all_checks_passed']=all(checks.values())
        if not report['all_checks_passed']:raise RuntimeError('Source installation preservation check failed.')
        print('CNN runtime ready; the previous model remains active.',flush=True)
    except Exception as exc:
        report['error']=str(exc)
        if activated and prepared:
            remote.run(['sudo','-n','/usr/bin/python3','-'],'TARGET='+repr(prepared['previous_release'])+'\n'+ACTIVATE,timeout=60)
            report['source_rolled_back']=True
        raise
    finally:
        report['finished_at']=datetime.now(timezone.utc).isoformat();args.report.write_text(json.dumps(report,indent=2)+'\n');remote.close()


if __name__=='__main__':main()
