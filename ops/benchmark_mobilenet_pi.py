"""Stage and benchmark a candidate in a separate Pi process; never install it."""
import argparse
import hashlib
import json
from pathlib import Path
import sys

ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from ops.deploy_reviewed_model import Remote

SCRIPT=r'''
import hashlib,json,resource,statistics,sys,time,zipfile
from pathlib import Path
from urllib.request import build_opener,ProxyHandler
root=Path(ROOT);vendor=root/'vendor';vendor.mkdir(exist_ok=True)
provenance=json.loads((root/'wheel-provenance.json').read_text());wheel=root/provenance['filename']
if hashlib.sha256(wheel.read_bytes()).hexdigest()!=provenance['sha256']:raise ValueError('Runtime wheel hash mismatch.')
with zipfile.ZipFile(wheel) as archive:
    if any(not (vendor/name).resolve().is_relative_to(vendor.resolve()) for name in archive.namelist()):raise ValueError('Invalid wheel path.')
    archive.extractall(vendor)
sys.path[:0]=[str(vendor),str(root/'source')]
import onnxruntime,numpy,PIL
from classifier import LinearSceneClassifier
model=LinearSceneClassifier.load(root/'candidate.json');cases=json.loads((root/'cases.json').read_text())
times=[];rows=[];http_times=[]
for item in cases:
    raw=(root/(item['id']+'.jpg')).read_bytes()
    if hashlib.sha256(raw).hexdigest()!=item['id']:raise ValueError('Benchmark JPEG changed.')
    for index in range(4):
        started=time.perf_counter();result=model.predict(raw,rotation_degrees=90);ms=(time.perf_counter()-started)*1000
        if index:times.append(ms)
    rows.append({**item,'state':result['state'],'door_state':result.get('door_state'),'clearance_score':result.get('clearance_score'),'milliseconds':ms})
    started=time.perf_counter()
    with build_opener(ProxyHandler({})).open('http://127.0.0.1:8080/api/status',timeout=8) as response:health=json.load(response)
    http_times.append((time.perf_counter()-started)*1000)
out={'candidate_sha256':hashlib.sha256((root/'candidate.json').read_bytes()).hexdigest(),'installed':False,'service_restart':False,
     'runtime':onnxruntime.__version__,'numpy':numpy.__version__,'pillow':PIL.__version__,'pid':__import__('os').getpid(),
     'latency_ms':{'median':statistics.median(times),'p95':sorted(times)[min(len(times)-1,int(len(times)*.95))],'max':max(times)},
     'peak_process_rss_mib':resource.getrusage(resource.RUSAGE_SELF).ru_maxrss/1024,
     'webui_max_response_ms':max(http_times),'camera_connected_after':health['camera']['connected'],
     'live_model_id_after':health['detection'].get('model',{}).get('model_id'),'results':rows}
(root/'benchmark.json').write_text(json.dumps(out,indent=2));print(json.dumps(out))
'''


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    for name in ('candidate','manifest','output'):parser.add_argument('--'+name,type=Path,required=True)
    args=parser.parse_args()
    if args.output.exists():raise FileExistsError('Keep prior benchmark evidence.')
    document=json.loads(args.manifest.read_text());selected=[]
    for label,kind in [('closed',None),('open','clear'),('open','blocked')]:
        rows=[r for r in document['items'] if r['door_state']==label and (kind is None or r['clearance']==kind)]
        # Two different appearances per state, including the latest night source.
        selected.extend(rows[:1]+rows[-1:])
    provenance=ROOT/'data/pi-mobilenet-wheels/provenance.json';wheel_info=json.loads(provenance.read_text());wheel=provenance.parent/wheel_info['filename']
    digest=hashlib.sha256(args.candidate.read_bytes()).hexdigest();stage='/home/robot/garage-mobilenet-v25/'+digest[:16]
    remote=Remote('pi3-robot.local','robot')
    try:
        remote.run(['mkdir','-p',stage+'/source'])
        for source,name in [(args.candidate,'candidate.json'),(provenance,'wheel-provenance.json'),(wheel,wheel.name)]:remote.sftp.put(str(source),stage+'/'+name)
        for name in ('classifier.py','door_first.py','door_state_v2.py','spatial_clearance.py','mobilenet_head.py','mobilenet_fusion.py'):
            remote.sftp.put(str(ROOT/'capture_service'/name),stage+'/source/'+name)
        cases=[]
        for row in selected:
            raw=Path(row['path']).read_bytes()
            if hashlib.sha256(raw).hexdigest()!=row['id']:raise ValueError('Source hash mismatch.')
            remote.sftp.put(row['path'],stage+'/'+row['id']+'.jpg')
            cases.append({'id':row['id'],'expected':row['door_state'] if row['door_state']=='closed' else 'open_'+row['clearance']})
        with remote.sftp.open(stage+'/cases.json','w') as f:f.write(json.dumps(cases))
        result=remote.python('ROOT='+repr(stage)+'\n'+SCRIPT,timeout=300)
        args.output.parent.mkdir(parents=True,exist_ok=True);args.output.write_text(json.dumps(result,indent=2)+'\n')
        print(json.dumps(result,indent=2))
    finally:remote.close()


if __name__=='__main__':main()
