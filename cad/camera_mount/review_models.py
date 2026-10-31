"""Run the installed CAD tools on explicit targets; keep reports local."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import subprocess
import sys

HERE=Path(__file__).resolve().parent
ROOT=HERE.parent.parent
SKILL=Path(r'C:\Users\roman\.codex\plugins\cache\text-to-cad\cad\0.4.21\skills\cad')
REPORTS=HERE/'reports'
REVIEW=HERE/'review'

def run(tool,args):
    return subprocess.run([sys.executable,str(SKILL/'scripts'/tool),*args],cwd=ROOT,text=True,capture_output=True)

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('names',nargs='+')
    parser.add_argument('--snapshot',action='store_true')
    parser.add_argument('--export',action='store_true')
    args=parser.parse_args()
    REPORTS.mkdir(exist_ok=True); REVIEW.mkdir(exist_ok=True)
    def inspect(name):
        target='cad/camera_mount/'+name+'.step.py'
        for kind,argv in [('facts',['refs',target,'--facts','--planes','--positioning','--plane-limit','4']),('validate',['validate',target])]:
            proc=run('inspect',argv)
            (REPORTS/(name+'-'+kind+'.json')).write_text(proc.stdout,encoding='utf-8')
            (REPORTS/(name+'-'+kind+'.stderr.txt')).write_text(proc.stderr,encoding='utf-8')
            if proc.returncode:
                print(proc.stderr,proc.stdout); return False
        if args.export:
            proc=run('export',[target,'--stl','--json'])
            (REPORTS/(name+'-export.json')).write_text(proc.stdout,encoding='utf-8')
            if proc.returncode:
                print(proc.stderr,proc.stdout); return False
        print(json.dumps({'model':name,'inspection':'passed','stl':args.export}))
        return True
    with ThreadPoolExecutor(max_workers=3) as pool:
        passed=list(pool.map(inspect,args.names))
    if not all(passed):
        raise SystemExit(1)
    if args.snapshot:
        jobs=[]
        for name in args.names:
            jobs.append({'input':'cad/camera_mount/'+name+'.step.py','mode':'view',
                'outputs':[{'path':str(REVIEW/(name+'_iso.png')),'camera':'iso'},
                           {'path':str(REVIEW/(name+'_opposite.png')),'camera':{'position':[-190,170,130],'target':[0,0,12],'up':[0,0,1]}}],
                'render':{'sizeProfile':'diagnostic','padding':.12}})
        jobfile=REPORTS/('snapshot-jobs-'+args.names[0]+'.json')
        jobfile.write_text(json.dumps({'jobs':jobs},indent=2),encoding='utf-8')
        proc=run('snapshot',['--job',str(jobfile),'--json'])
        (REPORTS/('snapshots-'+args.names[0]+'.json')).write_text(proc.stdout,encoding='utf-8')
        (REPORTS/('snapshots-'+args.names[0]+'.stderr.txt')).write_text(proc.stderr,encoding='utf-8')
        print(proc.stdout); print(proc.stderr,file=sys.stderr)
        raise SystemExit(proc.returncode)

if __name__=='__main__':
    main()
