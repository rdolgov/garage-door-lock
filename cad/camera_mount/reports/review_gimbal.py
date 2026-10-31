"""Read-only BRep fit review at discrete static poses; writes JSON only."""
import sys
import json
import hashlib
import datetime
import itertools
from pathlib import Path

CAD = Path(__file__).resolve().parents[1]
SOURCES = [CAD / name for name in ('pod_parts.py', 'track_parts.py', 'camera_assemblies.py')]
HASHES = {str(path): hashlib.sha256(path.read_bytes()).hexdigest() for path in SOURCES}
sys.path.insert(0, str(CAD))
import camera_assemblies as c
import pod_parts as p
from build123d import Location, GeomType


def vec(value):
    return [float(x) for x in value]


def stats(shape):
    bbox = shape.bounding_box()
    return {'valid': shape.is_valid, 'solids': len(shape.solids()),
            'volume_mm3': shape.volume, 'bbox_min_mm': vec(bbox.min),
            'bbox_max_mm': vec(bbox.max), 'bbox_size_mm': vec(bbox.size)}


def leaves(node):
    if node.children:
        return [leaf for child in node.children for leaf in leaves(child)]
    return [node.located(node.global_location)]


def overlap(first, second):
    result = first.intersect(second)
    shapes = list(result) if isinstance(result, list) else ([result] if result else [])
    return sum(shape.volume for shape in shapes)


def point(shape, value):
    return (shape.location * Location(value)).position


def direction(shape, value):
    return (point(shape, value) - point(shape, (0, 0, 0))).normalized()


def cylinder_axes(shape):
    result = []
    for face in shape.faces():
        if face.geom_type != GeomType.CYLINDER:
            continue
        radius = getattr(face, 'radius', None)
        axis = getattr(face, 'axis_of_rotation', None)
        if radius is not None and axis is not None:
            result.append({'radius_mm': radius, 'axis_point_mm': vec(axis.position),
                           'axis_direction': vec(axis.direction)})
    return result


INTENTIONAL_KEEP_OUT_PAIR = {'assumed_pi_component_keepout', 'assumed_gpio_header_keepout'}


poses = []
for yaw, pitch in itertools.product((-20, 0, 20), (-15, 0, 15)):
    assembly = c.make_track_mount(yaw % 360, pitch, True, True)
    solids = leaves(assembly)
    by_name = {shape.label: shape for shape in solids}
    intersections = []
    for first, second in itertools.combinations(solids, 2):
        a, b = first.bounding_box(), second.bounding_box()
        amin, amax, bmin, bmax = vec(a.min), vec(a.max), vec(b.min), vec(b.max)
        if any(amax[k] < bmin[k] - 1e-7 or bmax[k] < amin[k] - 1e-7 for k in range(3)):
            continue
        volume = overlap(first, second)
        if volume > 1e-5:
            intentional = {first.label, second.label} == INTENTIONAL_KEEP_OUT_PAIR
            intersections.append({'a': first.label, 'b': second.label, 'volume_mm3': volume,
                                  'intentional_reference_keepout_overlap': intentional})
    fork = by_name['yaw_fork']
    hinge = by_name['rear_pitch_hinge']
    fork_axis = point(fork, (0, 0, p.FORK_PIVOT_Z))
    hinge_axis = point(hinge, (0, 0, p.HINGE_PIVOT_Z))
    axis_direction = direction(fork, (1, 0, 0))
    delta = hinge_axis - fork_axis
    perpendicular = delta - axis_direction * delta.dot(axis_direction)
    item = {'yaw_deg': yaw, 'native_yaw_argument_deg': yaw % 360, 'pitch_deg': pitch,
            'leaf_count': len(solids),
            'all_leaf_solids_valid': all(s.is_valid and len(s.solids()) == 1 for s in solids),
            'assembly': stats(assembly),
            'fork_pitch_axis_point_world_mm': vec(fork_axis),
            'hinge_pitch_axis_point_world_mm': vec(hinge_axis),
            'pitch_axis_perpendicular_offset_mm': perpendicular.length,
            'pitch_axis_direction_dot': axis_direction.dot(direction(hinge, (1, 0, 0))),
            'camera_forward_world_unit': vec(direction(by_name['pod_base'], (0, 0, 1))),
            'arm_fork_min_distance_mm': by_name['pan_arm'].distance_to(fork),
            'fork_hinge_min_distance_mm': fork.distance_to(hinge),
            'intersections_above_0p00001_mm3': intersections}
    if yaw == 0 and pitch == 0:
        item['leaf_stats'] = {shape.label: stats(shape) for shape in solids}
        item['measured_cylindrical_faces'] = {
            name: cylinder_axes(by_name[name]) for name in (
                'front_track_jaw', 'pan_arm', 'yaw_fork', 'rear_pitch_hinge')}
        item['reference_contact_distances_mm'] = {
            'front_jaw_to_front_padding': by_name['front_track_jaw'].distance_to(by_name['contact_padding_0']),
            'rear_jaw_to_rear_padding': by_name['rear_track_jaw'].distance_to(by_name['contact_padding_rear3']),
            'steel_to_front_padding': by_name['illustrative_flat_lip_not_measured_track'].distance_to(by_name['contact_padding_0']),
            'steel_to_rear_padding': by_name['illustrative_flat_lip_not_measured_track'].distance_to(by_name['contact_padding_rear3'])}
    poses.append(item)
    print('POSE', yaw, pitch, 'collisions', len(intersections),
          'axis-offset', round(perpendicular.length, 9), flush=True)

nominal = next(item for item in poses if item['yaw_deg'] == item['pitch_deg'] == 0)
unexpected = [
    {'yaw_deg': item['yaw_deg'], 'pitch_deg': item['pitch_deg'], **intersection}
    for item in poses for intersection in item['intersections_above_0p00001_mm3']
    if not intersection['intentional_reference_keepout_overlap']]
report = {
    'generated_at_utc': datetime.datetime.now(datetime.timezone.utc).isoformat(),
    'sources_sha256': HASHES,
    'sources_unchanged_during_review': all(hashlib.sha256(path.read_bytes()).hexdigest() == HASHES[str(path)] for path in SOURCES),
    'scope': 'Read-only BRep geometry at nine discrete static poses; no dynamic simulation, physical motion, CAD edits, STEP exports, structural or FDM validation.',
    'pose_parameters': {'yaw_deg': [-20, 0, 20], 'pitch_deg': [-15, 0, 15],
                        'negative_yaw': '-20 sampled with geometrically equivalent 340deg native joint argument'},
    'part_dimensions_mm': {'yaw_pad_radius': 18, 'yaw_bore_diameter': 5.5,
                           'pitch_bore_diameter': 5.5, 'yaw_gap': c.YAW_GAP,
                           'fork_gap': p.FORK_GAP, 'hinge_width': p.HINGE_WIDTH,
                           'hinge_side_gap': (p.FORK_GAP-p.HINGE_WIDTH)/2,
                           'hinge_pivot_from_foot': p.HINGE_PIVOT_Z},
    'nominal': nominal, 'static_poses': poses,
    'unexpected_intersections': unexpected,
    'geometry_review_passed': not unexpected and all(item['all_leaf_solids_valid'] for item in poses),
    'reference_only_geometry': ['illustrative_flat_lip_not_measured_track',
                               'contact_padding_0', 'contact_padding_rear3',
                               'reference_zero2w_pcb_envelope', 'reference_imx500_camera_envelope',
                               'assumed_pi_component_keepout', 'assumed_gpio_header_keepout'],
    'findings': [
        {'item': 'Updated arm rib symmetry', 'status': 'resolved',
         'detail': 'both=True puts ribs at x[-14,-10] and [10,14], below yaw plate.'},
        {'item': 'Pitch axis assembly placement', 'status': 'resolved',
         'detail': 'Fixed datum includes fork.location. See measured axis offsets for all poses.'},
        {'item': 'Reference flange', 'status': 'unmeasured',
         'detail': '24mm-wide bite envelope and nominal padding only; actual 32mm lip profile and behind-lip/roller clearance absent.'}],
    'unverified': ['Bolt/nut/washer/tool and ribbon/USB/power cable envelopes',
                   'Actual steel thickness, full 32mm lip and nearby track/roller/wall geometry',
                   'Tightened shim/washer stack, fit after FDM, preload and creep',
                   'Clearance between sampled static poses']}
destination = CAD / 'reports/gimbal-fit.json'
destination.write_text(json.dumps(report, indent=2) + '\n')
print('REPORT', destination)
print('NOMINAL_INTERSECTIONS', json.dumps(nominal['intersections_above_0p00001_mm3']))
print('STABLE', report['sources_unchanged_during_review'])
