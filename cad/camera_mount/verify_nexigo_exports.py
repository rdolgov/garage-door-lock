"""Cross-check NexiGo source geometry, saved STEP and individual print meshes."""
from datetime import datetime, timezone
import hashlib
import importlib.util
import json
from pathlib import Path
import sys

from build123d import import_step
from OCP.BRepCheck import BRepCheck_NoError, BRepCheck_Shell
import trimesh

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
PARTS = ('nexigo_clip50', 'nexigo_arm', 'nexigo_platform')
ASSEMBLIES = ('nexigo_assembly', 'nexigo_camera_review')
NAMES = PARTS + ASSEMBLIES
DEPENDENCIES = ('nexigo_parts.py', 'pushon_parts.py', 'modular_parts.py', 'pod_parts.py')


def hashes():
    files = [HERE/(name+'.step.py') for name in NAMES]
    files += [HERE/name for name in DEPENDENCIES]
    files.append(Path(__file__).resolve())
    return {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in files}


def bounds(shape):
    box = shape.bounding_box()
    return [list(box.min), list(box.max)]


def delta(first, second):
    return max(abs(a-b) for aa, bb in zip(first, second) for a, b in zip(aa, bb))


def closed(shape):
    return all(BRepCheck_Shell(shell.wrapped).Closed() == BRepCheck_NoError
               for shell in shape.shells())


def verify(name):
    spec = importlib.util.spec_from_file_location('verify_export_'+name,
                                                 HERE/(name+'.step.py'))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    source = module.gen_step()
    saved = import_step(str(HERE/(name+'.step')))
    sb, tb = bounds(source), bounds(saved)
    source_solids, saved_solids = list(source.solids()), list(saved.solids())
    expected = 1 if name in PARTS else (3 if name == 'nexigo_assembly' else 5)
    checks = {
        'source_and_saved_step_valid': source.is_valid and saved.is_valid,
        'source_and_saved_closed_shells': closed(source) and closed(saved),
        'expected_source_and_saved_solid_count': len(source_solids) == len(saved_solids) == expected,
        'source_and_saved_positive_solids': all(s.volume > 0 for s in source_solids+saved_solids),
        'saved_step_source_bounds_match_1e_minus5_mm': delta(sb, tb) < 1e-5,
    }
    row = {'name': name, 'source_bounds_mm': sb, 'saved_step_bounds_mm': tb,
           'source_solid_count': len(source_solids), 'saved_step_solid_count': len(saved_solids),
           'saved_step_source_bound_delta_mm': delta(sb, tb)}
    if name in PARTS:
        mesh = trimesh.load(str(HERE/(name+'.stl')), force='mesh')
        mesh_delta = delta(tb, mesh.bounds.tolist())
        checks.update({
            'source_and_step_print_min_z_zero': abs(sb[0][2]) < 1e-5 and abs(tb[0][2]) < 1e-5,
            'stl_watertight': mesh.is_watertight,
            'stl_winding_consistent': mesh.is_winding_consistent,
            'stl_positive_volume': mesh.volume > 0,
            'stl_step_bounds_match_0p04_mm': mesh_delta < .04,
            'stl_print_min_z_zero': abs(float(mesh.bounds[0][2])) < .04,
        })
        row.update(stl_bounds_mm=mesh.bounds.tolist(), stl_step_bound_delta_mm=mesh_delta,
                   stl_volume_mm3=float(mesh.volume), stl_triangles=len(mesh.faces),
                   saved_step_volume_mm3=saved.volume, print_min_z_mm=tb[0][2])
    row['checks'] = {key: bool(value) for key, value in checks.items()}
    row['ok'] = all(row['checks'].values())
    return row


def main():
    before = hashes()
    rows = []
    for name in NAMES:
        try:
            rows.append(verify(name))
        except Exception as error:
            rows.append({'name': name, 'ok': False,
                         'error': f'{type(error).__name__}: {error}'})
    unchanged = before == hashes()
    result = {'generated_at_utc': datetime.now(timezone.utc).isoformat(),
              'scope': 'Static source/STEP/STL export checks; no physical fit, load test or slicing.',
              'source_sha256': before, 'sources_unchanged_during_review': unchanged,
              'models': rows, 'ok': unchanged and all(row['ok'] for row in rows)}
    report = HERE/'reports'/'nexigo-exports.json'
    report.parent.mkdir(exist_ok=True)
    report.write_text(json.dumps(result, indent=2)+'\n', encoding='utf-8')
    print(json.dumps({'ok': result['ok'], 'report': str(report),
                      'models': [{'name': r['name'], 'ok': r['ok'],
                                  'failed_checks': [k for k, v in r.get('checks', {}).items() if not v],
                                  **({'error': r['error']} if 'error' in r else {})} for r in rows]}))
    if not result['ok']:
        raise SystemExit(1)


if __name__ == '__main__':
    main()
