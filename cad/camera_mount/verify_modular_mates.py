"""Retain CLI selector-based mate/measurement results for the modular bay."""
import json
from pathlib import Path
import subprocess
import sys

HERE=Path(__file__).resolve().parent
ROOT=HERE.parent.parent
SKILL=Path(r'C:\Users\roman\.codex\plugins\cache\text-to-cad\cad\0.4.21\skills\cad')
TARGET='cad/camera_mount/modular_bay.step.py'
REQUESTS={
    'adapter_to_case':['align',TARGET,'--moving','#o1.2.3.f4','--target','#o1.2.1.f3','--mode','flush','--axis','z'],
    'receiver_to_adapter':['align',TARGET,'--moving','#o1.2.3.f5','--target','#o1.1.f4','--mode','flush','--axis','z'],
    'cover_to_case':['align',TARGET,'--moving','#o1.2.2.f4','--target','#o1.2.1.f4','--mode','flush','--axis','z'],
    'receiver_plate_thickness':['measure',TARGET,'--from','#o1.1.f3','--to','#o1.1.f4','--axis','z'],
}

def main():
    result={}
    for name,args in REQUESTS.items():
        proc=subprocess.run([sys.executable,str(SKILL/'scripts/inspect'),*args],cwd=ROOT,capture_output=True,text=True)
        if proc.returncode:
            raise RuntimeError(proc.stderr+proc.stdout)
        payload=json.loads(proc.stdout)
        assert payload['ok'],name
        if args[0]=='align':
            assert max(abs(v) for v in payload['alignment']['translationVector'])<1e-6,name
        result[name]=payload
    (HERE/'reports/modular-cli-mates.json').write_text(json.dumps(result,indent=2),encoding='utf-8')
    print(json.dumps({'ok':True,'zero_delta_mates':3,'measurements':1}))

if __name__=='__main__':
    main()
