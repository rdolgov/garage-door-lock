"""Read-only static source BRep / abstract hardware-envelope review.

Run from the project root with its .venv Python. Writes a JSON report only.
Fastener shapes below are conservative nominal envelopes, not vendor CAD.
"""
import datetime
import hashlib
import itertools
import json
import math
from pathlib import Path
from OCP.BRepCheck import BRepCheck_Shell, BRepCheck_NoError
from build123d import (Align, Cylinder, Edge, GeomType, Location, Pos,
                      RegularPolygon, Rot, Vector, extrude)
import offset_parts as p

BASE = Path(__file__).resolve().parent
SOURCES = [BASE / name for name in ('offset_parts.py','pod_parts.py',
                                   'modular_parts.py','pushon_parts.py')]
HASHES = {str(path):hashlib.sha256(path.read_bytes()).hexdigest() for path in SOURCES}
REFERENCE_LABELS = {'reference_zero2w_pcb_envelope','reference_imx500_camera_envelope',
                    'assumed_pi_component_keepout','assumed_gpio_header_keepout'}
INTENTIONAL_PAIR = {'assumed_pi_component_keepout','assumed_gpio_header_keepout'}


def sequence(result):
    return list(result) if isinstance(result,list) else ([result] if result else [])


def vec(value):
    return [float(x) for x in value]


def leaves(node):
    return ([leaf for child in node.children for leaf in leaves(child)] if node.children
            else [node.located(node.global_location)])


def statistics(shape):
    box=shape.bounding_box()
    volumes=[solid.volume for solid in shape.solids()]
    return {'valid':shape.is_valid,'solid_count':len(volumes),
            'solid_volumes_mm3':volumes,'all_volumes_positive':all(v>0 for v in volumes),
            'all_shells_closed':all(BRepCheck_Shell(s.wrapped).Closed()==BRepCheck_NoError
                                    for s in shape.shells()),
            'bbox_min_mm':vec(box.min),'bbox_max_mm':vec(box.max),
            'bbox_size_mm':vec(box.size)}


def overlap(first,second):
    return sum(shape.volume for shape in sequence(first.intersect(second)))


def point(shape,xyz):
    return (shape.location*Location(xyz)).position


def direction(shape,xyz):
    return (point(shape,xyz)-point(shape,(0,0,0))).normalized()


def cylindrical_axes(shape,radius):
    result=[]
    for face in shape.faces():
        if face.geom_type!=GeomType.CYLINDER:
            continue
        axis=getattr(face,'axis_of_rotation',None)
        r=getattr(face,'radius',None)
        if axis is not None and r is not None and abs(r-radius)<1e-6:
            result.append({'radius_mm':r,'axis_point_mm':vec(axis.position),
                           'axis_direction':vec(axis.direction)})
    return result


def pairwise(parts):
    intersections=[]
    for first,second in itertools.combinations(parts,2):
        a,b=first.bounding_box(),second.bounding_box()
        amin,amax,bmin,bmax=vec(a.min),vec(a.max),vec(b.min),vec(b.max)
        if any(amax[k]<bmin[k]-1e-7 or bmax[k]<amin[k]-1e-7 for k in range(3)):
            continue
        volume=overlap(first,second)
        if volume>1e-5:
            intersections.append({'a':first.label,'b':second.label,'volume_mm3':volume,
                                  'intentional_reference_overlap':
                                      {first.label,second.label}==INTENTIONAL_PAIR})
    return intersections


def cylinder(diameter,height):
    return Cylinder(diameter/2,height,align=(Align.CENTER,Align.CENTER,Align.MIN))


def washer(outer,inner,height):
    return cylinder(outer,height).cut(Pos(0,0,-.1)*cylinder(inner,height+.2))


def hex_nut(across_flats,height):
    return extrude(RegularPolygon(across_flats/3**.5,6),amount=height)


def hardware_envelopes(carrier_pose):
    hardware=[]
    for x in p.SWAP_X:
        # Root adapter bearing Y=-16; washer toward negative Y; screw ends Y=-5.
        hardware.extend([
            (f'root_m4x12_shank_{x}',Pos(x,-17,p.DOCK_CENTER_Z)*Rot(-90,0,0)*cylinder(4,12)),
            (f'root_m4_head_{x}',Pos(x,-17,p.DOCK_CENTER_Z)*Rot(90,0,0)*cylinder(7,4)),
            (f'root_m4_washer1_{x}',Pos(x,-17,p.DOCK_CENTER_Z)*Rot(-90,0,0)*washer(9,4.5,1)),
            (f'root_m4_nut_{x}',Pos(x,-10,p.DOCK_CENTER_Z)*Rot(-90,0,0)*hex_nut(7,3.2)),
            (f'module_m4x12_shank_{x}',carrier_pose*Pos(x,0,0)*cylinder(4,12)),
            (f'module_m4_head_{x}',carrier_pose*Pos(x,0,12)*cylinder(7,4)),
            (f'module_m4_washer1_{x}',carrier_pose*Pos(x,0,11)*washer(9,4.5,1)),
            (f'module_m4_nut_{x}',carrier_pose*Pos(x,0,1.8)*hex_nut(7,3.2))])
    py,pz=p.pivot_y(),p.PIVOT_Z
    hardware.extend([
        ('m5x35_shank',Pos(-13,py,pz)*Rot(0,90,0)*cylinder(5,35)),
        ('m5_socket_head',Pos(-18,py,pz)*Rot(0,90,0)*cylinder(8.5,5)),
        ('m5_head_washer1',Pos(-13,py,pz)*Rot(0,90,0)*washer(10,5.5,1)),
        ('m5_nut_washer1',Pos(12,py,pz)*Rot(0,90,0)*washer(10,5.5,1)),
        ('m5_nyloc_envelope',Pos(13,py,pz)*Rot(0,90,0)*hex_nut(8,5)),
        ('optional_left_shim0p5',Pos(-7.9,py,pz)*Rot(0,90,0)*washer(10,5.5,.5)),
        ('optional_right_shim0p5',Pos(7.4,py,pz)*Rot(0,90,0)*washer(10,5.5,.5))])
    return hardware


default_arm=p.make_offset_arm()
part_checks={'arm_installed_frame':statistics(default_arm),
             'carrier_local_frame':statistics(p.make_offset_carrier())}
poses=[]
for angle in (40,55,70):
    assembly=p.make_offset_assembly(down_angle=angle)
    parts=leaves(assembly)
    by_name={shape.label:shape for shape in parts}
    printed=[shape for shape in parts if shape.label not in REFERENCE_LABELS]
    intersections=pairwise(parts)
    base=by_name['electronics_base']
    lens=point(base,(0,p.CAM_LENS_Y,p.CAM_FRONT_Z+7.98))
    forward=direction(base,(0,0,1))
    carrier=by_name['pitch_carrier']
    pivot=point(carrier,(0,0,p.CARRIER_PIVOT_LOCAL_Z))
    expected_pivot=Vector(0,p.pivot_y(),p.PIVOT_Z)
    ray_checks=[]
    for horizontal,vertical in itertools.product((-33.15,0,33.15),(-26.15,0,26.15)):
        local=Vector(math.tan(math.radians(horizontal)),math.tan(math.radians(vertical)),1)
        ray_direction=direction(base,tuple(local))
        ray=Edge.make_line(lens+ray_direction*.1,lens+ray_direction*500)
        hits=[]
        for shape in printed:
            length=sum(piece.length for piece in sequence(shape.intersect(ray)))
            if length>1e-5:
                hits.append({'part':shape.label,'intersection_length_mm':length})
        ray_checks.append({'horizontal_deg':horizontal,'vertical_deg':vertical,'hits':hits})
    hardware_hits=[]
    for label,envelope in hardware_envelopes(carrier.location):
        for shape in printed:
            volume=overlap(envelope,shape)
            if volume>1e-5:
                hardware_hits.append({'hardware':label,'part':shape.label,'intersection_mm3':volume})
    arm=by_name['offset_arm']
    difference=sum(piece.volume for piece in sequence(arm.cut(default_arm)))
    difference+=sum(piece.volume for piece in sequence(default_arm.cut(arm)))
    poses.append({'down_angle_deg':angle,'leaf_count':len(parts),
                  'leaf_checks':{shape.label:statistics(shape) for shape in parts},
                  'pairwise_intersections':intersections,
                  'unexpected_intersections':[item for item in intersections
                                               if not item['intentional_reference_overlap']],
                  'arm_symmetric_difference_from_default_mm3':difference,
                  'pitch_pivot_world_mm':vec(pivot),'pitch_pivot_error_mm':(pivot-expected_pivot).length,
                  'arm_carrier_min_distance_mm':arm.distance_to(carrier),
                  'actual_m5_bore_axes':{'arm':cylindrical_axes(arm,2.75),
                                         'carrier':cylindrical_axes(carrier,2.75)},
                  'lens_world_mm':vec(lens),'optical_unit_vector':vec(forward),
                  'lens_outward_offset_from_clip_back_mm':p.RECEIVER_BACK_Y-lens.Y,
                  'housing_base_outward_extent_mm':p.RECEIVER_BACK_Y-base.bounding_box().min.Y,
                  'whole_assembly_outward_extent_mm':p.RECEIVER_BACK_Y-assembly.bounding_box().min.Y,
                  'sampled_forward_rays_500mm':ray_checks,
                  'nominal_hardware_envelope_intersections':hardware_hits})
    print('POSE',angle,'unexpected',len(poses[-1]['unexpected_intersections']),
          'hardware',len(hardware_hits),'rayhits',sum(len(r['hits']) for r in ray_checks),flush=True)

stable=all(hashlib.sha256(path.read_bytes()).hexdigest()==HASHES[str(path)] for path in SOURCES)
passed=stable and all(check['valid'] and check['all_shells_closed'] and
    check['all_volumes_positive'] and check['solid_count']==1 for check in part_checks.values())
passed=passed and all(not pose['unexpected_intersections'] and
    not pose['nominal_hardware_envelope_intersections'] and
    all(not ray['hits'] for ray in pose['sampled_forward_rays_500mm']) and
    pose['pitch_pivot_error_mm']<1e-6 and
    abs(pose['arm_symmetric_difference_from_default_mm3'])<1e-5 for pose in poses)
report={'generated_at_utc':datetime.datetime.now(datetime.timezone.utc).isoformat(),
        'source_sha256':HASHES,'sources_unchanged_during_review':stable,
        'scope':'Static source BRep, nine sampled rays per pose, abstract nominal fastener envelopes. No physical motion, dynamic simulation, FEA, printing or purchased hardware validation.',
        'geometry_checks_passed':passed,'part_checks':part_checks,'static_poses':poses,
        'chosen_nominal_m4_stack':'M4x12 plus required1mm washer at both docks. Root underheadY-17 ->tipY-5; module underheadlocalZ12 ->tiplocalZ0.',
        'candidate_m5_stack':{'bolt_underhead_length_mm':35,'ear_thickness_each_mm':4,
            'fork_inner_gap_mm':16,'carrier_lug_width_mm':14.8,
            'outside_washers_each_mm':1,'nyloc_nominal_envelope_height_mm':5,
            'bolt_underhead_x_mm':-13,'bolt_tip_x_mm':22,'nut_outer_x_mm':18,
            'nominal_thread_projection_mm':4,
            'optional_inside_shims':'0.5mm each side occupy1mm of1.2mm total gap, leaving0.2mm total nominal axial clearance. These are thin shims, not the outside washers.',
            'assembly_note':'Use only enough clamping force to hold aim; do not force the fork ears to absorb the entire1.2mm gap by excessive tightening. Purchased hardware tolerances, friction lock and preload need checking.'},
        'print_review':'Root is orienting export wrappers and providing supports. Native arm/carrier checks here use installed/local frames, not slicer bed placements; no support-free claim.',
        'unverified':['Full continuous field of view and real scene coverage','Actual track profile/retention and added cantilever load','Printed material, layer strength, creep, bore accuracy and support quality','Real nut/head/washer dimensions, thread geometry, tightening force and durable friction lock','Cable bends, strain relief and full tool handle clearance']}
destination=BASE/'reports/offset-geometry-check.json'
destination.write_text(json.dumps(report,indent=2)+'\n')
print('REPORT',destination,'PASS',passed,'STABLE',stable)
