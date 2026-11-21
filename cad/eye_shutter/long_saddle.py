"""29 mm clear-opening base variants, in the existing assembly coordinates."""
from build123d import Axis, Compound, Polygon, Pos, Rot, extrude, fillet

from compact_shutter import (CRANK_LIMIT, HARDWARE, LAND_THICKNESS, PILOT_X, PILOT_Y,
                             PILOT_Z, motor_mount_on, print_part, upright_motor)
from servo_case_rest import servo_case_rest
from shutter_parts import BLUE, SIDE_WALL, box, cy, paint
from stacked_adapter import saddle

JAW_GAP = 29.0
DECK_TOP = 21.0
EYE_TOP = 16.0


def eye_grip(front, rear, drop, root_radius=0, front_pad_y=5.0):
    inside = JAW_GAP / 2
    outside = inside + SIDE_WALL
    tip = EYE_TOP - drop
    bevel_end, deck_bottom = tip + 2.0, 18.0
    section = Polygon(
        (-outside, tip), (-inside - 1, tip), (-inside, bevel_end), (-inside, deck_bottom),
        (inside, deck_bottom), (inside, bevel_end), (inside + 1, tip), (outside, tip),
        (outside, DECK_TOP), (-outside, DECK_TOP), align=None,
    )
    grip = Pos(0, rear, 0) * Rot(90, 0, 0) * extrude(section, amount=rear-front, dir=(0, 0, 1))
    if root_radius:
        roots = [edge for edge in grip.edges().filter_by(Axis.Y)
                 if abs(edge.center().Z - deck_bottom) < 1e-5
                 and abs(abs(edge.center().X) - inside) < 1e-5]
        grip = fillet(roots, radius=root_radius)
    if front < 2:
        # The legacy long-deck version projects forward of the guide seat.
        grip -= box(2 * outside + 2, 4, 10, (0, 0, 20.5))
    for x in (-9.0, 9.0):
        for y in (front_pad_y, rear - 3.0):
            grip += box(9, 5, 2, (x, y, 17.0))
    return grip


def supported_base(grip, label):
    base = saddle(motor_mount_on(grip)).fuse(*servo_case_rest().solids())
    return paint(base, label, BLUE)


def long_base():
    return supported_base(eye_grip(0, 60, 11.6), '29mm_opening_60mm_grip_saddle_with_servo_rest')


def down_base():
    # 30 mm along the housing and 60 mm down from the pads that sit on its top.
    # The root rounds end above the eye, leaving the full nominal jaw opening.
    # The front pad ends at Y=8, leaving 0.7 mm behind the guide pilot.
    return supported_base(eye_grip(2, 32, 60, root_radius=1.4, front_pad_y=5.5),
                          '29mm_opening_60mm_down_30mm_depth_saddle_with_servo_rest')


def base_for_print():
    return print_part(long_base(), -90)


def servo_fit_view(base=None):
    parts = [long_base() if base is None else base, upright_motor(-CRANK_LIMIT)]
    plate_back = PILOT_Y + LAND_THICKNESS
    for x in PILOT_X:
        for z in PILOT_Z:
            screw = cy(.77, 6, (x, plate_back - 3, z)) + cy(1.9, 1.1, (x, plate_back + .55, z))
            parts.append(paint(screw, '2x6_motor_mount_screw', HARDWARE))
    return Compound(children=parts, label='29mm_base_with_ST3215')
