"""Static checks for the longer B prototype; no socket depth/retention claim."""
from datetime import datetime, timezone
import hashlib
import itertools
import json
from math import cos, sin, radians
from pathlib import Path
from statistics import median
import sys

from build123d import Edge, GeomType, Location, Pos, Vector, import_step
from OCP.BRepCheck import BRepCheck_NoError, BRepCheck_Shell

import mount_screw_parts as m
from tripod_screw_parts import make_screw

BASE = Path(__file__).resolve().parent
MOUNT = BASE.parent/'camera_mount'
sys.path.insert(0, str(MOUNT))
import nexigo_parts as n

NAMES = ('tripod_mount_b10', 'tripod_spacers', 'tripod_attachment', 'tripod_attachment_exploded')
SOURCES = [BASE/name for name in ('tripod_screw_parts.py', 'mount_screw_parts.py', 'verify_mount_screw.py')]
SOURCES += [BASE/(name+'.step.py') for name in NAMES]
SOURCES += [MOUNT/name for name in ('nexigo_parts.py', 'pushon_parts.py', 'modular_parts.py', 'pod_parts.py')]
PITCH = 1.27


def hashes():
    return {str(path): hashlib.sha256(path.read_bytes()).hexdigest() for path in SOURCES}


def sequence(result):
    return list(result) if isinstance(result, list) else ([result] if result else [])


def stats(shape):
    box = shape.bounding_box()
    return {'valid': bool(shape.is_valid), 'solid_count': len(shape.solids()),
            'positive_volumes': all(s.volume > 0 for s in shape.solids()),
            'closed_shells': all(BRepCheck_Shell(s.wrapped).Closed() == BRepCheck_NoError for s in shape.shells()),
            'bounds_mm': [list(box.min), list(box.max)], 'size_mm': list(box.size)}


def intervals(shape, start, end, axis):
    return sorted((list(edge.bounding_box().min)[axis], list(edge.bounding_box().max)[axis])
                  for part in sequence(shape.intersect(Edge.make_line(start, end))) for edge in part.edges())


def max_bounds_delta(first, second):
    a, b = first.bounding_box(), second.bounding_box()
    return max(abs(x-y) for aa, bb in ((a.min, b.min), (a.max, b.max)) for x, y in zip(aa, bb))


def overlap(first, second):
    a, b = first.bounding_box(), second.bounding_box()
    if any(am < bn-1e-7 or bm < an-1e-7 for am, bn, bm, an in zip(a.max, b.min, b.max, a.min)):
        return 0.0
    return sum(s.volume for s in sequence(first.intersect(second)))


def thread_sections(shape, end_z=13.1):
    result = []
    for angle in (0, 90):
        radius = 6.05/2-.25
        a = radians(angle)
        x, y = radius*cos(a), radius*sin(a)
        lo, hi = 4.3, end_z
        bands = [(z0, z1) for z0, z1 in intervals(shape, (x, y, lo), (x, y, hi), 2)
                 if z0 > lo+1e-4 and z1 < hi-1e-4]
        centres = sorted({round((z0+z1)/2, 7) for z0, z1 in bands})
        result.append({'azimuth_deg': angle, 'radius_mm': radius, 'bands_z_mm': bands, 'centres_z_mm': centres})
    cx, cy = [r['centres_z_mm'] for r in result]
    if len(cx) < 2 or len(cy) < 2:
        raise AssertionError('Not enough physical crest sections to measure pitch')
    spacing = [b-a for row in (cx, cy) for a, b in zip(row, row[1:])]
    phase = median(((y-x+PITCH/2) % PITCH)-PITCH/2 for x in cx for y in cy)
    major = 2*max(b for a, b in intervals(shape, (0, 0, cx[0]), (10, 0, cx[0]), 0))
    root_z = (cx[0]+cx[1])/2
    root_intervals = intervals(shape, (0, 0, root_z), (10, 0, root_z), 0)
    minor = 2*max(b for a, b in root_intervals) if root_intervals else None
    return {'sections': result, 'crest_pitch_mm': spacing, 'quarter_turn_rise_mm': phase,
            'measured_crest_diameter_mm': major, 'measured_root_diameter_mm': minor,
            'root_section_z_mm': root_z, 'root_section_intervals_x_mm': root_intervals}


def main():
    before = hashes()
    screw = m.make_mount_screw()
    pack = m.make_spacer_pack()
    attachment = m.make_attachment()
    exploded = m.make_attachment(exploded=True)
    source_shapes = dict(zip(NAMES, (screw, pack, attachment, exploded)))
    saved_shapes = {name: import_step(str(BASE/(name+'.step'))) for name in NAMES}
    saved = saved_shapes['tripod_mount_b10']
    thread = thread_sections(saved)
    core_points = [{'z_mm': z,
                    'saved_axis_filled': bool(saved.is_inside(Vector(0, 0, z))),
                    'saved_radius2_x_filled': bool(saved.is_inside(Vector(2, 0, z))),
                    'saved_radius2_y_filled': bool(saved.is_inside(Vector(0, 2, z))),
                    'source_axis_filled': bool(screw.is_inside(Vector(0, 0, z))),
                    'source_radius2_x_filled': bool(screw.is_inside(Vector(2, 0, z)))}
                   for z in (4.1, 5.27, 5.905, 6.54, 8, 10, 12, 13.8)]
    screw_box = saved.bounding_box()
    head = intervals(saved, (-10, 0, 2), (10, 0, 2), 0)
    head_height = intervals(saved, (0, 5, -1), (0, 5, 5), 2)
    dimples = []
    for face in saved.faces():
        if face.geom_type == GeomType.CYLINDER and abs(getattr(face, 'radius', 0)-.55) < 1e-6:
            axis = face.axis_of_rotation
            dimples.append({'axis_mm': list(axis.position), 'direction': list(axis.direction)})

    spacer_measurements = []
    for thickness in (1, 2, 3):
        ring = m.make_spacer(thickness)
        cross = intervals(ring, (-10, 0, thickness/2), (10, 0, thickness/2), 0)
        height = intervals(ring, (0, 4, -1), (0, 4, thickness+1), 2)
        assert len(cross) == 2 and len(height) == 1
        spacer_measurements.append({'thickness_spec_mm': thickness, 'geometry': stats(ring),
            'actual_od_mm': cross[-1][1]-cross[0][0], 'actual_id_mm': cross[1][0]-cross[0][1],
            'actual_thickness_mm': height[0][1]-height[0][0],
            'nominal_projection_above_platform_mm': 10-6-thickness,
            'full_profile_length_after_0p65mm_lead_mm': 10-6-thickness-.65})

    expected_spacer = Pos(0, 0, -8)*m.make_spacer(2)
    expected_screw = Pos(0, 0, -12)*screw
    by_label = {shape.label: shape for shape in attachment.children}
    installed_screw = by_label['screw_FROM_BELOW_2mm_camera_projection']
    installed_spacer = by_label['2mm_spacer_under_platform']
    installed_platform = by_label['platform_6mm_CAMERA_SITS_ON_TOP_Z0']
    stack = {
        'platform_top_z_mm': installed_platform.bounding_box().max.Z,
        'platform_bottom_at_ring_z_mm': -6.0,
        'ring_bottom_z_mm': installed_spacer.bounding_box().min.Z,
        'ring_top_z_mm': installed_spacer.bounding_box().max.Z,
        'screw_tip_z_mm': installed_screw.bounding_box().max.Z,
        'illustrated_projection_mm': installed_screw.bounding_box().max.Z-installed_platform.bounding_box().max.Z,
        'spacer_transform_bound_delta_mm': max_bounds_delta(installed_spacer, expected_spacer),
        'screw_transform_bound_delta_mm': max_bounds_delta(installed_screw, expected_screw),
        'platform_transform_bound_delta_mm': max_bounds_delta(installed_platform, n.make_platform_local()),
    }

    platform, arm = n.make_platform_local(), n.make_arm_installed()
    poses = []
    for thickness, angle, slot in itertools.product((1, 2, 3), (0, 30, 45, 60), (-5.7, 0, 5.7)):
        pose = n.platform_installed_pose(angle)
        hardware = [('B10_screw', pose*Pos(0, slot, -10-thickness)*screw),
                    ('spacer', pose*Pos(0, slot, -6-thickness)*m.make_spacer(thickness))]
        printed = [('platform', pose*platform), ('arm', arm)]
        collisions = []
        for (an, a), (bn, b) in itertools.product(hardware, printed):
            volume = overlap(a, b)
            if volume > 1e-5:
                collisions.append({'a': an, 'b': bn, 'intersection_mm3': volume})
        screw_ring_overlap = overlap(hardware[0][1], hardware[1][1])
        if screw_ring_overlap > 1e-5:
            collisions.append({'a': 'B10_screw', 'b': 'spacer', 'intersection_mm3': screw_ring_overlap})
        poses.append({'spacer_mm': thickness, 'pitch_deg': angle, 'slot_mm': slot,
                      'projection_mm': 4-thickness, 'collisions': collisions})

    expected_counts = (1, 3, 3, 3)
    model_rows = []
    for name, count in zip(NAMES, expected_counts):
        source_stats, step_stats = stats(source_shapes[name]), stats(saved_shapes[name])
        delta = max_bounds_delta(source_shapes[name], saved_shapes[name])
        model_rows.append({'name': name, 'source': source_stats, 'saved_step': step_stats,
                           'expected_solids': count, 'step_source_bound_delta_mm': delta})
    old_b = make_screw('b')
    checks = {
        'source_and_saved_valid_closed_positive_expected_solids': all(
            r[k]['valid'] and r[k]['closed_shells'] and r[k]['positive_volumes']
            and r[k]['solid_count'] == r['expected_solids'] for r in model_rows for k in ('source', 'saved_step')),
        'saved_step_matches_source_bounds': all(r['step_source_bound_delta_mm'] < 1e-5 for r in model_rows),
        'screw_12mm_head_14mm_overall': all(abs(a-b) < 1e-5 for a, b in zip(screw_box.size, (12, 12, 14))),
        'head_4mm_thick': len(head_height) == 1 and abs(head_height[0][1]-head_height[0][0]-4) < 1e-5,
        'head_actual_12mm_diameter': len(head) == 1 and abs(head[0][1]-head[0][0]-12) < 1e-5,
        'ten_mm_stud_above_head_bearing_face': abs(screw_box.max.Z-4-10) < 1e-5,
        'actual_crest_6p05_and_root_diameter': abs(thread['measured_crest_diameter_mm']-6.05) < .005
            and thread['measured_root_diameter_mm'] is not None
            and abs(thread['measured_root_diameter_mm']-(6.05-2*.61343466*1.27)) < .005,
        'solid_shaft_core_material_present_at_all_sampled_heights': all(
            all(value for key, value in row.items() if key != 'z_mm') for row in core_points),
        'physical_crest_pitch_1p27mm': all(abs(d-PITCH) < .005 for d in thread['crest_pitch_mm']),
        'physical_right_hand_quarter_turn_advance': abs(thread['quarter_turn_rise_mm']-PITCH/4) < .005,
        'two_identification_dimples': len(dimples) == 2 and all(abs(abs(r['axis_mm'][0])-4.2) < 1e-5 for r in dimples),
        'all_spacers_12od_6p6id_1_2_3thick': all(
            abs(r['actual_od_mm']-12) < 1e-5 and abs(r['actual_id_mm']-6.6) < 1e-5
            and abs(r['actual_thickness_mm']-r['thickness_spec_mm']) < 1e-5
            and r['geometry']['valid'] and r['geometry']['solid_count'] == 1 for r in spacer_measurements),
        'screw_and_spacer_pack_flat_bed_z0': abs(screw_box.min.Z) < 1e-5 and abs(pack.bounding_box().min.Z) < 1e-5,
        'illustrated_two_mm_projection_only': abs(stack['illustrated_projection_mm']-2) < 1e-5,
        'illustrated_mating_frames_and_contacts': all(stack[key] < 1e-5 for key in
            ('spacer_transform_bound_delta_mm', 'screw_transform_bound_delta_mm', 'platform_transform_bound_delta_mm'))
            and abs(stack['ring_top_z_mm']+6) < 1e-5 and abs(stack['ring_bottom_z_mm']+8) < 1e-5,
        'no_screw_spacer_platform_arm_collisions_at_36_cases': all(not row['collisions'] for row in poses),
        'old_B_default_20mm_head_4mm_stud_dimensions_preserved': all(abs(a-b) < 1e-5
            for a, b in zip(old_b.bounding_box().size, (20, 20, 8))),
        'sources_unchanged_during_review': before == hashes(),
    }
    report = {'created_at_utc': datetime.now(timezone.utc).isoformat(),
              'scope': 'Static geometry and source/saved STEP correspondence only. No camera socket depth, thread fit, retention, print, hardware motion or load validation.',
              'source_sha256': before, 'models': model_rows, 'actual_saved_step_thread': thread,
              'solid_shaft_core_point_checks': core_points,
              'head_dimples': dimples, 'spacers': spacer_measurements, 'illustrated_stack': stack,
              'static_clearance_cases': poses, 'checks': checks,
              'all_static_geometry_checks_passed': all(checks.values()),
              'limitations': [
                  'User reports the earlier B gauge stopped with a gap; socket bottoming versus thread binding remains unresolved.',
                  'The 10mm dimension is under-head length; platform and spacer consume it. It does not authorize deeper camera insertion.',
                  '1/2/3mm spacers yield only 3/2/1mm geometric projection. The 3mm spacer is a gentle start probe, not a camera-supporting attachment.',
                  'No spacer or projection is asserted to be safe for the unknown camera socket.',
                  'A metal camera screw remains the intended permanent attachment after fit/depth verification.',
              ]}
    target = BASE/'reports'/'mount-screw-geometry.json'
    target.parent.mkdir(exist_ok=True)
    target.write_text(json.dumps(report, indent=2)+'\n')
    print(json.dumps({'report': str(target), 'passed': report['all_static_geometry_checks_passed'],
                      'checks': checks, 'clearance_case_count': len(poses),
                      'illustrated_projection_mm': stack['illustrated_projection_mm']}))
    if not report['all_static_geometry_checks_passed']:
        raise SystemExit(1)


if __name__ == '__main__':
    main()
