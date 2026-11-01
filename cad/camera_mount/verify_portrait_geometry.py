"""Read-only BRep, hardware, camera-roll and saved export checks for portrait carrier."""
from datetime import datetime, timezone
import hashlib
import itertools
import json
from pathlib import Path

from build123d import Edge, Location, Pos, Vector, import_step
import trimesh
import nexigo_parts as old
import portrait_parts as p
from verify_nexigo_geometry import (stats, overlap, intersections, intervals,
    gap_between_two, direction, point, bore_axes, coaxial_bores, hardware,
    z_cyl, x_cyl, y_washer, y_nut, matching_bounds)

HERE = Path(__file__).resolve().parent


def main():
    local, printed = p.make_portrait_platform_local(), p.make_portrait_platform()
    clip, arm = old.make_clip(), old.make_arm_installed()
    old_lug = old.make_platform_local()
    # Compare the functional bearing crown/neck below the legacy tie relief.
    lug_region = old.box(22, 16, 21, -18, 0, -28.01)
    a, b = local.intersect(lug_region), old_lug.intersect(lug_region)
    lug_delta = overlap(a, a)-overlap(a, b)+overlap(b, b)-overlap(b, a)
    dimensions = {
        'slot_width': gap_between_two(local, (-12, -22, 0), (12, -22, 0), 0),
        'slot_length': gap_between_two(local, (0, -22, -16), (0, -22, 16), 2),
        'camera_seat_thickness': intervals(local, (10, -30, 10), (10, -10, 10), 1),
        'm5_full_axis_material_intervals': intervals(local, (-18, -50, -18), (-18, 50, -18), 1),
        'm5_clearance_cylinder_intersection_mm3': overlap(
            local, old.y_cylinder(old.PIVOT_BORE/2-.05, 100, -18, 0, -18)),
        'm5_lug_wall_outside_bore': intervals(local, (-15.2, -7.4, -18), (-15.2, 7.4, -18), 1),
        'unchanged_lug_difference_mm3': lug_delta,
        'print_bbox_mm': list(printed.bounding_box().size),
        'print_min_z_mm': printed.bounding_box().min.Z,
    }
    checks = {
        'closed_positive_one_piece': all((stats(local)['valid'], stats(local)['all_shells_closed'],
                                         stats(local)['all_positive'], stats(local)['solids'] == 1)),
        'same_m5_bearing_crown_and_lower_neck': abs(lug_delta) < 1e-5,
        'slot_6p6_by_18': abs(dimensions['slot_width']['clear_gap_mm']-6.6) < 1e-6
                           and abs(dimensions['slot_length']['clear_gap_mm']-18) < 1e-6,
        'camera_seat_6mm': any(abs(b-a-6) < 1e-5 for a,b in dimensions['camera_seat_thickness']),
        'm5_full_length_through_passage': not dimensions['m5_full_axis_material_intervals']
            and dimensions['m5_clearance_cylinder_intersection_mm3'] < 1e-7,
        'm5_rounded_lug_still_has_bearing_wall': any(abs(b-a-14.8) < 1e-5
            for a,b in dimensions['m5_lug_wall_outside_bore']),
        'on_print_bed': abs(printed.bounding_box().min.Z) < 1e-6,
    }
    poses = []
    for pitch, slot in itertools.product((0, 30, 45, 60), (-5.7, 0, 5.7)):
        installed = old.platform_installed_pose(pitch)
        carrier = installed*local
        camera_pose = installed*p.socket_local_pose()*Pos(0, slot, 0)
        camera = camera_pose*old.camera_envelope_local()
        named = [('clip', clip), ('arm', arm), ('portrait_carrier', carrier)]
        standard = [(name, shape) for name,shape in hardware(installed,0)
                    if not name.startswith('quarter20')]
        washer = z_cyl(12, -7, 1).cut(z_cyl(6.6, -7.1, 1.2))
        camera_fastener = [('camera_shank', camera_pose*z_cyl(6.35,-7,10)),
                          ('camera_head', camera_pose*z_cyl(12,-11,4)),
                          ('camera_washer', camera_pose*washer)]
        driver = camera_pose*z_cyl(12,-45,34)
        optic = direction(camera_pose,(1,0,0))
        long_axis = direction(camera_pose,(0,1,0))
        socket = point(camera_pose,(0,0,0))
        row = {
            'pitch_deg': pitch, 'slot_offset_mm': slot,
            'socket_outreach_mm': socket.X-old.LONG_EDGE_X,
            'optical_axis': list(optic), 'camera_long_axis': list(long_axis),
            'printed_intersections': intersections(named,[],True),
            'unmeasured_camera_intersections': intersections([('camera',camera)],named),
            'nominal_hardware_intersections': intersections(standard+camera_fastener,named),
            'tripod_driver_intersections': intersections([('12mm_driver',driver)],named),
            'coaxial_m5': coaxial_bores(bore_axes(carrier)),
            'pivot_error_mm': (point(installed,old.LOCAL_PIVOT)-Vector(old.PIVOT_X,old.PIVOT_Y,old.PIVOT_Z)).length,
        }
        row['ok'] = (not any(row[key] for key in ('printed_intersections',
            'unmeasured_camera_intersections','nominal_hardware_intersections','tripod_driver_intersections'))
            and row['coaxial_m5'] and row['pivot_error_mm'] < 1e-6
            and abs(optic.X) < 1e-6 and abs(long_axis.X) < 1e-6
            and abs(optic.dot(long_axis)) < 1e-6
            and abs(row['socket_outreach_mm']-100) < 1e-6)
        poses.append(row)
    exports = []
    for name, source in [('portrait_platform',printed),('portrait_assembly',p.make_portrait_assembly()),
                         ('portrait_camera_review',p.make_portrait_assembly(include_camera=True))]:
        saved = import_step(str(HERE/(name+'.step')))
        row = {'name':name, 'bounds_delta_mm':matching_bounds(source,saved),
               'source':stats(source),'saved':stats(saved)}
        row['ok'] = (source.is_valid and saved.is_valid and row['bounds_delta_mm'] < 1e-5
                     and len(source.solids()) == len(saved.solids()) and stats(saved)['all_shells_closed'])
        exports.append(row)
    mesh = trimesh.load(str(HERE/'portrait_platform.stl'),force='mesh')
    mesh_delta = max(abs(a-b) for aa,bb in zip(mesh.bounds,[list(printed.bounding_box().min),list(printed.bounding_box().max)])
                     for a,b in zip(aa,bb))
    checks['stl_valid_and_matches'] = bool(mesh.is_watertight and mesh.is_winding_consistent
        and mesh.volume > 0 and mesh_delta < .04 and len(mesh.split()) == 1)
    checks['all_12_poses_pass'] = all(row['ok'] for row in poses)
    checks['all_exports_match'] = all(row['ok'] for row in exports)
    report = {'checked_at_utc':datetime.now(timezone.utc).isoformat(),
              'scope':'Static CAD and nominal hardware only; camera envelope unmeasured; no physical load test.',
              'source_sha256':hashlib.sha256((HERE/'portrait_parts.py').read_bytes()).hexdigest(),
              'stl_sha256':hashlib.sha256((HERE/'portrait_platform.stl').read_bytes()).hexdigest(),
              'dimensions':dimensions,'poses':poses,'exports':exports,'checks':checks,'ok':all(checks.values())}
    path = HERE/'reports'/'portrait-geometry.json'
    path.write_text(json.dumps(report,indent=2)+'\n')
    print(json.dumps({'ok':report['ok'],'checks':checks,'report':str(path),
                      'failing_poses':[row for row in poses if not row['ok']]}))
    assert report['ok']


if __name__ == '__main__':
    main()
