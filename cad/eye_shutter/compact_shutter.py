"""Upright rear-screw ST3215 mount and straight-travel shutter, dimensions in mm."""
from math import cos, radians, sin
from functools import lru_cache

from build123d import Axis, Color, Compound, Cone, Location, Pos, RegularPolygon, Rot, extrude

from shutter_parts import (
    BLUE, FLAG_Y, GREY, NARROW_EYE_W, ORANGE, PIVOT, box, cy,
    motor, narrow_frame, paint,
)

MOTOR_PLATE_WIDTH = 30.0
MOTOR_X, MOTOR_Z = -2.5, 35.0
PILOT_Y, LAND_THICKNESS = 30.7, 3.4
PILOT_X = (MOTOR_X - 10.25, MOTOR_X + 10.25)
PILOT_Z = (MOTOR_Z + 8.3, MOTOR_Z + 32.75)
GUIDE_FIX_X, GUIDE_FIX_Z = (-10.5, 10.5), 18.8
RAIL_FORWARD = 0.7
SLIDE_Y, SLIDE_THICKNESS = -9.3 - RAIL_FORWARD, 2.0
SLIDE_HALF_WIDTH, GUIDE_HALF_OPENING = 12.8, 13.05
CRANK_RADIUS, CRANK_LIMIT = 12.55, 67.5
HALF_TRAVEL = CRANK_RADIUS * sin(radians(CRANK_LIMIT))
TRAVEL = 2 * HALF_TRAVEL
SLOT_Z = MOTOR_Z - HALF_TRAVEL
SLOT_START_X = MOTOR_X + CRANK_RADIUS * cos(radians(CRANK_LIMIT)) - 1.2
SLOT_END_X = MOTOR_X + CRANK_RADIUS
PADDLE_WIDTH = 20.8
HARDWARE = Color(.35, .39, .45)
HORN_BOLT_CENTERS = ((7, 0), (-7, 0), (0, 7), (0, -7))


@lru_cache(maxsize=4)
def upright_motor(crank_angle=0):
    old_axis = Axis(PIVOT, (0, 1, 0))
    placed = Pos(MOTOR_X-PIVOT[0], 0, MOTOR_Z-PIVOT[2]) * motor(crank_angle).rotate(old_axis, 90)
    # STEP assembly export traverses the children, so re-root the placed solids.
    return paint(Compound(children=placed.solids()), 'upright_ST3215_servo', GREY)


@lru_cache(maxsize=1)
def bracket():
    # Reuse the already measured 32.4 mm opening and bevels from the fit saddle.
    jaw_outside = 37.2
    grip = narrow_frame().intersect(box(jaw_outside, 40, 21, (0, 17, 10.5)))
    return paint(motor_mount_on(grip), 'saddle_32mm_eye_30mm_upright_rear_screw_motor_mount', BLUE)


def motor_mount_on(grip):
    """Add the drilled motor plate and guide bosses to a grip at the lens datum."""
    plate_bottom, plate_top = 20.0, MOTOR_Z + 36.25
    plate_back = PILOT_Y + LAND_THICKNESS
    plate = box(MOTOR_PLATE_WIDTH, 3.4, plate_top-plate_bottom,
                (0, plate_back-1.7, (plate_top+plate_bottom)/2))
    # A connected rear foot ties the mounting plate to the top of the clip.
    plate += box(MOTOR_PLATE_WIDTH, 9.1, 6, (0, 29.55, 20.5))
    saddle = grip + plate
    for x in GUIDE_FIX_X:
        saddle += cy(2.7, 5, (x, 4.5, GUIDE_FIX_Z))
    # Relieve the protruding passive disk and the central rear case/connector.
    saddle -= cy(10.1, 9, (MOTOR_X, 32.25, MOTOR_Z))
    saddle -= box(15.2, 10, 30, (MOTOR_X, 32.0, 53.0))
    # Widen only at the raised case panel, between the two rows of screw lands.
    saddle -= box(19.4, 10, 13.2, (MOTOR_X, 32.0, 58.6))
    for x in PILOT_X:
        for z in PILOT_Z:
            saddle -= cy(1.1, 9, (x, 32.4, z))
    for x in GUIDE_FIX_X:
        saddle -= cy(1.05, 6, (x, 4.3, GUIDE_FIX_Z))
    return saddle


def guides():
    # Slide drops into the U-section rails from the top. Rear bridge clears lens.
    bridge_center_z = 18.3
    # Extend just the side attachments. The screw seats and front bridge retain
    # their datums while the running rails clear the rotating horn crank.
    part = box(30, 9.6, 4, (0, -2.8, bridge_center_z))
    for side in (-1, 1):
        x = side*(GUIDE_HALF_OPENING+15)/2
        rail = box(15-GUIDE_HALF_OPENING, 4.4, 34, (x, -9.9, 29))
        front_lip = box(3, 1.55, 34, (side*13.5, -11.325, 29))
        if side == 1:
            # Relieve only the washer's arc. The lip captures the blade above
            # and below this arc and the outer rail stays continuous.
            front_lip -= cy(CRANK_RADIUS + 2.5 + .6, 5, (MOTOR_X, -11.3, MOTOR_Z))
        rail += front_lip
        rail += box(3, .8, 34, (side*13.5, -7.7, 29))
        part += box(3, 2.0, 4, (side*13.5, -7.5, bridge_center_z))
        part += Pos(0, -RAIL_FORWARD, 0) * rail
    for x in GUIDE_FIX_X:
        part += cy(2.65, 9.6, (x, -2.8, GUIDE_FIX_Z))
        part -= cy(1.35, 12, (x, -2.8, GUIDE_FIX_Z))
        part -= cy(2.4, 4.2, (x, -7.4, GUIDE_FIX_Z))
    # Toe clearance at the lower end of the crank stroke.
    part -= box(13, 3.5, 3, (1, -6.25, 20.8))
    return paint(part, 'screw_on_30mm_vertical_shutter_guide', BLUE)


def slider():
    blade = box(PADDLE_WIDTH, SLIDE_THICKNESS, PADDLE_WIDTH, (0, SLIDE_Y, 0))
    blade += box(2*SLIDE_HALF_WIDTH, SLIDE_THICKNESS, 19, (0, SLIDE_Y, 18.5))
    slot_r = 1.75
    slot_length = SLOT_END_X - SLOT_START_X
    blade -= box(slot_length, 5, 2*slot_r,
                 ((SLOT_START_X+SLOT_END_X)/2, SLIDE_Y, SLOT_Z))
    for x in (SLOT_START_X, SLOT_END_X):
        blade -= cy(slot_r, 5, (x, SLIDE_Y, SLOT_Z))
    return paint(blade, 'vertical_shutter_blade_with_crank_slot', ORANGE)


def crank():
    hub = cy(10.5, 2, (0, 0, 0))
    hub += box(CRANK_RADIUS, 2, 5.6, (CRANK_RADIUS/2, 0, 0))
    hub += cy(2.8, 2, (CRANK_RADIUS, 0, 0))
    for x, z, radius in ((0,0,3.4), (7,0,1.65), (-7,0,1.65),
                         (0,7,1.65), (0,-7,1.65), (CRANK_RADIUS,0,1.1)):
        hub -= cy(radius, 6, (x, 0, z))
    for x, z in HORN_BOLT_CENTERS:
        hub -= Pos(x, -.425, z)*Rot(-90,0,0)*Cone(2.8, 1.65, 1.15)
    return paint(hub, 'ST3215_horn_crank_arm', ORANGE)


def crank_pose(angle, part):
    return (Pos(MOTOR_X, FLAG_Y, MOTOR_Z) * Rot(0, angle, 0)) * part


def linkage_pin(angle):
    # M2 x 8 pan screw, 5 x 0.3 mm washer, and a 3 mm OD x 4 mm sleeve.
    pin = cy(1.5, 4.0, (CRANK_RADIUS, -3, 0))
    pin += cy(2.5, .3, (CRANK_RADIUS, -5.15, 0))
    pin += cy(2.0, 1.6, (CRANK_RADIUS, -6.1, 0))
    pin += cy(1.0, 3.7, (CRANK_RADIUS, .85, 0))
    return paint(crank_pose(angle, pin), 'crank_3mm_shoulder_pin_and_head', HARDWARE)


def linkage_nut(angle):
    # Full DIN 934 M2 nut, 4 mm across flats, shown corner toward the horn.
    nut = Pos(CRANK_RADIUS, 2.6, 0)*Rot(90,0,0)*extrude(RegularPolygon(2 / cos(radians(30)), 6), amount=1.6)
    nut -= cy(1.0, 5, (CRANK_RADIUS, 2, 0))
    return paint(crank_pose(angle, nut), 'crank_pin_M2_hex_nut', HARDWARE)


def eye():
    body = box(NARROW_EYE_W, 32, 32, (0, 16, 0)) - cy(9, 2, (0, 0, 0))
    return paint(body, '32mm_eye_reference_body', Color(.20,.22,.25))


def assembly(raised=False, *, crank_angle=None):
    angle = crank_angle
    if angle is None:
        angle = -CRANK_LIMIT if raised else CRANK_LIMIT
    travel = HALF_TRAVEL - CRANK_RADIUS * sin(radians(angle))
    parts = [bracket().moved(Location()), guides(), upright_motor(angle).moved(Location()),
             crank_pose(angle, crank()), Pos(0, 0, travel)*slider(), linkage_pin(angle), linkage_nut(angle),
             eye(), paint(cy(9, 1, (0, -.5, 0)), '18mm_lens_reference', Color(.04,.06,.08))]
    for index, (x, z) in enumerate(((x,z) for x in PILOT_X for z in PILOT_Z), 1):
        # Nominal pre-thread shank and round head. The case pilots form the threads.
        screw = cy(.77, 6, (x, PILOT_Y+.4, z)) + cy(1.9, 1.1, (x, PILOT_Y+3.95, z))
        parts.append(paint(screw, f'rear_motor_screw_2x6_{index}', HARDWARE))
    for index, x in enumerate(GUIDE_FIX_X, 1):
        screw = cy(1.03, 10, (x, -.3, GUIDE_FIX_Z)) + cy(2.2, 1.4, (x, -6, GUIDE_FIX_Z))
        parts.append(paint(screw, f'guide_screw_2p5x10_{index}', HARDWARE))
    for index, (x,z) in enumerate(HORN_BOLT_CENTERS, 1):
        spacer = cy(2.4, .8, (x, 1.4, z)) - cy(1.65, 2, (x, 1.4, z))
        parts.append(paint(crank_pose(angle, spacer), f'horn_spacer_{index}', HARDWARE))
        head = Pos(x, -.45, z)*Rot(-90,0,0)*Cone(2.7, 1.6, 1.1)
        screw = head + cy(1.45, 3.9, (x, 2.05, z))
        parts.append(paint(crank_pose(angle, screw), f'flush_horn_screw_M3x5_{index}', HARDWARE))
    return Compound(children=parts, label='compact_32mm_eye_shutter_up' if raised else 'compact_32mm_eye_shutter_down')


def print_part(shape, rotation=0):
    part = Rot(rotation, 0, 0) * shape if rotation else shape
    bounds = part.bounding_box()
    return Pos(-bounds.center().X, -bounds.center().Y, -bounds.min.Z) * part
