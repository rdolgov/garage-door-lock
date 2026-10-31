"""Run CAD inspection, fine STL exports and snapshots on explicit gauge targets."""
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import subprocess
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent
SKILL = Path('C:/Users/roman/.codex/plugins/cache/text-to-cad/cad/0.4.21/skills/cad')
NAMES = ['tripod_fit_a', 'tripod_fit_b', 'tripod_fit_pair']
REPORTS = HERE/'reports'
REVIEW = HERE/'review'


def run(tool, args, report):
    proc = subprocess.run([sys.executable, str(SKILL/'scripts'/tool), *args],
                          cwd=ROOT, text=True, capture_output=True)
    (REPORTS/(report+'.json')).write_text(proc.stdout, encoding='utf-8')
    (REPORTS/(report+'.stderr.txt')).write_text(proc.stderr, encoding='utf-8')
    if proc.returncode:
        raise RuntimeError(proc.stdout + '\n' + proc.stderr)
    return proc


def review(name):
    target = f'cad/tripod_fit/{name}.step.py'
    run('inspect', ['refs', target, '--facts', '--planes', '--positioning',
                    '--plane-limit', '4'], name+'-facts')
    run('inspect', ['validate', target], name+'-validate')
    run('export', [target, '--stl', '--mesh-tolerance', '0.015',
                   '--mesh-angular-tolerance', '0.08', '--json'], name+'-export')
    print(json.dumps({'model': name, 'inspection_and_export': 'passed'}), flush=True)


def main():
    REPORTS.mkdir(exist_ok=True)
    REVIEW.mkdir(exist_ok=True)
    with ThreadPoolExecutor(max_workers=3) as pool:
        list(pool.map(review, NAMES))
    jobs = []
    for name in NAMES:
        views = [{'path': str(REVIEW/(name+'_iso.png')), 'camera': 'iso'},
                 {'path': str(REVIEW/(name+'_opposite.png')),
                  'camera': {'position': [-65, 50, 32], 'target': [0, 0, 4], 'up': [0, 0, 1]}}]
        if name == 'tripod_fit_pair':
            views.append({'path': str(REVIEW/(name+'_side.png')), 'camera': 'front'})
        jobs.append({'input': f'cad/tripod_fit/{name}.step.py', 'mode': 'view',
                     'outputs': views, 'render': {'sizeProfile': 'diagnostic', 'padding': .1}})
    jobfile = REPORTS/'snapshot-jobs.json'
    jobfile.write_text(json.dumps({'jobs': jobs}, indent=2), encoding='utf-8')
    proc = run('snapshot', ['--job', str(jobfile), '--json'], 'snapshots')
    print(proc.stdout)


if __name__ == '__main__':
    main()
