"""Package validated local artifacts; never uploads or starts a print."""
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import shutil
from zipfile import ZipFile, ZIP_DEFLATED

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent
CAD = ROOT / 'cad' / 'camera_mount'
REVIEW = ROOT / 'review' / 'camera-mount-remaining'
SLICE = HERE / 'slice-check-indexed'


def sha(data):
    return hashlib.sha256(data).hexdigest()


def main():
    qa = json.loads((HERE / 'project-qa.json').read_text())
    project = HERE / 'camera-mount-remaining-X2D-PLA.3mf'
    assert sha(project.read_bytes()) == qa['project_sha256']
    result = json.loads((SLICE / 'result.json').read_text())
    assert result['return_code'] == 0
    assert len(result['sliced_plates']) == 1
    for part in qa['parts']:
        assert part['all_checks_passed']
        assert sha((HERE / part['name']).read_bytes()) == part['sha256']

    for source, target in [
        (REVIEW / 'print-layout-iso_20261031T211621Z.png', HERE / 'print-layout.png'),
        (REVIEW / 'assembled-mount_20261031T211621Z.png', HERE / 'assembled-mount.png'),
        (SLICE / 'camera-mount-remaining-sliced.3mf', HERE / 'camera-mount-remaining-sliced.3mf'),
    ]:
        shutil.copy2(source, target)

    with ZipFile(SLICE / 'camera-mount-remaining-sliced.3mf') as z:
        for name in ['plate_1.png', 'top_1.png']:
            (HERE / ('bambu-' + name)).write_bytes(z.read('Metadata/' + name))

    files = {}
    for name in [
        'README.md', 'camera-mount-remaining-X2D-PLA.3mf',
        'camera-mount-remaining-sliced.3mf', 'nexigo_arm.stl', 'nexigo_clip50.stl',
        'print-layout.png', 'assembled-mount.png', 'bambu-plate_1.png', 'bambu-top_1.png',
    ]:
        files[name] = HERE / name
    for name in ['nexigo_arm.step', 'nexigo_clip50.step', 'remaining_print_plate.step', 'nexigo_assembly.step']:
        files['STEP/' + name] = CAD / name
    for name in [
        'nexigo_parts.py', 'modular_parts.py', 'pushon_parts.py', 'pod_parts.py',
        'nexigo_arm.step.py', 'nexigo_clip50.step.py', 'remaining_print_plate.step.py',
        'nexigo_assembly.step.py',
    ]:
        files['cad_source/' + name] = CAD / name
    files['checks/project-qa.json'] = HERE / 'project-qa.json'
    files['checks/native-slice-result.json'] = SLICE / 'result.json'
    files['checks/native-cli-result.json'] = SLICE / 'cli-result.json'
    for path in sorted((HERE / 'reports').glob('*.json')):
        files['checks/' + path.name] = path
    for name in ['arm-root-bore-repair.json', 'root-bore-repair-visual-qa.json', 'nexigo-geometry.json', 'nexigo-exports.json']:
        files['checks/' + name] = CAD / 'reports' / name

    payloads = {name: path.read_bytes() for name, path in files.items()}
    manifest = {
        'created_at_utc': datetime.now(timezone.utc).isoformat(),
        'quantity': {'nexigo_arm.stl': 1, 'nexigo_clip50.stl': 1},
        'reuse': ['existing camera platform', 'physically checked camera attachment'],
        'printer': 'Bambu Lab X2D 0.4 mm main nozzle',
        'material': 'same PLA as successful fit prints; native Bambu PLA Basic profile',
        'native_slice_return_code': result['return_code'],
        'estimated_seconds': result['sliced_plates'][0]['total_predication'],
        'estimated_grams': result['sliced_plates'][0]['filaments'][0]['total_used_g'],
        'printer_handoff': 'No upload or print start performed.',
        'files': {name: {'size_bytes': len(data), 'sha256': sha(data)} for name, data in payloads.items()},
    }
    manifest_bytes = (json.dumps(manifest, indent=2) + '\n').encode()
    (HERE / 'print-set-manifest.json').write_bytes(manifest_bytes)
    archive = HERE.parent / 'camera-mount-remaining-PLA.zip'
    with ZipFile(archive, 'w', ZIP_DEFLATED, compresslevel=6) as z:
        for name, data in payloads.items():
            z.writestr(name, data)
        z.writestr('print-set-manifest.json', manifest_bytes)
    with ZipFile(archive) as z:
        assert z.testzip() is None
        for name, data in payloads.items():
            assert z.read(name) == data
    print(json.dumps({'archive': str(archive), 'size_bytes': archive.stat().st_size,
                      'files': len(payloads) + 1, 'sha256': sha(archive.read_bytes())}))


if __name__ == '__main__':
    main()
