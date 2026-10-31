import json
import subprocess
import sys
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent
SKILL = Path(r'C:\Users\roman\.codex\plugins\cache\text-to-cad\cad\0.4.21\skills\cad')
names = ('wall_base', 'sensor_carrier', 'cable_anchor', 'controller_base', 'controller_lid', 'sensor_pair', 'controller_assembly', 'kit_review')
jobs = []
for name in names:
    jobs.append({'input': 'cad/' + name + '.step.py', 'mode': 'view', 'outputs': [
        {'path': str(ROOT / 'cad' / 'review' / (name + '_iso.png')), 'camera': 'iso'},
        {'path': str(ROOT / 'cad' / 'review' / (name + '_opposite.png')), 'camera': {'direction': [-1, 1, -0.8]}}
    ], 'render': {'padding': .12, 'sizeProfile': 'diagnostic'}})
job_path = ROOT / 'cad' / 'review-jobs.json'
job_path.write_text(json.dumps({'jobs': jobs}, indent=2), encoding='utf-8')
result = subprocess.run([sys.executable, str(SKILL/'scripts'/'snapshot'), '--job', str(job_path), '--json'], cwd=ROOT, text=True, capture_output=True)
(ROOT/'cad'/'reports'/'snapshots.stdout.json').write_text(result.stdout, encoding='utf-8')
(ROOT/'cad'/'reports'/'snapshots.stderr.txt').write_text(result.stderr, encoding='utf-8')
print(result.stdout)
print(result.stderr, file=sys.stderr)
raise SystemExit(result.returncode)
