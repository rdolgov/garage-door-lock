"""Measure saved STEP thread sections and compare the delivered STL exports."""
from datetime import datetime, timezone
import hashlib
import importlib.util
import json
from math import cos, sin, radians
from pathlib import Path
from statistics import median

from build123d import Edge, import_step
from OCP.BRepCheck import BRepCheck_Shell, BRepCheck_NoError
from OCP.BRepGProp import BRepGProp
from OCP.GProp import GProp_GProps
import trimesh

BASE = Path(__file__).resolve().parent
PITCH = 1.27


def precise_volume(shape):
    # Swept BSpline faces need adaptive integration with span subdivision.
    # The default build123d .volume uses lower-precision mass integration.
    props = GProp_GProps()
    error = BRepGProp.VolumePropertiesGK_s(shape.wrapped, props, 1e-10,
                                          True, True, False, False, False)
    if error < 0:
        raise ValueError('Adaptive volume integration failed')
    return props.Mass(), error


def edge_intervals(shape, start, end, axis):
    hit = shape.intersect(Edge.make_line(start, end))
    pieces = list(hit) if isinstance(hit, list) else ([hit] if hit else [])
    result = []
    for piece in pieces:
        for edge in piece.edges():
            box = edge.bounding_box()
            result.append((list(box.min)[axis], list(box.max)[axis]))
    return sorted(result)


def bands(shape, diameter, angle):
    radius = diameter/2-.25
    theta = radians(angle)
    x, y = radius*cos(theta), radius*sin(theta)
    lo, hi = 4.30, 7.20
    raw = edge_intervals(shape, (x, y, lo), (x, y, hi), 2)
    full = [(a, b) for a, b in raw if a > lo+1e-4 and b < hi-1e-4]
    return {'angle_degrees': angle, 'radius_mm': radius, 'bands_z_mm': full,
            'centres_z_mm': sorted({round((a+b)/2, 7) for a, b in full})}


def verify(name, diameter=None):
    saved = import_step(str(BASE/(name+'.step')))
    mesh = trimesh.load(str(BASE/(name+'.stl')), force='mesh')
    spec = importlib.util.spec_from_file_location(name+'_verify', BASE/(name+'.step.py'))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    authored = module.gen_step()
    saved_volume, saved_volume_error = precise_volume(saved)
    source_volume, source_volume_error = precise_volume(authored)
    box = saved.bounding_box()
    expected_solids = 1 if diameter else 2
    expected_size = (20, 20, 8) if diameter else (48, 20, 8)
    source_bounds = [list(authored.bounding_box().min), list(authored.bounding_box().max)]
    saved_bounds = [list(box.min), list(box.max)]
    def delta(a, b):
        return max(abs(x-y) for aa, bb in zip(a, b) for x, y in zip(aa, bb))
    checks = {
        'valid_expected_solids': saved.is_valid and len(saved.solids()) == expected_solids,
        'all_shells_closed': all(BRepCheck_Shell(s.wrapped).Closed() == BRepCheck_NoError for s in saved.shells()),
        'positive_solid_volumes': all(s.volume > 0 for s in saved.solids()),
        'specified_overall_bounds': all(abs(a-b) < 1e-5 for a, b in zip(box.size, expected_size)),
        'flat_bed_z_zero': abs(box.min.Z) < 1e-5,
        'saved_step_matches_authored_bounds_and_volume': delta(source_bounds, saved_bounds) < 1e-5
            and abs(saved_volume-source_volume) < 1e-4,
        'stl_watertight_positive_consistent': bool(mesh.is_watertight and mesh.is_winding_consistent and mesh.volume > 0),
        'stl_bounds_match_step': delta(saved_bounds, mesh.bounds.tolist()) < .02,
        'stl_volume_within_half_percent': abs(mesh.volume-saved_volume)/saved_volume < .005,
    }
    result = {'step': name+'.step', 'bbox_size_mm': list(box.size),
              'step_volume_mm3': saved_volume, 'stl_triangles': len(mesh.faces),
              'adaptive_source_volume_mm3': source_volume,
              'step_source_volume_delta_mm3': saved_volume-source_volume,
              'adaptive_integration_error_estimates': [source_volume_error, saved_volume_error],
              'step_to_stl_bound_delta_mm': delta(saved_bounds, mesh.bounds.tolist())}
    if diameter:
        bx, by = bands(saved, diameter, 0), bands(saved, diameter, 90)
        cx, cy = bx['centres_z_mm'], by['centres_z_mm']
        spacings = [b-a for row in (cx, cy) for a, b in zip(row, row[1:])]
        phase = median(((y-x+PITCH/2) % PITCH)-PITCH/2 for x in cx for y in cy)
        measured_major = 2*max(b for a, b in edge_intervals(saved, (0, 0, cx[0]), (10, 0, cx[0]), 0))
        root_z = (cx[0]+cx[1])/2
        measured_minor = 2*max(b for a, b in edge_intervals(saved, (0, 0, root_z), (10, 0, root_z), 0))
        checks.update({
            'physical_crest_pitch_1_27': len(cx) >= 2 and len(cy) >= 2
                and all(abs(p-PITCH) < .005 for p in spacings),
            'physical_right_hand_quarter_turn_rise': abs(phase-PITCH/4) < .005,
            'actual_crest_major_diameter': abs(measured_major-diameter) < .005,
            'actual_root_diameter': abs(measured_minor-(diameter-2*.61343466*PITCH)) < .005,
            'four_mm_stud_above_bearing_face': abs(box.max.Z-4-4) < 1e-5,
        })
        result['actual_thread_sections'] = {'x': bx, 'y': by,
            'crest_spacings_mm': spacings, 'quarter_turn_rise_mm': phase,
            'crest_major_diameter_mm': measured_major, 'root_diameter_mm': measured_minor}
    checks = {key: bool(value) for key, value in checks.items()}
    result['checks'] = checks
    result['passed'] = all(checks.values())
    return result


def main():
    results = [verify('tripod_fit_a', 6.20), verify('tripod_fit_b', 6.05),
               verify('tripod_fit_pair')]
    report = {'created_at_utc': datetime.now(timezone.utc).isoformat(),
              'scope': 'Static CAD, saved STEP physical sections and STL inspection; no slicing or physical fit/load test.',
              'source_sha256': {p.name: hashlib.sha256(p.read_bytes()).hexdigest()
                                for p in BASE.glob('*.py')},
              'models': results, 'all_checks_passed': all(r['passed'] for r in results)}
    target = BASE/'reports'/'verified-dimensions.json'
    target.write_text(json.dumps(report, indent=2)+'\n', encoding='utf-8')
    print(json.dumps({'report': str(target), 'passed': report['all_checks_passed'],
                      'models': [{k: v for k, v in r.items() if k in ('step', 'passed', 'actual_thread_sections')}
                                 for r in results]}))
    if not report['all_checks_passed']:
        raise SystemExit(1)


if __name__ == '__main__':
    main()
