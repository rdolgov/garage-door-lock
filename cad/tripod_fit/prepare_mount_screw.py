"""Package the longer B-fit prototype and reviewed attachment instructions."""
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
from zipfile import ZipFile, ZIP_DEFLATED

BASE=Path(__file__).resolve().parent
ROOT=BASE.parent.parent
REPORTS=BASE/'reports'
NAMES=('tripod_mount_b10','tripod_spacers','tripod_attachment','tripod_attachment_exploded')


def main():
    geometry=json.loads((REPORTS/'mount-screw-geometry.json').read_text())
    exports=json.loads((REPORTS/'mount-screw-exports.json').read_text())
    snapshots=json.loads((REPORTS/'mount-screw-snapshots.json').read_text())
    assert geometry['all_static_geometry_checks_passed'] and exports['all_checks_passed']
    for path,digest in geometry['source_sha256'].items():
        assert hashlib.sha256(Path(path).read_bytes()).hexdigest()==digest, path
    images=[Path(o['path']) for j in snapshots['jobs'] for o in j['outputs']]
    assert len(images)==14 and all(p.is_file() for p in images)
    visual={'reviewed_at_utc':datetime.now(timezone.utc).isoformat(),
            'reviewed_snapshots':[p.name for p in images], 'passed':True,
            'findings':['Solid shaft and continuous helical thread; two head dimples visible.',
                        'Three open rings have matching one/two/three identifying dimples.',
                        'Spacer sits between screw head and platform underside.',
                        'Thread emerges from the upper central slot; camera belongs above the flat seat.',
                        'Exploded views show separate aligned pieces without collision.'],
            'limitations':['Female socket depth/fit and cause of incomplete seating remain unverified.',
                           'Static checks do not establish retention strength or print quality.']}
    (REPORTS/'mount-screw-visual-review.json').write_text(json.dumps(visual,indent=2)+'\n')
    files=[Path(p) for p in geometry['source_sha256']]
    files += [BASE/(name+'.step') for name in NAMES]
    files += [BASE/(name+'.stl') for name in NAMES[:2]]
    files += [BASE/name for name in ('ATTACH_CAMERA.md','MOUNTING_SCREW_BRIEF.md',
                                    'review_mount_screw.py','review_gauges.py','prepare_mount_screw.py')]
    files += [REPORTS/name for name in ('mount-screw-geometry.json','mount-screw-exports.json',
                                       'mount-screw-snapshots.json','mount-screw-visual-review.json')]
    files += [REPORTS/(name+'-'+kind+'.json') for name in NAMES for kind in ('facts','validate')]
    files += images+[ROOT/'requirements-cad.txt']
    files=list(dict.fromkeys(files))
    assert all(p.is_file() for p in files)
    target=ROOT/'garage-nexigo-mounting-screw-v8.zip'
    manifest={str(p.relative_to(ROOT)):hashlib.sha256(p.read_bytes()).hexdigest() for p in files}
    with ZipFile(target,'w',ZIP_DEFLATED) as bundle:
        bundle.write(BASE/'ATTACH_CAMERA.md','README.md')
        for path in files:
            bundle.write(path,path.relative_to(ROOT))
        bundle.writestr('sha256-manifest.json',json.dumps(manifest,indent=2)+'\n')
    with ZipFile(target) as bundle:
        assert bundle.testzip() is None
    print(json.dumps({'zip':str(target),'bytes':target.stat().st_size,
                      'reviewed_snapshots':len(images),'static_checks':'passed',
                      'socket_depth':'unverified','print_files':[name+'.stl' for name in NAMES[:2]]}))


if __name__=='__main__':
    main()
