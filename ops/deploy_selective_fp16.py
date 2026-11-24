"""Stage, replay and install the block-14 FP16 runtime on the garage Pi 5."""

import argparse
from datetime import datetime, timezone
from getpass import getpass
from hashlib import sha256
import json
from pathlib import Path, PurePosixPath
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from ops.deploy_reviewed_model import ACTIVE, Remote

PI_PYTHON = '/opt/garage-capture/runtime/bin/python'


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def save(path, data):
    with path.open('x', encoding='utf-8') as stream:
        json.dump(data, stream, indent=2)
        stream.write('\n')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('baseline', 'candidate', 'report-dir'):
        parser.add_argument(f'--{name}', type=Path, required=True)
    parser.add_argument('--host', default='192.168.1.62')
    parser.add_argument('--username', default='rd')
    parser.add_argument('--fixtures', default='/var/tmp/garage-webgpu-20261123/native-cpu')
    parser.add_argument('--previous-source-ref', default='98b6f7b',
                        help='Git revision matching the Pi classifier before the upgrade')
    args = parser.parse_args()
    args.report_dir.mkdir(parents=True, exist_ok=False)
    files = {name: ROOT / 'capture_service' / name for name in ('joint_scene.py', 'split_litert_scene.py')}
    baseline_source = subprocess.check_output(
        ['git', 'show', f'{args.previous_source_ref}:capture_service/joint_scene.py'], cwd=ROOT)
    digest_fp32, digest_fp16 = map(digest, (args.baseline, args.candidate))
    host = Remote(args.host, args.username)
    try:
        if (host.run(['hostname']).strip() != 'pi5-4g-garage'
                or host.run(['systemctl', 'show', 'garage-capture.service', '-p', 'User', '--value']).strip() != 'robot'):
            raise RuntimeError('Unexpected deploy target or capture service account.')
        password = getpass(f'Pi 5 sudo password for {args.username} (hidden): ')

        def sudo(command, timeout=120):
            return host.run(['sudo', '-k', '-S', '-p', '', '--', *command],
                            script=password + '\n', timeout=timeout)

        stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')
        spec = {'baseline_sha256': digest_fp32, 'candidate_sha256': digest_fp16,
                'model_id': json.loads(args.candidate.read_bytes())['model_id'],
                'release': f'selective-fp16-{stamp.lower()}',
                'sources': {name: digest(path) for name, path in files.items()},
                'previous_source_sha256': sha256(baseline_source.replace(b'\r\n', b'\n')).hexdigest(),
                'previous_release': host.run(['readlink', '-f', '/opt/garage-capture/current']).strip()}
        save(args.report_dir / 'deployment-spec.json', spec)
        stage = PurePosixPath(host.run(['mktemp', '-d', '/var/tmp/garage-selective-fp16.XXXXXXXX']).strip())
        files.update({'baseline.json': args.baseline, 'candidate.json': args.candidate,
                      'deployment-spec.json': args.report_dir / 'deployment-spec.json'})
        for name in ('activate_selective_fp16_pi.py', 'replay_selective_fp16_pi.py'):
            files[name] = ROOT / 'ops' / name
        for name, path in files.items():
            host.upload_verified(path, str(stage / name))
        activate = ['/usr/bin/python3', str(stage / 'activate_selective_fp16_pi.py')]
        release = json.loads(sudo([*activate, 'prepare', str(stage)]))['release']
        replay = ['/usr/bin/timeout', '-k', '5s', '155s', 'nice', '-n', '8', PI_PYTHON,
                  str(stage / 'replay_selective_fp16_pi.py'), '--fixtures', args.fixtures,
                  '--baseline', str(stage / 'baseline.json')]
        print('Prepared the release and staged the exact bundle. Starting Pi replay.', flush=True)
        preflight = host.run([*replay, '--source', release, '--candidate', str(stage / 'candidate.json'),
                              '--report', str(stage / 'preflight.json')], timeout=165)
        save(args.report_dir / 'preflight.json', json.loads(preflight))
        print('Both image cohorts and the three temporal checks passed. Activating the bundle.', flush=True)
        activation = json.loads(sudo([*activate, 'activate', str(stage)], timeout=170))
        save(args.report_dir / 'activation.json', activation)
        installed = stage / 'installed.json'
        sudo(['/usr/bin/install', '-m', '0600', '-o', args.username, ACTIVE, str(installed)])
        print('Live detection and shutter alignment verified. Benchmarking the installed bundle.', flush=True)
        evidence = json.loads(host.run([*replay, '--installed', '--source', '/opt/garage-capture/current',
                                       '--candidate', str(installed), '--report', str(stage / 'installed-replay.json')],
                                      timeout=165))
        if evidence['candidate_sha256'] != digest_fp16:
            raise RuntimeError('The installed model digest differs from the audited bundle.')
        save(args.report_dir / 'installed-replay.json', evidence)
        print(json.dumps({'activation': activation, 'installed_replay': evidence}), flush=True)
    finally:
        host.close()


if __name__ == '__main__':
    main()
