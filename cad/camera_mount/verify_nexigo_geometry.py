"""Read-only source BRep checks and nominal hardware envelopes for NexiGo mount.

Writes reports/nexigo-geometry.json. No slicing, physical motion, load test or
camera dimension verification is performed. Camera geometry is an unmeasured
orientation envelope, separate from the printed-part pass/fail checks.
"""
from datetime import datetime, timezone
import hashlib
import itertools
import json
from math import cos, radians, sin, tan, sqrt
from pathlib import Path

from build123d import Align, Cylinder, Edge, GeomType, Location, Pos, RegularPolygon, Rot, Vector, extrude
from OCP.BRepCheck import BRepCheck_Shell, BRepCheck_NoError
import nexigo_parts as p

BASE = Path(__file__).resolve().parent
SOURCES = [BASE/name for name in ('nexigo_parts.py', 'pushon_parts.py', 'modular_parts.py', 'pod_parts.py')]
HASHES = {path.name: hashlib.sha256(path.read_bytes()).hexdigest() for path in SOURCES}


def seq(value):
    return list(value) if isinstance(value, list) else ([value] if value else [])


def vec(value):
    return [float(x) for x in value]


def point(pose, xyz):
    return (pose*Location(xyz)).position


def direction(pose, xyz):
    return (point(pose, xyz)-point(pose, (0, 0, 0))).normalized()


def stats(shape):
    bounds = shape.bounding_box()
    return {'valid': bool(shape.is_valid), 'solids': len(shape.solids()),
            'all_positive': all(s.volume > 0 for s in shape.solids()),
            'all_shells_closed': all(BRepCheck_Shell(s.wrapped).Closed() == BRepCheck_NoError for s in shape.shells()),
            'bbox_min_mm': vec(bounds.min), 'bbox_max_mm': vec(bounds.max), 'bbox_size_mm': vec(bounds.size)}


def overlap(a, b):
    aa, bb = a.bounding_box(), b.bounding_box()
    if any(x < y-1e-7 or z < w-1e-7 for x, y, z, w in zip(aa.max, bb.min, bb.max, aa.min)):
        return 0.0
    return sum(s.volume for s in seq(a.intersect(b)))


def intersections(named_a, named_b, self_pairs=False):
    pairs = itertools.combinations(named_a, 2) if self_pairs else itertools.product(named_a, named_b)
    hits = []
    for (an, a), (bn, b) in pairs:
        volume = overlap(a, b)
        if volume > 1e-5:
            hits.append({'a': an, 'b': bn, 'intersection_mm3': volume})
    return hits


def intervals(shape, start, end, axis):
    return sorted((list(e.bounding_box().min)[axis], list(e.bounding_box().max)[axis])
                  for s in seq(shape.intersect(Edge.make_line(start, end))) for e in s.edges())


def gap_between_two(shape, start, end, axis):
    values = intervals(shape, start, end, axis)
    centre = (start[axis]+end[axis])/2
    negative = [b for a, b in values if b <= centre+1e-6]
    positive = [a for a, b in values if a >= centre-1e-6]
    if not negative or not positive:
        raise ValueError(f'Expected a central gap: {values}')
    return {'solid_intervals_mm': values, 'clear_gap_mm': min(positive)-max(negative)}


def y_cyl(d, start, length, x, z):
    return Pos(x, start, z)*Rot(-90, 0, 0)*Cylinder(d/2, length, align=(Align.CENTER, Align.CENTER, Align.MIN))


def z_cyl(d, start, length):
    return Pos(0, 0, start)*Cylinder(d/2, length, align=(Align.CENTER, Align.CENTER, Align.MIN))


def y_washer(od, id_, start, thickness, x, z):
    return y_cyl(od, start, thickness, x, z).cut(y_cyl(id_, start-.1, thickness+.2, x, z))


def y_nut(af, start, thickness, x, z):
    return Pos(x, start, z)*Rot(-90, 0, 0)*extrude(RegularPolygon(af/sqrt(3), 6), amount=thickness)


def x_cyl(d, start, length, y, z):
    return Pos(start, y, z)*Rot(0, 90, 0)*Cylinder(d/2, length, align=(Align.CENTER, Align.CENTER, Align.MIN))


def x_washer(od, id_, start, thickness, y, z):
    return x_cyl(od, start, thickness, y, z).cut(x_cyl(id_, start-.1, thickness+.2, y, z))


def x_nut(af, start, thickness, y, z):
    return Pos(start, y, z)*Rot(0, 90, 0)*extrude(RegularPolygon(af/sqrt(3), 6), amount=thickness)


def hardware(pose, slot):
    result = []
    for x in p.SWAP_X:
        result.extend([
            (f'M4x12_shank_{x}', y_cyl(4, -17, 12, x, p.DOCK_CENTER_Z)),
            (f'M4_head_{x}', y_cyl(7, -21, 4, x, p.DOCK_CENTER_Z)),
            (f'M4_washer_{x}', y_washer(9, 4.5, -17, 1, x, p.DOCK_CENTER_Z)),
            (f'M4_nut_{x}', y_nut(7, -10, 3.2, x, p.DOCK_CENTER_Z)),
        ])
    x, y, z = p.PIVOT_X, p.PIVOT_Y, p.PIVOT_Z
    result.extend([
        ('M5x35_shank', x_cyl(5, x-13, 35, y, z)),
        ('M5_head', x_cyl(8.5, x-18, 5, y, z)),
        ('M5_head_washer', x_washer(10, 5.5, x-13, 1, y, z)),
        ('M5_nut_washer', x_washer(10, 5.5, x+12, 1, y, z)),
        ('M5_nyloc_envelope', x_nut(8, x+13, 5, y, z)),
        ('M5_inside_shim_left', x_washer(10, 5.5, x-7.9, .5, y, z)),
        ('M5_inside_shim_right', x_washer(10, 5.5, x+7.4, .5, y, z)),
    ])
    local_offset = Pos(0, slot, 0)
    washer = z_cyl(12, -7, 1).cut(z_cyl(6.6, -7.1, 1.2))
    result.extend([
        ('quarter20_shank10mm_underhead', pose*local_offset*z_cyl(6.35, -7, 10)),
        ('quarter20_12mm_OD_head', pose*local_offset*z_cyl(12, -11, 4)),
        ('quarter20_12mm_OD_washer', pose*local_offset*washer),
    ])
    return result


def tools(pose, slot):
    result = [('tripod_screw_axial_12mm_tool_corridor', pose*Pos(0, slot, 0)*z_cyl(12, -45, 34)),
              ('M5_head_axial_8mm_tool_corridor', x_cyl(8, p.PIVOT_X-45, 27, p.PIVOT_Y, p.PIVOT_Z))]
    for x in p.SWAP_X:
        result.append((f'M4_axial_8mm_tool_corridor_{x}', y_cyl(8, -50, 29, x, p.DOCK_CENTER_Z)))
    return result


def bore_axes(shape):
    result = []
    for face in shape.faces():
        if face.geom_type == GeomType.CYLINDER and abs(getattr(face, 'radius', 0)-p.PIVOT_BORE/2) < 1e-6:
            axis = face.axis_of_rotation
            result.append({'axis_point_mm': vec(axis.position), 'axis_direction': vec(axis.direction)})
    return result


def matching_bounds(a, b):
    aa, bb = a.bounding_box(), b.bounding_box()
    return max(abs(x-y) for av, bv in ((aa.min, bb.min), (aa.max, bb.max)) for x, y in zip(av, bv))


def coaxial_bores(axes):
    return bool(axes) and all(
        abs(a['axis_point_mm'][1]-p.PIVOT_Y) < 1e-5
        and abs(a['axis_point_mm'][2]-p.PIVOT_Z) < 1e-5
        and abs(abs(a['axis_direction'][0])-1) < 1e-6 for a in axes)


def main():
    clip, arm, local = p.make_clip(), p.make_arm_installed(), p.make_platform_local()
    camera = p.camera_envelope_local()
    part_checks = {'clip': stats(clip), 'arm_installed': stats(arm), 'platform_local': stats(local),
                   'arm_print': stats(p.make_arm()), 'platform_print': stats(p.make_platform())}
    dimensions = {
        'clip_contact': gap_between_two(clip, (-100, 16.5, 6), (100, 16.5, 6), 0),
        'clip_hard_cavity': gap_between_two(clip, (-100, 10, 6), (100, 10, 6), 0),
        'slot_width': gap_between_two(local, (-40, 0, -3), (40, 0, -3), 0),
        'slot_overall_length': gap_between_two(local, (0, -30, -3), (0, 30, -3), 1),
        'arm_bore_axes': bore_axes(arm), 'platform_bore_axes_local': bore_axes(local),
        'fork_inner_gap': gap_between_two(arm,
            (p.PIVOT_X-20, p.PIVOT_Y+5, p.PIVOT_Z+5),
            (p.PIVOT_X+20, p.PIVOT_Y+5, p.PIVOT_Z+5), 0),
        'lug_width_intervals': intervals(local,
            (p.LOCAL_PIVOT[0]+5, -20, p.LOCAL_PIVOT[2]+5),
            (p.LOCAL_PIVOT[0]+5, 20, p.LOCAL_PIVOT[2]+5), 1),
        'platform_thickness_intervals': intervals(local, (10, 10, -8), (10, 10, 2), 2),
    }
    assembly = p.make_assembly(include_camera=True)
    assembled = {s.label: s for s in assembly.children}
    assembly_alignment = {
        'clip_bound_delta_mm': matching_bounds(assembled['50mm_rail_clip_fixed_root'], clip),
        'arm_bound_delta_mm': matching_bounds(assembled['removable_75mm_arm'], arm),
        'platform_bound_delta_mm': matching_bounds(assembled['adjustable_tripod_platform'], p.platform_installed_pose()*local),
        'camera_bound_delta_mm': matching_bounds(assembled['unmeasured_webcam_for_orientation_only'], p.platform_installed_pose()*camera),
    }
    poses = []
    for angle, slot in itertools.product((0, 30, 45, 60), (-5.7, 0, 5.7)):
        pose = p.platform_installed_pose(angle)
        plate = pose*local
        cam = pose*Pos(0, slot, 0)*camera
        printed = [('clip', clip), ('arm', arm), ('platform', plate)]
        pivot = point(pose, p.LOCAL_PIVOT)
        socket = point(pose, (0, slot, 0))
        expected_pivot = Vector(p.PIVOT_X, p.PIVOT_Y, p.PIVOT_Z)
        view = []
        origin = point(pose, (18, slot, 43))
        for h, v in itertools.product((-25, 0, 25), (-25, 0, 25)):
            d = direction(pose, (1, tan(radians(h)), tan(radians(v))))
            ray = Edge.make_line(origin+d*.1, origin+d*500)
            hits = []
            for name, shape in printed:
                length = sum(e.length for s in seq(shape.intersect(ray)) for e in s.edges())
                if length > 1e-5:
                    hits.append({'part': name, 'intersection_length_mm': length})
            view.append({'horizontal_sample_deg': h, 'vertical_sample_deg': v, 'hits': hits})
        row = {'pitch_deg': angle, 'slot_offset_mm': slot,
               'pivot_world_mm': vec(pivot), 'pivot_error_mm': (pivot-expected_pivot).length,
               'socket_world_mm': vec(socket), 'socket_outreach_past_long_plate_end_mm': socket.X-p.LONG_EDGE_X,
               'unmeasured_camera_min_x_mm': cam.bounding_box().min.X,
               'unmeasured_camera_clearance_past_plate_end_mm': cam.bounding_box().min.X-p.LONG_EDGE_X,
               'optical_unit_vector': vec(direction(pose, (1, 0, 0))), 'lens_world_mm': vec(origin),
               'printed_part_intersections': intersections(printed, [], True),
               'unmeasured_camera_intersections': intersections([('UNMEASURED_camera', cam)], printed),
               'nominal_hardware_intersections': intersections(hardware(pose, slot), printed),
               'nominal_tool_corridor_intersections': intersections(tools(pose, slot), printed),
               'sampled_optical_rays': view,
               'platform_bore_axes_world': bore_axes(plate)}
        poses.append(row)
        print(json.dumps({'angle': angle, 'slot': slot, 'printed_hits': row['printed_part_intersections'],
                          'camera_hits': row['unmeasured_camera_intersections'],
                          'hardware_hits': row['nominal_hardware_intersections'],
                          'tool_hits': row['nominal_tool_corridor_intersections'],
                          'ray_hits': sum(len(r['hits']) for r in view)}), flush=True)
    stable = all(hashlib.sha256(path.read_bytes()).hexdigest() == HASHES[path.name] for path in SOURCES)
    checks = {
        'all_printed_valid_closed_single_positive_solids': all(s['valid'] and s['solids'] == 1 and s['all_positive'] and s['all_shells_closed'] for s in part_checks.values()),
        '50mm_contact_opening': abs(dimensions['clip_contact']['clear_gap_mm']-50) < 1e-5,
        '50p4mm_hard_cavity': abs(dimensions['clip_hard_cavity']['clear_gap_mm']-50.4) < 1e-5,
        '6p6_by18mm_slot': abs(dimensions['slot_width']['clear_gap_mm']-6.6) < 1e-5 and abs(dimensions['slot_overall_length']['clear_gap_mm']-18) < 1e-5,
        '16mm_fork_gap': abs(dimensions['fork_inner_gap']['clear_gap_mm']-16) < 1e-5,
        '14p8mm_lug_width': len(dimensions['lug_width_intervals']) == 1 and abs(dimensions['lug_width_intervals'][0][1]-dimensions['lug_width_intervals'][0][0]-14.8) < 1e-5,
        '6mm_platform_thickness': len(dimensions['platform_thickness_intervals']) == 1 and abs(dimensions['platform_thickness_intervals'][0][1]-dimensions['platform_thickness_intervals'][0][0]-6) < 1e-5,
        'actual_pivot_bores_coaxial': coaxial_bores(dimensions['arm_bore_axes']) and all(coaxial_bores(row['platform_bore_axes_world']) for row in poses),
        'assembly_relationships_match_expected_source_frames': all(v < 1e-5 for v in assembly_alignment.values()),
        'print_bottoms_z0': all(abs(part_checks[n]['bbox_min_mm'][2]) < 1e-5 for n in ('arm_print', 'platform_print', 'clip')),
        'no_printed_collisions_at_sampled_poses': all(not row['printed_part_intersections'] for row in poses),
        'no_nominal_hardware_collisions': all(not row['nominal_hardware_intersections'] for row in poses),
        'nominal_service_tool_corridors_clear': all(
            not [hit for hit in row['nominal_tool_corridor_intersections']
                 if row['pitch_deg'] == 0 or not hit['a'].startswith('tripod_screw')]
            for row in poses),
        'fixed_pitch_pivot': all(row['pivot_error_mm'] < 1e-6 for row in poses),
        'socket_75mm_beyond_long_X_plate_end_plusminus_slot': all(abs(row['socket_outreach_past_long_plate_end_mm']-(75-row['slot_offset_mm'])) < 1e-6 for row in poses),
        'camera_looks_perpendicular_to_long_X_axis': all(abs(row['optical_unit_vector'][0]) < 1e-6 for row in poses),
        'camera_aims_in_positive_Y_and_down': all(row['optical_unit_vector'][1] > 0 and row['optical_unit_vector'][2] <= 1e-6 for row in poses),
        'entire_unmeasured_camera_beyond_plate_end': all(row['unmeasured_camera_clearance_past_plate_end_mm'] > 0 for row in poses),
        'no_sampled_view_ray_intersections': all(not ray['hits'] for row in poses for ray in row['sampled_optical_rays']),
        'sources_unchanged': stable,
    }
    report = {'created_at_utc': datetime.now(timezone.utc).isoformat(),
              'scope': 'Side mount past the 110mm plate long X axis; static source BRep sections, twelve poses, 9 arbitrary sampled rays per pose, nominal fastener and axial tool envelopes. No physical simulation, FEA, print, load, real field-of-view or socket-depth validation.',
              'source_sha256': HASHES, 'sources_unchanged': stable,
              'part_checks': part_checks, 'dimensions': dimensions, 'assembly_frame_alignment': assembly_alignment, 'static_poses': poses,
              'checks': checks, 'geometry_checks_passed': all(checks.values()),
              'unmeasured_camera_proxy_clear_at_samples': all(not row['unmeasured_camera_intersections'] for row in poses),
              'hardware_assumptions': {'root': '2xM4x12,1mm OD9 washers,7mmAFx3.2 nuts; underheadY−17 tipY−5',
                'pivot': 'X-directed M5x35,1mm outsideOD10 washers,8mmAFx5nyloc;0.5mm inner shims each side leave0.2mm axial clearance',
                'camera': '1/4-20x10mm underhead plus1mm OD12washer gives3mm nominal engagement through6mm platform; socket depth unknown; headOD<=12mm',
                'tools': 'Only straight axial cylindrical tool corridors, not full hand/wrench swing clearance; tripod driver required clear at0degree service pose only'},
              'service': {'camera_driver_service_pitch_deg': 0,
                'preferred_order': 'Attach camera to detached platform, then install M5 pivot pin, then aim camera.',
                'in_place_service': 'Return to0degree pitch to insert an axial camera-screw driver. At steeper viewing angles the lower fork/pedestal can block this driver corridor; report records those hits separately.',
                'repair_notes': 'Camera moved beyond the +X end of the long 110mm back plate; world yaw90 makes its optical axis perpendicular to X, toward +Y/down. The M5 pivot and all nominal hinge hardware now run along X. Source arm uses two diagonal lower beams; the platform print geometry is unchanged.'},
              'limitations': ['Camera dimensions and socket location are unmeasured proxy assumptions, reported separately.',
                'Camera/head hinge and full real lens field of view are not verified.', 'Purchased hardware tolerances, clamping friction, track retention and printed strength remain unverified.',
                'Socket depth must be measured; camera screw must not bottom out.']}
    target = BASE/'reports'/'nexigo-geometry.json'
    target.parent.mkdir(exist_ok=True)
    target.write_text(json.dumps(report, indent=2)+'\n', encoding='utf-8')
    print(json.dumps({'report': str(target), 'passed': report['geometry_checks_passed'], 'checks': checks}), flush=True)
    if not report['geometry_checks_passed']:
        raise SystemExit(1)


if __name__ == '__main__':
    main()
