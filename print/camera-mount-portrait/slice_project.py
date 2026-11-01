"""Dry-run or execute the installed native Bambu CLI for this local project.

No printer handoff exists here. The generic gcode skill validator's unsupported
Bambu backend is recorded honestly, alongside native slicing and path facts.
"""
import argparse
from collections import Counter, defaultdict
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import re
import subprocess
import sys
import time
from zipfile import ZipFile

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent
EXE = Path(r'C:\Program Files\Bambu Studio\bambu-studio.exe')
SKILL = Path(r'C:\Users\roman\.codex\plugins\cache\text-to-cad\cad\0.4.21\skills\gcode')
PROJECT = HERE / 'portrait-platform-v2-X2D-PLA.3mf'
OUT = HERE / 'slice-check-v2'
SLICED = 'portrait-platform-v2-sliced.3mf'
WORDS = re.compile(r'([A-Z])([-+]?\d*\.?\d+)')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--execute', action='store_true')
    args = parser.parse_args()
    OUT.mkdir(parents=True, exist_ok=True)
    qa = json.loads((HERE / 'project-qa.json').read_text())
    assert qa['all_checks_passed']
    assert hashlib.sha256(PROJECT.read_bytes()).hexdigest() == qa['project_sha256']
    assert hashlib.sha256(Path(qa['source']).read_bytes()).hexdigest() == qa['source_sha256'], 'CAD changed; rerun prepare_project.py first'
    with ZipFile(PROJECT) as archive:
        native = json.loads(archive.read('Metadata/project_settings.config'))
    profile = json.loads((ROOT / 'print/camera-mount-remaining/reports/native-profile-for-static-validation.json').read_text())
    profile['source_project'] = str(PROJECT)
    assert Path(profile['native_config']).is_file()
    profile['machine']['z_height_mm'] = float(native['printable_height'])
    wrapper = HERE / 'native-profile.json'
    wrapper.write_text(json.dumps(profile, indent=2)+'\n')
    command = [str(EXE), '--slice', '0', '--arrange', '0', '--debug', '2',
               '--outputdir', str(OUT), '--export-3mf', SLICED, str(PROJECT)]
    plan = {'created_at_utc': datetime.now(timezone.utc).isoformat(), 'command': command,
            'project_sha256': qa['project_sha256'], 'source_sha256': qa['source_sha256'],
            'profile': str(wrapper), 'executed': bool(args.execute),
            'printer_actions': 'None; local slicer only.'}
    (HERE / 'slice-plan.json').write_text(json.dumps(plan, indent=2)+'\n')
    if not args.execute:
        print(json.dumps(plan))
        return
    startup = subprocess.STARTUPINFO()
    startup.dwFlags |= subprocess.STARTF_USESHOWWINDOW
    startup.wShowWindow = 0
    started = time.monotonic()
    result = subprocess.run(command, capture_output=True, text=True, timeout=120,
                            startupinfo=startup, creationflags=subprocess.CREATE_NO_WINDOW)
    native_result = json.loads((OUT / 'result.json').read_text())
    assert result.returncode == 0 and native_result['return_code'] == 0, native_result
    assert len(native_result['sliced_plates']) == 1
    plate = native_result['sliced_plates'][0]
    assert len(plate['objects']) == 1, plate['objects']
    code = OUT / 'plate_1.gcode'
    raw = code.read_bytes()
    with ZipFile(OUT / SLICED) as archive:
        assert archive.read('Metadata/plate_1.gcode') == raw
        assert hashlib.md5(raw).hexdigest() == archive.read('Metadata/plate_1.gcode.md5').decode().strip().lower()
        (HERE / 'bambu-preview.png').write_bytes(archive.read('Metadata/plate_1.png'))
    # Preserve an optional sliced preview beside the editable project.
    (HERE / SLICED).write_bytes((OUT / SLICED).read_bytes())
    (HERE / 'portrait-platform-sliced.3mf').write_bytes((OUT / SLICED).read_bytes())
    # Parse model-feature positive extrusion, not maintenance/purge moves.
    pos = {'X': 0., 'Y': 0., 'Z': 0., 'E': 0.}
    absolute, relative_e, feature = True, False, None
    counts, features = Counter(), defaultdict(list)
    for line in raw.decode('utf-8', 'replace').splitlines():
        if line.startswith('; FEATURE: '):
            feature = line.split(': ', 1)[1].strip()
        content = line.split(';', 1)[0].strip().upper()
        if not content:
            continue
        words = content.split()
        command_word = words[0]
        values = {key: float(value) for key, value in WORDS.findall(content)}
        if command_word in ('G90', 'G91'):
            absolute, relative_e = command_word == 'G90', command_word == 'G91'
        elif command_word in ('M82', 'M83'):
            relative_e = command_word == 'M83'
        elif command_word == 'G92':
            for key in pos.keys() & values.keys():
                pos[key] = values[key]
        elif command_word in ('G0', 'G1', 'G2', 'G3'):
            old = dict(pos)
            for key in ('X', 'Y', 'Z'):
                if key in values:
                    pos[key] = values[key] if absolute else pos[key]+values[key]
            if 'E' in values:
                pos['E'] = pos['E']+values['E'] if relative_e else values['E']
            if feature and pos['E'] > old['E'] and command_word in ('G0', 'G1'):
                counts[feature] += 1
                features[feature].extend([[old['X'], old['Y'], old['Z']], [pos['X'], pos['Y'], pos['Z']]])
    bounds = {name: [[min(p[i] for p in points) for i in range(3)],
                     [max(p[i] for p in points) for i in range(3)]] for name, points in features.items()}
    validator = subprocess.run([str(ROOT / '.venv/Scripts/python.exe'), str(SKILL / 'scripts/gcode_tool.py'),
                                'validate', '--gcode', str(code), '--profile', str(wrapper), '--json'],
                               capture_output=True, text=True, timeout=30)
    report = {'completed_at_utc': datetime.now(timezone.utc).isoformat(),
              'source_sha256': qa['source_sha256'], 'project_sha256': qa['project_sha256'],
              'native_exit_code': result.returncode, 'native_result': native_result,
              'elapsed_seconds': round(time.monotonic()-started, 3),
              'gcode_sha256': hashlib.sha256(raw).hexdigest(),
              'gcode_matches_native_archive_and_md5': True,
              'feature_extrusion_moves': dict(counts), 'feature_extrusion_bounds_mm': bounds,
              'generic_validator': {'exit_code': validator.returncode, 'stdout': validator.stdout,
                                    'stderr': validator.stderr},
              'limitations': ['Static feature path facts do not simulate firmware or printed strength.',
                              'Feature bounds sample positive-extrusion G0/G1 endpoints; arcs are not included.',
                              'Generic gcode validator does not support the native Bambu backend; no substitute profile was invented.'],
              'uploaded': False, 'print_started': False}
    bore_audit = subprocess.run([sys.executable, str(HERE/'audit_hinge_bore.py'), '--require-no-support'],
                                capture_output=True, text=True, timeout=30)
    if bore_audit.returncode:
        raise RuntimeError('M5 bore toolpath check failed: '+bore_audit.stdout+bore_audit.stderr)
    report['hinge_bore_toolpath_qa'] = 'hinge-bore-toolpath-qa.json'
    report['hinge_bore_model_and_support_clear'] = True
    (HERE / 'slice-qa.json').write_text(json.dumps(report, indent=2)+'\n')
    qa['native_slice_review_pending'] = False
    qa['native_slice_qa'] = 'slice-qa.json'
    qa['native_slice_success'] = True
    (HERE / 'project-qa.json').write_text(json.dumps(qa, indent=2)+'\n')
    print(json.dumps({'native_slice_success': True, 'source_sha256': qa['source_sha256'],
                      'project_sha256': qa['project_sha256'], 'estimated_seconds': plate['total_predication'],
                      'estimated_grams': plate['filaments'][0]['total_used_g'],
                      'native_warning': plate.get('warning_message', ''),
                      'support_extrusion_moves': counts['Support']+counts['Support interface']}))


if __name__ == '__main__':
    main()
