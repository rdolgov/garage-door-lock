"""Inspect/export only the new longer screw, rings and attachment views."""
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
from review_gauges import run, REPORTS, REVIEW

BASE=Path(__file__).resolve().parent
NAMES=('tripod_mount_b10','tripod_spacers','tripod_attachment','tripod_attachment_exploded')


def inspect(name):
    target=f'cad/tripod_fit/{name}.step.py'
    run('inspect',['refs',target,'--facts','--planes','--positioning','--plane-limit','4'],name+'-facts')
    run('inspect',['validate',target],name+'-validate')
    if name in NAMES[:2]:
        run('export',[target,'--stl','--mesh-tolerance','0.015',
                      '--mesh-angular-tolerance','0.08','--json'],name+'-export')
    print(json.dumps({'model':name,'inspection':'passed','stl':name in NAMES[:2]}),flush=True)


def main():
    REPORTS.mkdir(exist_ok=True)
    REVIEW.mkdir(exist_ok=True)
    with ThreadPoolExecutor(max_workers=3) as pool:
        list(pool.map(inspect,NAMES))
    jobs=[]
    for name in NAMES:
        views=[('iso','iso'),('opposite',{'direction':[-1,1,-.8]})]
        if name!='tripod_spacers':
            views.append(('front','front'))
        if name!='tripod_mount_b10':
            views.append(('top','top'))
        jobs.append({'input':f'cad/tripod_fit/{name}.step.py','mode':'view',
            'outputs':[{'path':str(REVIEW/(name+'_'+view+'.png')),'camera':camera}
                       for view,camera in views],
            'render':{'sizeProfile':'diagnostic','padding':.12}})
    path=REPORTS/'mount-screw-snapshot-jobs.json'
    path.write_text(json.dumps({'jobs':jobs},indent=2))
    result=run('snapshot',['--job',str(path),'--json'],'mount-screw-snapshots')
    data=json.loads(result.stdout)
    print(json.dumps({'ok':data['ok'],'images':[o['path'] for j in data['jobs'] for o in j['outputs']]}))


if __name__=='__main__':
    main()
