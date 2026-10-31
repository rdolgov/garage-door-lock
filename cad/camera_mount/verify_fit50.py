"""Measure the one requested 50 mm fit coupon without exporting or changing CAD.

Run with the project's .venv Python. Writes reports/fit50-dimensions.json only.
The opening measurements intersect the constructed solid with an X-directed edge.
"""
import datetime
import hashlib
import importlib.util
import json
from pathlib import Path

from build123d import Edge, import_step
import trimesh
from OCP.BRepCheck import BRepCheck_Shell, BRepCheck_NoError

BASE = Path(__file__).resolve().parent
ENTRY = BASE / 'fit50_50_0.step.py'
SOURCES = [ENTRY] + [BASE / name for name in
                     ('pushon_parts.py', 'modular_parts.py', 'pod_parts.py')]


def hashes():
    return {str(path): hashlib.sha256(path.read_bytes()).hexdigest()
            for path in SOURCES}


def line_section(shape, y, z):
    intersection = shape.intersect(Edge.make_line((-100, y, z), (100, y, z)))
    pieces = list(intersection) if isinstance(intersection, list) else (
        [intersection] if intersection else [])
    intervals = []
    for piece in pieces:
        for edge in piece.edges():
            xs = [v.center().X for v in edge.vertices()]
            if xs and max(xs)-min(xs) > 1e-7:
                intervals.append([min(xs), max(xs)])
    intervals.sort()
    if len(intervals) != 2:
        raise ValueError(f'Expected exactly two arm intervals, got {intervals}')
    return {'y_mm': y, 'z_mm': z, 'solid_intervals_x_mm': intervals,
            'clear_span_mm': intervals[1][0]-intervals[0][1],
            'left_section_thickness_mm': intervals[0][1]-intervals[0][0],
            'right_section_thickness_mm': intervals[1][1]-intervals[1][0]}


before = hashes()
spec = importlib.util.spec_from_file_location('fit50_entry_review', ENTRY)
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)
shape = module.gen_step()
box = shape.bounding_box()
saved_step = import_step(str(BASE / 'fit50_50_0.step'))
mesh = trimesh.load(str(BASE / 'fit50_50_0.stl'), force='mesh')
source_bounds = [list(box.min), list(box.max)]
step_box = saved_step.bounding_box()
step_bounds = [list(step_box.min), list(step_box.max)]
delta = lambda aa, bb: max(abs(a-b) for row_a, row_b in zip(aa, bb)
                          for a, b in zip(row_a, row_b))
exports = {
    'saved_step_valid': saved_step.is_valid,
    'step_source_max_bound_delta_mm': delta(source_bounds, step_bounds),
    'stl_source_max_bound_delta_mm': delta(source_bounds, mesh.bounds.tolist()),
    'stl_watertight': bool(mesh.is_watertight),
    'stl_winding_consistent': bool(mesh.is_winding_consistent),
    'stl_volume_mm3': float(mesh.volume),
    'stl_triangle_count': len(mesh.faces),
}
volumes = [solid.volume for solid in shape.solids()]
contact = line_section(shape, 16.5, 6)
hard_gap = line_section(shape, 10, 6)
geometry = {
    'valid': shape.is_valid,
    'solid_count': len(volumes),
    'solid_volumes_mm3': volumes,
    'all_shells_closed': all(BRepCheck_Shell(shell.wrapped).Closed() == BRepCheck_NoError
                             for shell in shape.shells()),
    'bbox_min_mm': list(box.min),
    'bbox_max_mm': list(box.max),
    'bbox_size_mm': list(box.size),
}
close = lambda a, b: abs(a-b) < 1e-6
checks = {
    'single_valid_closed_positive_solid': geometry['valid'] and len(volumes) == 1
        and all(v > 0 for v in volumes) and geometry['all_shells_closed'],
    'actual_contact_opening_50_mm': close(contact['clear_span_mm'], 50),
    'actual_hard_opening_50_4_mm': close(hard_gap['clear_span_mm'], 50.4),
    'actual_straight_arm_wall_2_4_mm': all(close(hard_gap[key], 2.4) for key in
        ('left_section_thickness_mm', 'right_section_thickness_mm')),
    'overall_60_2_by_29_1_by_12_mm': all(close(a, b) for a, b in
        zip(box.size, (60.2, 29.1, 12))),
    'bed_min_z_zero': close(box.min.Z, 0),
    'sources_unchanged_during_review': hashes() == before,
    'saved_step_valid_and_source_bounds_match': exports['saved_step_valid']
        and exports['step_source_max_bound_delta_mm'] < 1e-5,
    'watertight_positive_stl_and_bounds_match': exports['stl_watertight']
        and exports['stl_winding_consistent'] and mesh.volume > 0
        and exports['stl_source_max_bound_delta_mm'] < .04,
}
report = {
    'generated_at_utc': datetime.datetime.now(datetime.timezone.utc).isoformat(),
    'scope': 'Read-only static BRep dimensions and saved STEP/STL comparison of the single 50 mm coupon; no slicing, printing, physical force or fit prediction.',
    'source_sha256': before,
    'geometry': geometry,
    'exports': exports,
    'contact_rib_section': contact,
    'straight_wall_section': hard_gap,
    'checks': checks,
    'all_checks_passed': all(checks.values()),
    'limitations': ['50 mm is the unflexed contact opening, not the overall part width.',
                    'Physical printed tolerance, track profile and retention force remain unverified.'],
}
target = BASE / 'reports' / 'fit50-dimensions.json'
target.parent.mkdir(exist_ok=True)
target.write_text(json.dumps(report, indent=2)+'\n', encoding='utf-8')
print(json.dumps({'report': str(target), 'passed': report['all_checks_passed'],
                  'checks': checks, 'bbox_size_mm': list(box.size),
                  'contact_opening_mm': contact['clear_span_mm']}))
if not report['all_checks_passed']:
    raise SystemExit(1)
