"""Install only dashboard assets in a cloned Pi release, preserving all data.

Uses the existing SSH identity and service. Failed post-install checks restore
the previous release. No model, GPIO, network or speaker settings are changed.
"""
import argparse
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from ops.deploy_reviewed_model import Remote, INVENTORY, STATUS, assessment_healthy
from ops.install_mobilenet_runtime import ACTIVATE

ASSETS = ('app.js', 'index.html', 'style.css')
PREPARE = r'''
import hashlib,json,shutil
from pathlib import Path
base=Path('/opt/garage-capture');releases=(base/'releases').resolve()
old=(base/'current').resolve(strict=True);new=releases/CONFIG['release_name'];stage=Path(CONFIG['stage'])
if not (base/'current').is_symlink() or not old.is_relative_to(releases) or not new.resolve().is_relative_to(releases):raise ValueError('Unexpected release layout.')
if new.exists():raise ValueError('Preserve existing release evidence.')
active=Path('/var/lib/garage-capture/models/active.json')
if hashlib.sha256(active.read_bytes()).hexdigest()!=CONFIG['model_sha256']:raise ValueError('The model changed during preparation.')
if set(CONFIG['assets'])!={'app.js','index.html','style.css'}:raise ValueError('Unexpected asset names.')
if set(CONFIG.get('sources',{}))-{'server.py','web_diagnostics.py','status_probe.py','door_state_v2.py'}:raise ValueError('Unexpected source names.')
if ('door_state_v2.py' in CONFIG.get('sources',{})) != bool(CONFIG.get('include_door_quality')):raise ValueError('Door quality source requires its explicit option.')
for name,digest in {**CONFIG['assets'],**CONFIG.get('sources',{})}.items():
    if hashlib.sha256((stage/name).read_bytes()).hexdigest()!=digest:raise ValueError('Asset checksum mismatch.')
def source_hashes(root):
    result={}
    for p in root.rglob('*'):
        if p.is_symlink():raise ValueError('Unexpected linked file inside the release.')
        if p.is_file() and '__pycache__' not in p.parts:
            result[str(p.relative_to(root))]=hashlib.sha256(p.read_bytes()).hexdigest()
    return result
before=source_hashes(old)
shutil.copytree(old,new,ignore=shutil.ignore_patterns('__pycache__'))
for name in CONFIG['assets']:shutil.copy2(stage/name,new/'static'/name)
for name in CONFIG.get('sources',{}):shutil.copy2(stage/name,new/name)
after=source_hashes(new)
changed={name for name in before if before[name]!=after.get(name)}
allowed={'static/'+name for name in CONFIG['assets']}|set(CONFIG.get('sources',{}))
if changed-allowed or set(before)!=set(after):raise ValueError('Unrelated release files changed.')
if CONFIG.get('sources'):
    import subprocess
    subprocess.run(['/usr/bin/python3','-m','py_compile',*[str(new/name) for name in CONFIG['sources']]],check=True)
(new/'dashboard-update-receipt.json').write_text(json.dumps(CONFIG,indent=2))
print(json.dumps({'previous_release':str(old),'new_release':str(new),'changed_files':sorted(changed),'unchanged_files':len(before)-len(changed)}))
'''


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--report', type=Path, required=True)
    parser.add_argument('--include-http-diagnostics', action='store_true')
    parser.add_argument('--include-door-quality', action='store_true',
                        help='Also include the opt-in, backward-compatible door quality source after its tests pass.')
    args = parser.parse_args()
    if args.report.exists():
        raise FileExistsError('Preserve previous installation receipts.')
    args.report.parent.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')
    report = {'started_at': stamp, 'all_checks_passed': False, 'rolled_back': False}
    remote = Remote('pi3-robot.local', 'robot')
    activated = False
    prepared = None
    try:
        before = remote.python(INVENTORY, timeout=60)
        report['before'] = before
        stage = '/home/robot/garage-dashboard-updates/'+stamp
        remote.run(['mkdir', '-p', stage])
        assets = {}
        for name in ASSETS:
            source = ROOT/'capture_service/static'/name
            assets[name] = hashlib.sha256(source.read_bytes()).hexdigest()
            remote.sftp.put(str(source), stage+'/'+name)
        sources = {}
        if args.include_http_diagnostics:
            for name in ('server.py', 'web_diagnostics.py', 'status_probe.py'):
                source = ROOT/'capture_service'/name
                sources[name] = hashlib.sha256(source.read_bytes()).hexdigest()
                remote.sftp.put(str(source), stage+'/'+name)
        if args.include_door_quality:
            source = ROOT/'capture_service/door_state_v2.py'
            sources[source.name] = hashlib.sha256(source.read_bytes()).hexdigest()
            remote.sftp.put(str(source), stage+'/'+source.name)
        config = {'stage': stage, 'release_name': 'dashboard-'+stamp.lower(),
                  'assets': assets, 'sources': sources, 'model_sha256': before['active_model_sha256'],
                  'include_door_quality': args.include_door_quality}
        report['prepared'] = prepared = json.loads(remote.run(
            ['sudo', '-n', '/usr/bin/python3', '-'], 'CONFIG='+repr(config)+'\n'+PREPARE, timeout=120))
        activated = True
        remote.run(['sudo', '-n', '/usr/bin/python3', '-'],
                   'TARGET='+repr(prepared['new_release'])+'\n'+ACTIVATE, timeout=60)
        deadline = time.monotonic()+45
        while True:
            try:
                state = remote.python(STATUS, timeout=12)
                if state['camera']['connected'] and assessment_healthy(state):
                    break
            except Exception:
                pass
            if time.monotonic() >= deadline:
                raise RuntimeError('Camera/detection did not recover after normal restart.')
            time.sleep(1)
        after = remote.python(INVENTORY, timeout=60)
        report['after'] = after
        verify = '''import hashlib,json
from urllib.request import build_opener,ProxyHandler
opener=build_opener(ProxyHandler({}));out={}
for name,digest in ASSETS.items():
    url='http://127.0.0.1:8080/'+('' if name=='index.html' else 'static/'+name)
    with opener.open(url,timeout=8) as response:out[name]=hashlib.sha256(response.read()).hexdigest()==digest
print(json.dumps(out))'''
        report['served_assets'] = remote.python('ASSETS='+repr(assets)+'\n'+verify, timeout=30)
        report['checks'] = {
            'served_assets_match': all(report['served_assets'].values()),
            'model_preserved': after['active_model_sha256'] == before['active_model_sha256'],
            'settings_preserved': after['config'] == before['config'] and after['status']['settings'] == before['status']['settings'],
            'mode_preserved': after['status']['detection']['operation_mode'] == before['status']['detection']['operation_mode'],
            'images_preserved': all(after['files'].get(name) == digest for name, digest in before['files'].items()),
            'session_preserved': after['status']['capture']['session_id'] == before['status']['capture']['session_id'],
            'service_active_enabled': after['service_active'] == 'active' and after['service_enabled'] == 'enabled',
            'expected_release': after['release'] == prepared['new_release'],
            'healthy': after['status']['camera']['connected'] and assessment_healthy(after['status']),
        }
        report['all_checks_passed'] = all(report['checks'].values())
        if not report['all_checks_passed']:
            raise RuntimeError('Dashboard preservation checks failed.')
        print(json.dumps({'all_checks_passed': True, 'checks': report['checks'], 'release': after['release']}))
    except Exception as exc:
        report['error'] = str(exc)
        if activated and prepared:
            remote.run(['sudo', '-n', '/usr/bin/python3', '-'],
                       'TARGET='+repr(prepared['previous_release'])+'\n'+ACTIVATE, timeout=60)
            report['rolled_back'] = True
        raise
    finally:
        report['finished_at'] = datetime.now(timezone.utc).isoformat()
        args.report.write_text(json.dumps(report, indent=2)+'\n', encoding='utf-8')
        remote.close()


if __name__ == '__main__':
    main()
