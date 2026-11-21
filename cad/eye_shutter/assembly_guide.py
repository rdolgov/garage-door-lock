"""Installed and exploded views of the uncovered 60 mm downward-jaw print set."""
from math import sqrt

from build123d import Color, Compound, Location, Part, Pos, RegularPolygon, Rot, Solid, extrude

from compact_shutter import CRANK_RADIUS, HARDWARE, crank_pose
from long_saddle import down_base
from shutter_parts import cy, paint
from stacked_adapter import JOIN_THICKNESS, JOIN_X, JOIN_Z, PLATE_REAR, assembly as stacked


# Installed coordinates: the lens looks toward -Y and the board is above the
# servo. The guide is also shifted down in the exploded view to uncover the
# flag's slide-in path. All printed components retain their installed rotation.
OFFSETS = {
    'Base bracket': (0, 0, 0),
    'ST3215 servo': (0, -28, 0),
    'Motor screw': (0, 14, 0),
    'Shutter guide': (0, -79, -54),
    'Guide screw': (0, -94, -54),
    'Servo crank': (0, -58, 0),
    'Horn shim': (0, -45, 0),
    'Horn screw': (0, -68, 0),
    'Sliding flag': (0, -79, 0),
    'Follower nut': (0, -50, 0),
    'Follower sleeve': (0, -89, 0),
    'Follower washer': (0, -98, 0),
    'Follower screw': (0, -107, 0),
    'Board carrier': (0, 9, 26),
    'Carrier bolt': (0, 24, 26),
    'Carrier nut': (0, -5, 26),
    'Waveshare board': (19, 9, 26),
    'Board screw': (28, 9, 26),
}

PARTS = {
    'compact_saddle_with_controller_bolt_tab': ('Base bracket', '#294a6b'),
    'screw_on_30mm_vertical_shutter_guide': ('Shutter guide', '#138f99'),
    'upright_ST3215_servo': ('ST3215 servo', None),
    'ST3215_horn_crank_arm': ('Servo crank', '#d49b35'),
    'vertical_shutter_blade_with_crank_slot': ('Sliding flag', '#e46832'),
    'crank_pin_M2_hex_nut': ('Follower nut', None),
    'screw_on_edgewise_Waveshare_adapter_carrier': ('Board carrier', '#407e78'),
    'Waveshare_Bus_Servo_Adapter_A': ('Waveshare board', None),
}

FASTENERS = {
    'rear_motor_screw_2x6': 'Motor screw',
    'guide_screw_2p5x10': 'Guide screw',
    'horn_spacer': 'Horn shim',
    'flush_horn_screw_M3x5': 'Horn screw',
    'M3x12_extension_bolt': 'Carrier bolt',
    'M3_extension_nut_envelope': 'Carrier nut',
    'M2p5x5_PCB_screw': 'Board screw',
}


def follower_pieces():
    # Use discrete hardware instead of the swept check's fused pin envelope.
    def axial(radius, length, mid_y):
        return cy(radius, length, (CRANK_RADIUS, mid_y, 0))

    pieces = {
        'Follower screw': axial(2, 1.6, -6.1) + axial(1, 8, -1.3),
        'Follower washer': axial(2.5, .3, -5.15) - axial(1.1, 1, -5.15),
        'Follower sleeve': axial(1.5, 4, -3) - axial(1.1, 5, -3),
    }
    return [(name, paint(crank_pose(0, piece), name, HARDWARE)) for name, piece in pieces.items()]


def carrier_nut(x):
    front_face = PLATE_REAR - JOIN_THICKNESS
    hexagon = RegularPolygon(5.5 / sqrt(3), 6, rotation=90)
    nut = Pos(x, front_face, JOIN_Z) * Rot(90, 0, 0) * extrude(hexagon, amount=2.4)
    return nut - cy(1.5, 3, (x, front_face - 1.2, JOIN_Z))


def parts_at_midstroke():
    result = []
    stack = stacked(populated_board=True, crank_angle=0)
    children = stack.children
    stack.children = ()
    for part in children:
        label = part.label
        if label in ('32mm_eye_reference_body', '18mm_lens_reference', 'crank_3mm_shoulder_pin_and_head'):
            continue
        if label in PARTS:
            group, color = PARTS[label]
            item = down_base() if group == 'Base bracket' else positioned(part, Location())
            item.label = group
            if color:
                item.color = Color(color)
        else:
            family, index = label.rsplit('_', 1)
            group = FASTENERS[family]
            item = carrier_nut(JOIN_X[int(index)-1]) if group == 'Carrier nut' else part
            item.label = f'{group} {index}'
            item.color = HARDWARE
        result.append((group, item))
    return result + follower_pieces()


def positioned(item, location):
    # Vendor assembly leaves carry their installed coordinates. Place each leaf
    # explicitly so the STEP retains its component names, colors and locations.
    if item.children:
        return Compound(children=[positioned(child, location) for child in item.children],
                        label=item.label, color=item.color)
    leaves = item.solids()
    if item.label == 'USB_C':
        # The shell is the uppermost solid at the plug opening. The vendor's
        # hidden insert has an unstable face on STEP round-trip. Use the exact
        # shell alone for this external assembly view.
        leaves = [max(leaves, key=lambda s: s.bounding_box().max.Z)]
    solids = [Solid(s.wrapped if location.wrapped.IsIdentity() else s.wrapped.Moved(location.wrapped))
              for s in leaves]
    return Part(solids, label=item.label, color=item.color)


def guide_assembly(parts, exploded=False):
    items = [positioned(item, Location(OFFSETS[group]) if exploded else Location()) for group, item in parts]
    state = 'exploded' if exploded else 'assembled'
    return Compound(children=items, label=f'Shutter on 29 mm base - {state}')
