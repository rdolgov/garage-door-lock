"""Run the skill's geometry inspection commands and retain their full reports."""
import json
import subprocess
import sys
import argparse
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SKILL = Path(r'C:\Users\roman\.codex\plugins\cache\text-to-cad\cad\0.4.21\skills\cad')
TARGETS = ('wall_base', 'sensor_carrier', 'cable_anchor', 'controller_base', 'controller_lid', 'sensor_pair', 'controller_assembly', 'kit_review')
parser = argparse.ArgumentParser()
parser.add_argument('--only', nargs='+', choices=TARGETS)
args = parser.parse_args()
targets = tuple(args.only or TARGETS)
requests = []
for name in targets:
    target = 'cad/' + name + '.step.py'
    requests.append({'id': name + ':facts', 'argv': ['refs', target, '--facts', '--planes', '--positioning', '--plane-limit', '5']})
result = subprocess.run([sys.executable, str(SKILL/'scripts'/'inspect'), 'batch'], cwd=ROOT, input='\n'.join(json.dumps(r) for r in requests)+'\n', text=True, capture_output=True)
out = ROOT / 'cad' / 'reports'
out.mkdir(exist_ok=True)
fact_rows = [json.loads(line) for line in result.stdout.splitlines()]
for row in fact_rows:
    (out/(row['id'].split(':')[0]+'-facts.json')).write_text(json.dumps(row, indent=2), encoding='utf-8')
for line in result.stdout.splitlines():
    row = json.loads(line)
    payload = row.get('result', row.get('payload', row))
    print(json.dumps({'id': row.get('id'), 'ok': payload.get('ok'), 'error': row.get('error'), 'keys': list(row)[:5]}))
def validate(name):
    process = subprocess.run([sys.executable, str(SKILL/'scripts'/'inspect'), 'validate', 'cad/'+name+'.step.py'], cwd=ROOT, text=True, capture_output=True)
    (out/(name+'-validate.json')).write_text(process.stdout, encoding='utf-8')
    (out/(name+'-validate.stderr.txt')).write_text(process.stderr, encoding='utf-8')
    print(process.stdout.strip())
    return process.returncode
with ThreadPoolExecutor(max_workers=3) as pool:
    codes = list(pool.map(validate, targets))
bad_facts = any(not row.get('ok', False) for row in fact_rows)
raise SystemExit(1 if result.returncode or any(codes) or bad_facts else 0)
