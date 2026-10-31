"""Source-positioned review assemblies. Pair spacing is a tabletop illustration."""
from pathlib import Path
from build123d import *
from cadgen.assembly import AssemblyHelper
from cadgen.step_scene import import_step
from mount_parts import make_wall_base, make_sensor_carrier, make_cable_anchor, REVIEW_DEPTH, TX_BOTTOM, RX_BOTTOM
from enclosure_parts import make_base, make_lid, BASE_HEIGHT

VENDOR = Path(__file__).parent / 'vendor'
SENSOR_NATIVE_HOLE_Z = 4.64982986154
SENSOR_NATIVE_BOTTOM_Y = 16.0
SENSOR_MOUNT_HALF_WIDTH = 5.7
PAIR_SPACING = 180.0  # diagram/review only; not the unknown garage-door width

def make_mount_unit(kind='tx'):
    asm = AssemblyHelper('sensor_mount_' + kind)
    base = asm.add(make_wall_base(), 'wall_base_' + kind)
    carrier = asm.add(make_sensor_carrier(), 'carrier_' + kind)
    root_seat = asm.rigid_frame(base, 'carrier_seat_' + kind, Location((0, REVIEW_DEPTH, 5)))
    carrier_floor = asm.rigid_frame(carrier, 'carrier_floor_' + kind, Location((0, 0, 0)))
    asm.face_to_face(root_seat, carrier_floor, label='shelf_to_carrier_' + kind)
    part = 'FBM-RE-00-0A.step' if kind == 'tx' else 'FBM-RR-0P-0A.step'
    sensor = asm.add(import_step(str(VENDOR / part)), 'purchased_' + kind, color=Color(.12, .13, .15))
    if kind == 'tx':
        body_bottom, hole_x, front, side = TX_BOTTOM, -8, (1, 0, 0), (0, -1, 0)
        origin_x = hole_x - SENSOR_NATIVE_HOLE_Z
    else:
        body_bottom, hole_x, front, side = RX_BOTTOM, 8, (-1, 0, 0), (0, 1, 0)
        origin_x = hole_x + SENSOR_NATIVE_HOLE_Z
    origin = (origin_x, REVIEW_DEPTH + SENSOR_MOUNT_HALF_WIDTH, 5 + body_bottom + SENSOR_NATIVE_BOTTOM_Y)
    target = asm.rigid_frame(base, 'sensor_pose_' + kind, Plane(origin=origin, x_dir=side, z_dir=front).location)
    native = asm.rigid_frame(sensor, 'vendor_origin_' + kind, Location((0, 0, 0)))
    asm.connect(target, native, relation='rigid', label='sensor_sleeve_to_carrier_' + kind)
    return asm.build()

def make_sensor_pair():
    asm = AssemblyHelper('added_beam_mount_pair_review')
    asm.add(Pos(-PAIR_SPACING/2, 0, 0) * make_mount_unit('tx'), 'left_emitter_mount')
    asm.add(Pos(PAIR_SPACING/2, 0, 0) * make_mount_unit('rx'), 'right_receiver_mount')
    return asm.build()

def make_controller():
    asm = AssemblyHelper('low_voltage_controller_enclosure')
    base = asm.add(make_base(), 'controller_base', color=Color(.17, .22, .27))
    lid = asm.add(make_lid(), 'controller_lid', color=Color(.94, .48, .12))
    seat = asm.rigid_frame(base, 'lid_seat', Location((0, 0, BASE_HEIGHT)))
    underside = asm.rigid_frame(lid, 'lid_seating_plane', Location((0, 0, 0)))
    asm.face_to_face(seat, underside, label='lid_registered_on_base')
    return asm.build()

def make_kit():
    asm = AssemblyHelper('garage_beam_mechanical_prototype_kit')
    asm.add(make_sensor_pair(), 'example_beam_pair')
    box = make_base(); box.color = Color(.17, .22, .27)
    lid = make_lid(); lid.color = Color(.94, .48, .12)
    asm.add(Pos(0, 130, 0) * box, 'controller_base_open_for_review')
    asm.add(Pos(0, 130, 55) * lid, 'controller_lid_exploded_for_review')
    for x in (-35, 0, 35):
        asm.add(Pos(x, 190, 0) * make_cable_anchor(), 'cable_anchor_' + str(x).replace('-', 'minus'))
    return asm.build()
