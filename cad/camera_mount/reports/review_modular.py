"""Source-level static BRep fit checks; writes modular-fit.json only."""
import sys
import json
import hashlib
import itertools
import datetime
from pathlib import Path

CAD = Path(__file__).resolve().parents[1]
SOURCES = [CAD / name for name in ('pod_parts.py', 'modular_parts.py')]
HASHES = {str(path): hashlib.sha256(path.read_bytes()).hexdigest() for path in SOURCES}
sys.path.insert(0, str(CAD))
import modular_parts as m
import pod_parts as p
from build123d import Pos, Cylinder, RegularPolygon, extrude, Align, GeomType


def vec(value):
    return [float(x) for x in value]


def stats(shape):
    bbox = shape.bounding_box()
    return {'valid': shape.is_valid, 'solids': len(shape.solids()),
            'volume_mm3': shape.volume, 'bbox_min_mm': vec(bbox.min),
            'bbox_max_mm': vec(bbox.max), 'bbox_size_mm': vec(bbox.size)}


def leaves(node):
    return ([leaf for child in node.children for leaf in leaves(child)] if node.children
            else [node.located(node.global_location)])


def overlap(first, second):
    result = first.intersect(second)
    shapes = list(result) if isinstance(result, list) else ([result] if result else [])
    return sum(shape.volume for shape in shapes)


def cylinder_axes(shape):
    result = []
    for face in shape.faces():
        if face.geom_type != GeomType.CYLINDER:
            continue
        radius, axis = getattr(face, 'radius', None), getattr(face, 'axis_of_rotation', None)
        if radius is not None and axis is not None:
            result.append({'radius_mm': radius, 'axis_point_mm': vec(axis.position),
                           'axis_direction': vec(axis.direction)})
    return result


receiver = m.make_clip_receiver()
adapter = m.make_housing_adapter()
nut_shape = extrude(RegularPolygon(7.0 / 3**0.5, 6), amount=3.2)
samples = []
for sign in (-1, 1):
    for distance in (60, 58, 56, 55, 54, 53, 52, 51, 50, 49.5, 49):
        x = sign * distance
        nut = Pos(x, 0, 1.65) * nut_shape
        samples.append({'nut_center_x_mm': x, 'nut_bottom_z_mm': 1.65,
                        'intersection_mm3': overlap(receiver, nut),
                        'minimum_distance_mm': receiver.distance_to(nut)})

assembly = m.make_modular_bay()
parts = leaves(assembly)
by_name = {part.label: part for part in parts}
intersections = []
for first, second in itertools.combinations(parts, 2):
    a, b = first.bounding_box(), second.bounding_box()
    amin, amax, bmin, bmax = vec(a.min), vec(a.max), vec(b.min), vec(b.max)
    if any(amax[k] < bmin[k] - 1e-7 or bmax[k] < amin[k] - 1e-7 for k in range(3)):
        continue
    volume = overlap(first, second)
    if volume > 1e-5:
        intentional = {first.label, second.label} == {
            'assumed_pi_component_keepout', 'assumed_gpio_header_keepout'}
        intersections.append({'a': first.label, 'b': second.label,
                              'volume_mm3': volume,
                              'intentional_keepout_overlap': intentional})

# Abstract fastener envelopes are geometric checks, not purchased-part models.
hardware = []
for x, y in p.HINGE_HOLES:
    hardware.extend([
        (f'housing_m3_button_head_{x}_{y}', Pos(x,y,7.35)*Cylinder(2.85,1.65,align=(Align.CENTER,Align.CENTER,Align.MIN))),
        (f'housing_m3x8_shank_{x}_{y}', Pos(x,y,9)*Cylinder(1.5,8,align=(Align.CENTER,Align.CENTER,Align.MIN))),
        (f'receiver_m3_button_head_{x}_{y}', Pos(x,y,5)*Cylinder(2.85,1.65,align=(Align.CENTER,Align.CENTER,Align.MIN)))])
hardware_checks = []
for name, shape in hardware:
    for part in parts:
        volume = overlap(shape, part)
        if volume > 1e-5:
            hardware_checks.append({'hardware': name, 'part': part.label, 'intersection_mm3': volume})

unexpected = [item for item in intersections if not item['intentional_keepout_overlap']]
stable = all(hashlib.sha256(path.read_bytes()).hexdigest() == HASHES[str(path)] for path in SOURCES)
report = {
    'generated_at_utc': datetime.datetime.now(datetime.timezone.utc).isoformat(),
    'sources_sha256': HASHES, 'sources_unchanged_during_review': stable,
    'scope': 'Static source-level BRep checks only. No physical motion, dynamic simulation, FEA, print-fit or purchased hardware validation.',
    'parts': {'receiver': stats(receiver), 'housing_adapter': stats(adapter)},
    'assembly': stats(assembly), 'leaf_count': len(parts),
    'leaf_stats': {shape.label: stats(shape) for shape in parts},
    'pairwise_intersections': intersections, 'unexpected_intersections': unexpected,
    'm4_nut_sample_specification': {'across_flats_mm': 7.0, 'height_mm': 3.2,
                                    'orientation': 'hex vertices along X, flats parallel X',
                                    'bottom_z_mm': 1.65, 'nominal_side_clearance_mm': .15,
                                    'nominal_vertical_clearance_each_side_mm': .15},
    'm4_side_loading_static_samples': samples,
    'nut_static_samples_passed': all(item['intersection_mm3'] < 1e-5 for item in samples),
    'interface_dimensions_mm': {'adapter_width': m.DOCK_W, 'adapter_height': m.DOCK_H,
                                 'adapter_thickness': m.ADAPTER_T, 'receiver_thickness': m.RECEIVER_T,
                                 'm4_axes_x': list(m.SWAP_X), 'm4_axes_y': 0,
                                 'housing_m3_pitch': [30,30],
                                 'key_side_clearance': m.KEY_CLEARANCE,
                                 'key_bottom_clearance': m.POCKET_D-m.KEY_D},
    'measured_cylindrical_faces': {name: cylinder_axes(by_name[name])
                                  for name in ('clip_receiver','housing_adapter','electronics_base')},
    'abstract_fastener_envelope_intersections': hardware_checks,
    'fastener_stack_review': {
        'housing_m3': 'With no washers, M3x8 underhead at worldZ9 endsZ17. A 2.4mm nut atop floorZ14 endsZ16.4; PCBundersideZ19 leaves2mm to bolt tip. Modeled1.65mm-high button heads fit2mm recesses.',
        'receiver_m3': 'Future clamp attachment at these same4axes needs heads<=2mm including washers; two opposed3mm socket-cap heads would overlap inside mating interface.',
        'm4_swap': 'Adapter outer underhead planeZ11, receiver rearZ0. UnwasheredM4x10 endsZ1; nut seated at pocketroofZ5 with3.2mm height endsZ1.8, giving0.8mm nominal bolt projection past nut and1mm before rear plane. M4x12 would protrude1mm behind receiver without washers.',
        'm4_head_access': 'M4axesX+/-49 lie5mm outside housingX+/-44. OD7.6mm head leaves1.2mm nominal side clearance; a long driver bit may be needed alongside housing.',
        'limitations': 'Nut tolerance/chamfers, purchased head dimensions, washer choices, actual PCBunderside components and plastic preload/creep unverified.'},
    'findings': [{'status':'review','item':'Side-loading nut retention',
                  'detail':'Nuts can also leave through side channels before screw engagement. Source correctly calls for temporary retention during first screw insertion.'},
                 {'status':'review','item':'Fastener specification is fit-critical',
                  'detail':'Specify button/low-profileM3heads; standard washers do not automatically fit6.5mm counterbores. Do not substitute longerM3screws near PCB.'}],
    'geometry_review_passed': stable and not unexpected and not hardware_checks
        and all(shape.is_valid and len(shape.solids()) == 1 for shape in parts)
        and all(item['intersection_mm3'] < 1e-5 for item in samples),
    'unverified': ['Actual clip/track geometry and clamp interface',
                   'Fit of real nuts in FDM channels and layer/bridge quality',
                   'Nut rotational retention under tightening and durability',
                   'Full fastener/nut/washer geometries and electronics underside components']}
destination = CAD / 'reports/modular-fit.json'
destination.write_text(json.dumps(report, indent=2)+'\n')
print('REPORT', destination)
print('PASS', report['geometry_review_passed'], 'STABLE', stable)
print('NUT_MAX_INTERSECTION', max(item['intersection_mm3'] for item in samples))
print('ASSEMBLY_INTERSECTIONS', json.dumps(intersections))
print('HARDWARE_INTERSECTIONS', json.dumps(hardware_checks))
