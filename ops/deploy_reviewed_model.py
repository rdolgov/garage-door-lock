"""Audit-gated model-only Pi deployment with dry replay and automatic rollback.

Uses strict saved SSH host keys and prompts for a password only if existing
keys fail. Credentials are never command arguments, files, or report fields.
The existing service hot-reloads an atomically installed model; no restart,
capture-mode change, audio test, GPIO action, or opener control occurs here.
"""
import argparse
from datetime import datetime, timezone
import getpass
import hashlib
import json
from pathlib import Path, PurePosixPath
import shlex
import sys
import time

import paramiko

ROOT = Path(__file__).resolve().parents[1]
ACTIVE = '/var/lib/garage-capture/models/active.json'
PREVIEW_REQUIRED = 'Switch the shutter to Preview before installing the model.'

INVENTORY = r'''
from datetime import datetime,timezone
import hashlib,json,sqlite3,subprocess
from pathlib import Path
from urllib.request import build_opener,ProxyHandler
with build_opener(ProxyHandler({})).open('http://127.0.0.1:8080/api/status',timeout=8) as r:
    status=json.load(r)
status.pop('csrf_token',None)
root=Path('/var/lib/garage-capture')
active=(root/'models/active.json').read_bytes()
db=sqlite3.connect('file:/var/lib/garage-capture/capture.sqlite3?mode=ro',uri=True,timeout=5)
config=dict(db.execute('SELECT key,value FROM config'))
frame_count=db.execute('SELECT COUNT(*) FROM frames').fetchone()[0]
session_count=db.execute('SELECT COUNT(*) FROM sessions').fetchone()[0]
db.close()
def systemctl(*args):
    return subprocess.check_output(['systemctl',*args,'garage-capture.service'],text=True,timeout=8).strip()
print(json.dumps({'checked_at':datetime.now(timezone.utc).isoformat(),'status':status,
 'active_model_sha256':hashlib.sha256(active).hexdigest(),'active_model_id':json.loads(active)['model_id'],
 'files':{str(p.relative_to(root)):hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted((root/'images').glob('*.jpg'))},
 'config':config,'frame_count':frame_count,'session_count':session_count,
 'service_enabled':systemctl('is-enabled'),'service_active':systemctl('is-active'),
 'service_pid':systemctl('show','--property=MainPID','--value'),
 'release':str(Path('/opt/garage-capture/current').resolve())}))
'''

STATUS = r'''
import json
from urllib.request import build_opener,ProxyHandler
with build_opener(ProxyHandler({})).open('http://127.0.0.1:8080/api/status',timeout=8) as response:
    status=json.load(response)
status.pop('csrf_token',None)
print(json.dumps(status))
'''


def sha256(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def validate_inputs(model_path, audit_path, manifest_path):
    model = json.loads(model_path.read_text(encoding='utf-8'))
    digest = sha256(model_path)
    audit = json.loads(audit_path.read_text(encoding='utf-8'))
    if audit.get('all_checks_passed') is not True:
        raise ValueError('Local audit did not pass; deployment refused.')
    if audit.get('candidate_sha256', audit.get('model_sha256')) != digest:
        raise ValueError('Local audit model checksum differs from candidate.')
    manifest = json.loads(manifest_path.read_text(encoding='utf-8'))
    cases = manifest.get('cases')
    if not isinstance(cases, list) or not cases:
        raise ValueError('A nonempty desktop-policy replay manifest is required.')
    ids = set()
    for row in cases:
        if not {'id','path','image_sha256','expected','desktop_state','desktop_score'} <= set(row):
            raise ValueError('Replay row lacks an identity, hash, label, or desktop result.')
        if row['id'] in ids:
            raise ValueError('Replay case IDs must be unique.')
        ids.add(row['id'])
        if sha256(Path(row['path'])) != row['image_sha256']:
            raise ValueError('Local replay image checksum differs: '+str(row['id']))
    if not isinstance(model.get('model_id'), str):
        raise ValueError('Model identifier is missing.')
    return model, digest, manifest


def replay_passed(report, digest, count, score_tolerance=1e-9):
    return (type(score_tolerance) in (int, float) and 1e-9 <= score_tolerance <= 1e-6
            and report.get('all_checks_passed') is True and report.get('hardware_actions') is False
            and report.get('model_sha256') == digest and report.get('count') == count
            and report.get('desktop_policy_matches') == count
            and isinstance(report.get('maximum_score_difference'), (int,float))
            and 0 <= report['maximum_score_difference'] <= score_tolerance)


def assessment_healthy(status):
    """An intentional abstention is healthy; an inference or model fault is not."""
    detection = status['detection']
    model = detection.get('model', {})
    if model.get('available') is not True or model.get('error') is not None:
        return False
    if detection.get('error') is None:
        return True
    if (detection.get('state') == 'unknown' and detection.get('can_close') is None
            and detection.get('decision_basis') == 'door_motion'
            and detection.get('error') == 'Door motion detected. Waiting for the view to settle.'
            and model.get('motion_guard') is not None):
        return True
    return (detection.get('state') == 'unknown'
            and detection.get('can_close') is None
            and detection.get('door_state') == 'unknown'
            and detection.get('pipeline_stage') == 'door_position'
            and detection.get('clearance_evaluated') is False
            and detection.get('error') == 'Door position could not be confirmed.')


def validated_replay_checkpoint(path, digest, manifest, before, score_tolerance, *, allow_preview=False):
    """Reuse a complete device replay after an installation gate stopped the run.

    The source release is immutable in this deployment workflow. Its identity,
    original model, settings and every labeled input/result must still match.
    This reuses inference evidence only; installation/live gates always rerun.
    """
    checkpoint = json.loads(path.read_bytes())
    camera_rollback = (
        checkpoint.get('rolled_back') is True
        and checkpoint.get('error') == 'The installed model did not produce three consecutive fresh, healthy assessments.'
        and checkpoint.get('rollback_model_sha256') == before['active_model_sha256'])
    preview_blocked = (
        allow_preview and checkpoint.get('error') == PREVIEW_REQUIRED
        and checkpoint.get('installed') is False and checkpoint.get('rolled_back') is False
        and checkpoint.get('all_checks_passed') is False)
    if (checkpoint.get('candidate_sha256') != digest
            or checkpoint.get('hardware_actions') is not False
            or checkpoint.get('service_restart') is not False
            or not (camera_rollback or preview_blocked)
            or checkpoint.get('previous_model_sha256', before['active_model_sha256']) != before['active_model_sha256']):
        raise ValueError('Replay checkpoint does not show a confirmed rollback or a pre-activation Preview block.')
    folder = path.parent/('deployment-'+digest[:16])
    original_path = folder/'baseline.json'
    original = json.loads(original_path.read_bytes())
    original_key = original.get('ssh_host_key_sha256')
    if original_key:
        if before.get('ssh_host_key_sha256') != original_key:
            raise ValueError('Replay checkpoint belongs to a different SSH host identity.')
    elif preview_blocked:
        raise ValueError('A Preview-blocked replay requires a saved SSH host fingerprint.')
    elif (before.get('host') not in ('192.168.1.47', 'pi3-robot.local')
          or before.get('username') != 'robot'):
        # Older receipts predate the explicit fingerprint field and came only
        # from this Pi 3 through Remote's strict saved-host-key verification.
        raise ValueError('Legacy replay checkpoints are restricted to the original verified Pi 3.')
    if (original['release'] != before['release']
            or original['active_model_sha256'] != before['active_model_sha256']
            or original['config'] != before['config']
            or original['status']['settings'] != before['status']['settings']
            or original['status']['detection']['operation_mode'] != before['status']['detection']['operation_mode']):
        raise ValueError('Replay checkpoint source release, baseline or settings changed.')
    replay_path = folder/'pi-replay.json'
    replay = json.loads(replay_path.read_bytes())
    summary = {k:v for k,v in replay.items() if k != 'results'}
    if (summary != checkpoint.get('pi_replay')
            or not replay_passed(replay, digest, len(manifest['cases']), score_tolerance)
            or replay.get('fresh_observations_per_case') != 3
            or not replay.get('checks') or not all(v is True for v in replay['checks'].values())):
        raise ValueError('Replay checkpoint lacks a complete passing strict device replay.')
    expected = {r['id']:r for r in manifest['cases']}
    rows = replay.get('results', [])
    if len(rows) != len(expected) or len({r['id'] for r in rows}) != len(expected):
        raise ValueError('Replay checkpoint has missing or duplicate results.')
    for row in rows:
        current = expected.get(row['id'])
        fields = ('image_sha256', 'expected', 'desktop_state', 'desktop_score')
        if (current is None or any(row.get(k) != current.get(k) for k in fields)
                or row.get('matches_desktop_policy') is not True
                or row.get('state') != current['desktop_state']):
            raise ValueError('Replay checkpoint image, label or decision differs from the current manifest.')
        permission = {'open_clear': True, 'open_blocked': False, 'closed': None, 'unknown': None}
        if row.get('can_close') is not permission.get(row['state']):
            raise ValueError('Replay checkpoint permission is inconsistent with its state.')
        score = row.get('blocked_score')
        difference = row.get('score_difference')
        if current['desktop_score'] is not None:
            import math
            if (type(score) not in (int,float) or type(difference) not in (int,float)
                    or not math.isfinite(score) or not math.isfinite(difference)
                    or not 0 <= difference <= score_tolerance
                    or abs(score-current['desktop_score']) > score_tolerance):
                raise ValueError('Replay checkpoint score differs from the audited desktop result.')
    thermal_path = folder/'thermal-replay.json'
    thermal = json.loads(thermal_path.read_bytes())
    if thermal != checkpoint.get('thermal_replay') or thermal.get('all_checks_passed') is not True:
        raise ValueError('Replay checkpoint thermal guard did not pass.')
    provenance = {'source_report':str(path.resolve()), 'source_report_sha256':sha256(path),
                  'replay_sha256':sha256(replay_path), 'baseline_inventory_sha256':sha256(original_path),
                  'thermal_sha256':sha256(thermal_path), 'source_finished_at':checkpoint.get('finished_at'),
                  'same_immutable_release':before['release'], 'count':len(rows),
                  'verified_host':before.get('host'), 'ssh_host_key_sha256':before.get('ssh_host_key_sha256'),
                  'additional_inference_run':False, 'live_and_preservation_gates_reused':False}
    return replay, thermal, provenance


def wait_model_ready(read_status, model_id, *, timeout=45., clock=time.monotonic, pause=time.sleep):
    """Wait for completed fresh assessments after hot reload and Clear confirmation."""
    deadline = clock()+timeout
    samples = {}
    while clock() < deadline:
        try:
            status = read_status()
            detection = status['detection']
            metadata = detection.get('model', {})
            if (detection.get('operation_mode') == 'collect' and status['camera']['connected']
                    and metadata.get('model_id') == model_id and metadata.get('available') is True
                    and metadata.get('error') is None):
                return [{'operation_mode': 'collect', 'inference_expected': False, 'model_id': model_id}]
            age = detection.get('frame_age_seconds')
            frame = detection.get('frame_timestamp')
            if (status['camera']['connected'] and detection.get('model', {}).get('model_id') == model_id
                    and type(age) in (int, float) and 0 <= age <= 3 and frame
                    and assessment_healthy(status)):
                samples[frame] = {'frame_timestamp': frame, 'frame_age_seconds': age,
                                  'state': detection['state'], 'error': detection.get('error')}
                if len(samples) >= 3:
                    return list(samples.values())
            else:
                samples.clear()
        except (OSError, RuntimeError, ValueError, KeyError, TypeError):
            samples.clear()
        pause(.5)
    raise RuntimeError('The installed model did not produce three consecutive fresh, healthy assessments.')


def preservation_checks(before, after, expected_sha):
    status = after['status']; original = before['status']
    detection = status['detection']; audio = detection.get('audio', {})
    timestamp = status['camera'].get('last_frame_at')
    try:
        sampled_at = datetime.fromisoformat(after['checked_at']) if after.get('checked_at') else datetime.now(timezone.utc)
        age = (sampled_at-datetime.fromisoformat(timestamp.replace('Z','+00:00'))).total_seconds()
    except (TypeError,ValueError,AttributeError):
        age = float('inf')
    return {
        'candidate_checksum':after['active_model_sha256'] == expected_sha,
        'service_unchanged':after['service_enabled'] == before['service_enabled'] == 'enabled'
             and after['service_active'] == before['service_active'] == 'active'
             and after['service_pid'] == before['service_pid'] and after['release'] == before['release'],
        'settings_preserved':status['settings'] == original['settings'] and after['config'] == before['config'],
        'operation_mode_preserved':detection['operation_mode'] == original['detection']['operation_mode'],
        'capture_state_preserved':status['capture']['running'] == original['capture']['running']
             and status['capture']['session_id'] == original['capture']['session_id'],
        'stored_metadata_preserved':after['frame_count'] >= before['frame_count'] and after['session_count'] >= before['session_count'],
        'original_images_preserved':bool(before['files']) and all(after['files'].get(name) == value for name,value in before['files'].items()),
        'camera_fresh':status['camera']['connected'] is True and status['camera'].get('error') is None and -2 <= age <= 6,
        'detector_healthy':assessment_healthy(status),
        'non_open_never_grants_permission':detection['state'] not in ('closed','unknown') or detection.get('can_close') is None,
        'closed_has_no_permission':detection['state'] != 'closed' or detection.get('can_close') is None,
        'closed_skips_clearance':detection['state'] != 'closed' or detection.get('clearance_evaluated') is False,
        'closed_music_silent':detection['state'] != 'closed' or (audio.get('pending') is None and not audio.get('busy')),
    }


def settled_inventory(read_inventory, before, expected_sha, *, timeout=20., clock=time.monotonic, pause=time.sleep):
    """Let an in-flight status phrase finish; retain every preservation gate.

    Closed has a spoken announcement but no music. An instantaneous inventory
    can catch that phrase still playing. Wait only for that exact busy/pending
    condition, with a bounded deadline. Any other failed check returns at once.
    """
    deadline=clock()+timeout; observations=[]
    while True:
        after=read_inventory(); checks=preservation_checks(before,after,expected_sha)
        detection=after['status']['detection']; audio=detection.get('audio',{})
        observations.append({'checked_at':after.get('checked_at'),'state':detection.get('state'),
                             'busy':audio.get('busy'),'pending':audio.get('pending'),
                             'closed_music_silent':checks['closed_music_silent']})
        other_failure=any(not value for name,value in checks.items() if name!='closed_music_silent')
        if checks['closed_music_silent'] or other_failure or clock()>=deadline:
            return after,checks,observations
        pause(min(1.,max(0.,deadline-clock())))


class Remote:
    def __init__(self, host, username):
        keys = Path.home()/'.ssh/known_hosts'
        if not keys.is_file():
            raise RuntimeError('Saved SSH known_hosts is missing; strict verification cannot continue.')
        def client():
            result = paramiko.SSHClient(); result.load_host_keys(str(keys)); result.set_missing_host_key_policy(paramiko.RejectPolicy())
            return result
        self.client = client()
        identity = Path.home()/'.ssh/garage_capture_ed25519'
        dedicated = ({'key_filename':str(identity)} if username == 'robot'
                     and host in ('192.168.1.47','pi3-robot.local') and identity.is_file() else {})
        try:
            self.client.connect(host, username=username, timeout=10, auth_timeout=10, banner_timeout=10,
                                allow_agent=True, look_for_keys=True, **dedicated)
        except (paramiko.AuthenticationException, paramiko.SSHException) as exc:
            if not isinstance(exc, paramiko.AuthenticationException) and 'No authentication methods available' not in str(exc):
                self.client.close(); raise
            self.client.close(); self.client = client()
            self.client.connect(host, username=username, password=getpass.getpass(f'SSH password for {username}@{host}: '),
                                timeout=10, auth_timeout=10, banner_timeout=10, allow_agent=False, look_for_keys=False)
        self.sftp = self.client.open_sftp()
        self.sftp.get_channel().settimeout(30)

    def run(self, arguments, script=None, timeout=120):
        stdin, stdout, stderr = self.client.exec_command(shlex.join(map(str,arguments)), timeout=timeout)
        if script is not None:
            stdin.write(script); stdin.flush(); stdin.channel.shutdown_write()
        output = stdout.read().decode('utf-8'); error = stderr.read().decode('utf-8')
        code = stdout.channel.recv_exit_status()
        if code:
            raise RuntimeError(f'Remote command failed ({code}): '+error[-1500:])
        return output

    def python(self, script, timeout=120):
        return json.loads(self.run(['/usr/bin/python3','-'], script, timeout))

    def upload_verified(self, source, destination):
        expected = sha256(Path(source))
        try:
            actual = self.run(['sha256sum', destination]).split()[0]
        except RuntimeError:
            actual = None
        if actual == expected:
            return
        self.sftp.put(str(source), destination)
        if self.run(['sha256sum', destination]).split()[0] != expected:
            raise RuntimeError('Uploaded artifact checksum mismatch.')

    def close(self):
        self.sftp.close(); self.client.close()


class Pi4ServiceAccess:
    """Keep uploads under the admin login and run model operations as the app."""

    python = '/opt/garage-capture/runtime/bin/python'

    def __init__(self, remote, username):
        self.remote = remote
        if remote.run(['hostname']).strip() != 'pi4-8g-garage':
            raise RuntimeError('Pi 4 service-account mode requires the verified garage Pi 4.')
        if remote.run(['systemctl', 'show', 'garage-capture.service', '-p', 'User', '--value']).strip() != 'robot':
            raise RuntimeError('Unexpected capture service user.')
        self.username = username
        self.password = getpass.getpass(f'Pi 4 sudo password for {username} (hidden): ')

    def sudo(self, arguments, *, as_service=False, timeout=120):
        sudo_args = ['sudo', '-k', '-S', '-p', '']
        if as_service:
            sudo_args += ['-u', 'robot']
        return self.remote.run([*sudo_args, '--', *arguments], script=self.password+'\n', timeout=timeout)

    def run(self, arguments, timeout=120):
        return self.sudo(arguments, as_service=True, timeout=timeout)

    def inventory(self):
        return json.loads(self.run([self.python, '-c', INVENTORY]))

    def create_job(self):
        parent = PurePosixPath(self.remote.run(['mktemp', '-d', '/var/tmp/garage-model-update.XXXXXXXX']).strip())
        job = parent/'work'
        self.sudo(['/usr/bin/install','-d','-o',self.username,'-g','robot','-m','2770',str(job)])
        self.remote.run(['/usr/bin/chmod','0711',str(parent)])
        return job

    def require_preview(self):
        armed = self.remote.python(r'''
import json
from urllib.request import urlopen
with urlopen('http://127.0.0.1:8080/api/shutter/follow', timeout=5) as response:
    print(json.dumps(json.load(response)['armed']))
''')
        if armed is not False:
            raise RuntimeError(PREVIEW_REQUIRED)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('model','audit','replay-manifest','report'):
        parser.add_argument('--'+name, type=Path, required=True)
    parser.add_argument('--host', default='pi3-robot.local')
    parser.add_argument('--username', default='robot')
    parser.add_argument('--pi4-service-account', action='store_true',
                        help='Use the verified garage Pi 4 runtime and run model operations as the app user via sudo.')
    parser.add_argument('--baseline-copy', type=Path,
                        help='Reuse a local rollback copy only if its hash matches the live inventory.')
    parser.add_argument('--score-tolerance', type=float, default=1e-9,
                        help='FP32 scene networks may explicitly allow score drift up to 1e-6; decisions must still match exactly.')
    parser.add_argument('--thermal-guard', action='store_true',
                        help='Pause only isolated replay at 85 C until the Pi cools to 82 C, with bounded waits.')
    parser.add_argument('--replay-cpu', type=int, choices=range(4),
                        help='Pin only the isolated replay to one Pi CPU to reduce concurrent inference load.')
    parser.add_argument('--resume-replay-report', type=Path,
                        help='Reuse a complete matching replay after a confirmed camera rollback or Pi 4 Preview block; rerun all installation/live gates.')
    args = parser.parse_args()
    model, digest, manifest = validate_inputs(args.model,args.audit,args.replay_manifest)
    if (not 1e-9 <= args.score_tolerance <= 1e-6
            or (args.score_tolerance != 1e-9 and model.get('schema_version') != 3)):
        parser.error('Expanded score tolerance requires a schema-3 FP32 scene model and must stay within 1e-6.')
    args.report.parent.mkdir(parents=True, exist_ok=True)
    evidence = args.report.parent/('deployment-'+digest[:16]); evidence.mkdir(exist_ok=True)
    report = {'candidate_sha256':digest, 'model_id':model['model_id'], 'started_at':datetime.now(timezone.utc).isoformat(),
              'hardware_actions':False, 'service_restart':False, 'all_checks_passed':False, 'installed':False, 'rolled_back':False,
              'score_tolerance':args.score_tolerance, 'replay_cpu':args.replay_cpu}
    remote = None; installed = False; before = None
    try:
        print('Connecting with saved SSH host verification.', flush=True)
        remote = Remote(args.host,args.username)
        pi4 = Pi4ServiceAccess(remote, args.username) if args.pi4_service_account else None
        inventory = pi4.inventory if pi4 else lambda: remote.python(INVENTORY)
        service_run = pi4.run if pi4 else remote.run
        runtime = pi4.python if pi4 else '/usr/bin/python3'
        before = inventory()
        before.update(host=args.host, username=args.username,
                      ssh_host_key_sha256=hashlib.sha256(remote.client.get_transport().get_remote_server_key().asbytes()).hexdigest())
        if manifest.get('allow_preexisting_door_unknown') and before['active_model_sha256']!=manifest.get('baseline_model_sha256'):
            raise RuntimeError('The live baseline differs from the audited door-abstention comparison.')
        (evidence/'baseline.json').write_text(json.dumps(before,indent=2),encoding='utf-8')
        if before['service_active'] != 'active' or before['service_enabled'] != 'enabled':
            raise RuntimeError('Existing capture service must be active and boot-enabled before model deployment.')
        if not before['status']['camera']['connected']:
            raise RuntimeError('Existing camera is offline; resolve the outage before deploying a model.')
        old = evidence/'previous-model.json'
        if args.baseline_copy:
            rollback_bytes = args.baseline_copy.read_bytes()
            if hashlib.sha256(rollback_bytes).hexdigest() != before['active_model_sha256']:
                raise RuntimeError('The supplied rollback copy does not match the live model.')
            old.write_bytes(rollback_bytes)
        else:
            if pi4:
                raise RuntimeError('Pi 4 deployment requires a hash-matching local rollback copy.')
            remote.sftp.get(ACTIVE,str(old),prefetch=False)
        if sha256(old) != before['active_model_sha256']:
            raise RuntimeError('Active model changed while making the rollback backup.')
        resumed = (validated_replay_checkpoint(args.resume_replay_report,digest,manifest,before,args.score_tolerance,
                                               allow_preview=pi4 is not None)
                   if args.resume_replay_report else None)
        if resumed:
            active_replays = remote.python(r'''
import json
from pathlib import Path
active=[]
for process in Path('/proc').iterdir():
    if not process.name.isdigit():continue
    try:
        arguments=(process/'cmdline').read_bytes().split(b'\0')
        names={Path(a.decode('utf-8','replace')).name for a in arguments if a}
        if names & {'thermal_replay.py','replay_composite_candidate.py'}:
            active.append(int(process.name))
    except (FileNotFoundError,PermissionError,ProcessLookupError):pass
print(json.dumps(active))
''')
            if active_replays:
                raise RuntimeError('An earlier isolated Pi replay is still running; inspect its owner before resuming installation.')
        job = pi4.create_job() if pi4 else PurePosixPath('/home/robot/garage-model-updates')/digest[:16]
        remote.run(['mkdir','-p',str(job/'images')])
        for source,name in ((args.model,'candidate.json'),(ROOT/'ops/install_scene_model.py','install_scene_model.py'),
                            (ROOT/'ops/replay_composite_candidate.py','replay_composite_candidate.py'),
                            (ROOT/'ops/thermal_replay.py','thermal_replay.py')):
            remote.upload_verified(source,str(job/name))
        remote.upload_verified(old,str(job/'previous-model.json'))
        mapped = []
        previous_paths = {row['id']:row['path'] for row in resumed[0]['results']} if resumed else {}
        for row in manifest['cases']:
            if resumed:
                mapped.append(dict(row,path=previous_paths[row['id']]))
                continue
            filename = row.get('filename') or Path(row['path']).name
            original = 'images/'+filename
            if PurePosixPath(filename).name == filename and before['files'].get(original) == row['image_sha256']:
                path = '/var/lib/garage-capture/'+original
            else:
                path = str(job/'images'/(row['image_sha256']+'.jpg'))
                remote.upload_verified(row['path'],path)
            mapped.append(dict(row,path=path))
        mapped_path = evidence/'pi-replay-manifest.json'
        mapped_path.write_text(json.dumps(dict(manifest,cases=mapped),indent=2),encoding='utf-8')
        remote.upload_verified(mapped_path,str(job/'replay-manifest.json'))
        if resumed:
            replay, thermal, provenance = resumed
            (evidence/'pi-replay.json').write_text(json.dumps(replay,indent=2),encoding='utf-8')
            (evidence/'thermal-replay.json').write_text(json.dumps(thermal,indent=2),encoding='utf-8')
            report['pi_replay'] = {k:v for k,v in replay.items() if k != 'results'}
            report['thermal_replay'] = thermal
            report['replay_checkpoint'] = provenance
            print(f'Validated prior complete {len(mapped)}-case Pi replay; no second inference process started.',flush=True)
        else:
            print(f'Dry-running {len(mapped)} reviewed cases on the Pi before installation.', flush=True)
            replay_error = None
            try:
                replay_arguments=[runtime,str(job/'replay_composite_candidate.py'),'--source-dir','/opt/garage-capture/current',
                            '--model',str(job/'candidate.json'),'--manifest',str(job/'replay-manifest.json'),
                            '--output',str(job/'pi-replay.json')]
                if manifest.get('allow_preexisting_door_unknown'):replay_arguments.extend(['--baseline-model',str(job/'previous-model.json')])
                # Combined door/clearance audits now include the consumed banks as
                # well as current originals. Retain all three fresh observations per
                # case; allow the larger strict replay to finish on the Pi 3.
                command = ['nice','-n','10',*replay_arguments]
                if args.replay_cpu is not None:
                    command = ['taskset','--cpu-list',str(args.replay_cpu),*command]
                if args.thermal_guard:
                    command = ['/usr/bin/python3',str(job/'thermal_replay.py'),'--report',str(job/'thermal-replay.json'),'--',*command]
                service_run(command,timeout=1800)
            except RuntimeError as exc:
                replay_error = exc
            replay_file = evidence/'pi-replay.json'
            remote.sftp.get(str(job/'pi-replay.json'),str(replay_file),prefetch=False)
            replay = json.loads(replay_file.read_text(encoding='utf-8'))
            report['pi_replay'] = {k:v for k,v in replay.items() if k != 'results'}
            if args.thermal_guard:
                thermal_file = evidence/'thermal-replay.json'
                remote.sftp.get(str(job/'thermal-replay.json'),str(thermal_file),prefetch=False)
                report['thermal_replay'] = json.loads(thermal_file.read_bytes())
                if report['thermal_replay'].get('all_checks_passed') is not True:
                    raise RuntimeError('Thermally guarded Pi replay did not complete successfully.')
            if replay_error is not None:
                raise replay_error
            if not replay_passed(replay,digest,len(mapped),args.score_tolerance):
                raise RuntimeError('Pi replay did not reproduce the audited desktop decisions; candidate was not installed.')
        if pi4:
            pi4.require_preview()
        print('Replay passed. Installing model atomically; the service remains running.', flush=True)
        # Once the installer starts, conservatively assume replacement may have
        # happened even if the SSH response is interrupted.
        installed = True
        report['installation'] = json.loads(service_run([runtime,str(job/'install_scene_model.py'),str(job/'candidate.json'),digest]))
        report['installed'] = True
        observations = []
        report['ready_assessments'] = wait_model_ready(
            lambda: remote.python(STATUS,timeout=12), model['model_id'])
        for _ in range(5):
            status = remote.python(STATUS,timeout=15)
            observations.append({'camera_connected':status['camera']['connected'], 'frame_at':status['camera']['last_frame_at'],
                'assessment_healthy':assessment_healthy(status),
                **{k:status['detection'].get(k) for k in ('state','can_close','error','pipeline_stage','clearance_evaluated','operation_mode','inference_ms')}})
            time.sleep(1)
        after,checks,audio_settle = settled_inventory(inventory,before,digest)
        (evidence/'after.json').write_text(json.dumps(after,indent=2),encoding='utf-8')
        checks['status_polls'] = all(r['camera_connected'] and r['assessment_healthy']
             and r['operation_mode'] == before['status']['detection']['operation_mode'] for r in observations)
        checks['closed_polls'] = all(r['state'] != 'closed' or
            (r['can_close'] is None and r['clearance_evaluated'] is False) for r in observations)
        checks['audio_preferences_preserved'] = all(
            after['status'].get(section, {}).get(key) == before['status'].get(section, {}).get(key)
            for section, key in (('detection', 'audio_enabled'), ('announcements', 'enabled')))
        report.update(checks=checks,observations=observations,audio_settle_observations=audio_settle,all_checks_passed=all(checks.values()),
                      previous_model_sha256=before['active_model_sha256'],previous_model_id=before['active_model_id'])
        if not report['all_checks_passed']:
            raise RuntimeError('Post-install verification failed: '+', '.join(k for k,v in checks.items() if not v))
        print('Model loaded and all preservation/live checks passed.', flush=True)
    except Exception as exc:
        report['error'] = str(exc)
        if installed and remote is not None and before is not None:
            try:
                service_run([runtime,str(job/'install_scene_model.py'),str(job/'previous-model.json'),before['active_model_sha256']])
                report['rollback_model_sha256'] = inventory()['active_model_sha256']
                if report['rollback_model_sha256'] != before['active_model_sha256']:
                    raise RuntimeError('Rollback checksum was not confirmed.')
                report['rolled_back'] = True
            except Exception as rollback_error:
                report['rollback_error'] = str(rollback_error)
        print('Deployment failed; see the local report. '+('Previous model restored.' if report['rolled_back'] else 'Candidate not confirmed active.'),file=sys.stderr)
    finally:
        if remote is not None:
            try:
                remote.close()
            except Exception as exc:
                report['connection_cleanup_error'] = str(exc)
        report['finished_at'] = datetime.now(timezone.utc).isoformat()
        args.report.write_text(json.dumps(report,indent=2,allow_nan=False)+'\n',encoding='utf-8')
    if not report['all_checks_passed']:
        raise SystemExit(1)


if __name__ == '__main__':
    main()
