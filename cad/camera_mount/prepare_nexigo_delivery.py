"""Package reviewed NexiGo mount artifacts; never starts a printer."""
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
from zipfile import ZipFile, ZIP_DEFLATED

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent
REPORTS = HERE/'reports'
NAMES = ['nexigo_clip50', 'nexigo_arm', 'nexigo_platform',
         'nexigo_assembly', 'nexigo_camera_review']


def main():
    geometry = json.loads((REPORTS/'nexigo-geometry.json').read_text())
    exports = json.loads((REPORTS/'nexigo-exports.json').read_text())
    snapshots = json.loads((REPORTS/'nexigo-snapshots.json').read_text())
    assert geometry['geometry_checks_passed']
    assert geometry['unmeasured_camera_proxy_clear_at_samples']
    assert exports['ok'] and snapshots['ok']
    for name, digest in geometry['source_sha256'].items():
        assert hashlib.sha256((HERE/name).read_bytes()).hexdigest() == digest, name
    images = [Path(o['path']) for j in snapshots['jobs'] for o in j['outputs']]
    assert len(images) == 12
    # These two parts have unchanged geometry and reuse their reviewed packets.
    reused_images = [HERE/'review'/(name+'_'+view+'_20261031T052520Z.png')
                     for name in ('nexigo_clip50', 'nexigo_platform')
                     for view in ('iso', 'opposite')]
    images += reused_images
    assert all(p.is_file() for p in images)
    visual = {
        'recorded_at_utc': datetime.now(timezone.utc).isoformat(),
        'reviewed_images': [p.name for p in images],
        'primary_models': NAMES,
        'visual_review_passed': True,
        'findings': [
            'Clip jaws and keyed receiver continuous; matching 50mm contact gap measured separately.',
            'Side arm beams, lower backing and fork form one solid without floating features.',
            'Platform has visible tripod slot, tie slots and a through-bored pitch lug.',
            'Socket centre is 75 mm beyond the long plate end; camera looks perpendicular to that long axis/down.',
            'Opposed views show seated dock and the carrier lug between fork ears.',
            'Broad beam undersides share the bed plane; horizontal bores require slicer support/cleanup review.'
        ],
        'unchanged_parts_reused_snapshots': [p.name for p in reused_images],
        'limitations': ['Camera shape is an unmeasured illustration.',
                        'Static CAD checks do not establish track grip, socket depth, print strength or friction lock.']
    }
    (REPORTS/'nexigo-visual-review.json').write_text(json.dumps(visual, indent=2)+'\n')
    files = [HERE/(name+ext) for name in NAMES for ext in ('.step.py', '.step')]
    files += [HERE/(name+'.stl') for name in NAMES[:3]]
    files += [HERE/name for name in ('nexigo_parts.py', 'pushon_parts.py',
              'modular_parts.py', 'pod_parts.py', 'verify_nexigo_geometry.py',
              'verify_nexigo_exports.py', 'prepare_nexigo_delivery.py',
              'NEXIGO.md', 'NEXIGO_BRIEF.md')]
    files += [p for p in REPORTS.glob('nexigo*.json')]
    files += images
    files += [ROOT/'requirements-cad.txt']
    assert all(p.is_file() for p in files)
    manifest = {str(p.relative_to(ROOT)): hashlib.sha256(p.read_bytes()).hexdigest() for p in files}
    target = ROOT/'garage-nexigo-side-mount-v7.zip'
    with ZipFile(target, 'w', ZIP_DEFLATED) as bundle:
        bundle.write(HERE/'NEXIGO.md', 'README.md')
        for path in files:
            bundle.write(path, path.relative_to(ROOT))
        bundle.writestr('sha256-manifest.json', json.dumps(manifest, indent=2)+'\n')
    with ZipFile(target) as bundle:
        assert bundle.testzip() is None
    print(json.dumps({'zip': str(target), 'bytes': target.stat().st_size,
                      'primary_models': NAMES, 'print_parts': NAMES[:3],
                      'checks': 'passed', 'reviewed_images': len(images)}))


if __name__ == '__main__':
    main()
