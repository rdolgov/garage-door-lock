"""Front-removable ST3215 and controller guard. World coordinates are in mm."""
from math import sqrt

from build123d import Color, Compound, Cylinder, Pos, RegularPolygon, Rot, extrude

from compact_shutter import HARDWARE, PILOT_Y, print_part
from shutter_parts import box, cy, paint
from stacked_adapter import JOIN_X, JOIN_Z, assembly as stack, saddle

WALL = 1.8
INSIDE_WIDTH = 32.0
OUTSIDE_WIDTH = INSIDE_WIDTH + 2 * WALL
FRONT_Y, BACK_Y = -16.4, 38.0
BOTTOM_Z, TOP_Z = 23.7, 119.0
STANDOFF_LENGTH, STANDOFF_AF = 40.0, 5.5
SEAT_Y = PILOT_Y - STANDOFF_LENGTH
BORE_DEPTH = 4.2
FRONT_SCREW_LENGTH = 6.0
SHELL_COLOR = Color(.075, .235, .32)


def cover():
    height, depth = TOP_Z - BOTTOM_Z, BACK_Y - FRONT_Y
    mid_height, mid_depth = (TOP_Z + BOTTOM_Z) / 2, (FRONT_Y + BACK_Y) / 2
    panel = box(OUTSIDE_WIDTH, WALL, height, (0, FRONT_Y + WALL / 2, mid_height))
    for side in (-1, 1):
        panel += box(WALL, depth, height, (side * (INSIDE_WIDTH + WALL) / 2, mid_depth, mid_height))

    # The rear-open top slot passes the USB and power cables as the hood slides forwards.
    panel += box(OUTSIDE_WIDTH, depth, WALL, (0, mid_depth, TOP_Z - WALL / 2))
    slot_front = -6.5
    panel -= box(24, BACK_Y - slot_front + 1, WALL + 2,
                 (0, (BACK_Y + 1 + slot_front) / 2, TOP_Z - WALL / 2))

    # Both three-pin servo ports mate sideways. Continue the port to the rear edge
    # to allow front removal around the wires. Round its blind end for strength.
    port_start, port_bottom, port_top = -3.5, 79.5, 91.0
    port_height = port_top - port_bottom
    port_z = (port_bottom + port_top) / 2
    side_x = (OUTSIDE_WIDTH - WALL) / 2
    slot = box(WALL + 2, BACK_Y + 1 - port_start, port_height,
               (side_x, (BACK_Y + 1 + port_start) / 2, port_z))
    slot += Pos(side_x, port_start, port_z) * Rot(0, 90, 0) * Cylinder(port_height / 2, WALL + 2)
    panel -= slot

    # Both bosses grow directly from the bed-facing front panel. Their rear faces
    # stop against the two threaded metal spacers on the original motor plate.
    land = SEAT_Y - FRONT_Y
    for x in JOIN_X:
        panel += cy(5.1, land, (x, FRONT_Y + land / 2, JOIN_Z))
        panel -= cy(1.75, land + 2, (x, FRONT_Y + land / 2, JOIN_Z))
        panel -= cy(3.3, BORE_DEPTH + 1, (x, FRONT_Y + (BORE_DEPTH - 1) / 2, JOIN_Z))
    return paint(panel, 'front_removable_servo_and_Waveshare_cover', SHELL_COLOR)


def standoff(x):
    mid_y = (PILOT_Y + SEAT_Y) / 2
    hexagon = RegularPolygon(STANDOFF_AF / sqrt(3), 6, rotation=90)
    spacer = Pos(x, PILOT_Y, JOIN_Z) * Rot(90, 0, 0) * extrude(hexagon, amount=STANDOFF_LENGTH)
    # Thread diameters are simplified to clearance envelopes. Only the first
    # 6 mm of each end is used and needs usable M3 threads in purchased spacers.
    for end in (mid_y - (STANDOFF_LENGTH - 6) / 2, mid_y + (STANDOFF_LENGTH - 6) / 2):
        spacer -= cy(1.5, 6.0, (x, end, JOIN_Z))
    return paint(spacer, 'M3_female_female_40mm_hex_standoff', Color(.65, .67, .70))


def front_screw(x):
    bearing_y = FRONT_Y + BORE_DEPTH
    head = cy(2.75, 3.0, (x, bearing_y - 1.5, JOIN_Z))
    hex_key = RegularPolygon(2.5 / sqrt(3), 6)
    head -= Pos(x, bearing_y - 1.6, JOIN_Z) * Rot(90, 0, 0) * extrude(hex_key, amount=2)
    shaft = cy(1.49, FRONT_SCREW_LENGTH, (x, bearing_y + FRONT_SCREW_LENGTH / 2, JOIN_Z))
    return paint(shaft + head, 'M3x6_cover_socket_screw', HARDWARE)


def with_cover(raised=False):
    parts = [part for part in stack(raised, populated_board=True).children
             if not part.label.startswith('M3_extension_nut_envelope_')]
    parts.append(cover())
    for x in JOIN_X:
        parts.extend([standoff(x), front_screw(x)])
    return Compound(children=parts, label='servo_and_controller_covered_shutter_' + ('up' if raised else 'down'))


def cover_for_print():
    return print_part(cover(), 90)


def base_and_cover_for_print():
    base = print_part(saddle(), -90)
    shell = cover_for_print()
    pitch = (base.bounding_box().size.X + shell.bounding_box().size.X) / 2 + 7.0
    return Compound(children=[base, Pos(pitch, 0, 0) * shell], label='two_separate_prints_base_and_cover')
