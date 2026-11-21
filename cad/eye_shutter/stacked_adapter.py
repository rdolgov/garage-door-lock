"""Screw-on edgewise Waveshare Adapter (A) carrier above the compact servo mount."""
from build123d import Color, Compound, Cylinder, Pos, Rot

from compact_shutter import HARDWARE, LAND_THICKNESS, PILOT_Y, assembly as compact_assembly, bracket
from shutter_parts import BLUE, GREEN, box, cy, paint

PLATE_REAR = PILOT_Y + LAND_THICKNESS
JOIN_X, JOIN_Z = (-9.5, 9.5), 75.7
JOIN_THICKNESS = 3.4
JOIN_CENTER_Z, JOIN_HEIGHT = 75.75, 10.0
PCB_LENGTH, PCB_HEIGHT, PCB_THICKNESS = 42.0, 33.0, 1.6
PCB_Y, PCB_BOTTOM = 15.5, 82.0
PCB_Z = PCB_BOTTOM + PCB_HEIGHT / 2
PCB_BACK = -8.0
STANDOFF_LENGTH, CARRIER_WALL = 4.0, 3.0
PAD_FACE = PCB_BACK - STANDOFF_LENGTH
BOARD_FASTENERS = tuple((PCB_Y + dy, PCB_Z + dz) for dy in (-18.5, 18.5) for dz in (-14, 14))
COMPONENT_DEPTH_ALLOWANCE = 20.0


def cx(radius, length, x, y, z):
    return Pos(x, y, z) * Rot(0, 90, 0) * Cylinder(radius, length)


def saddle(base=None):
    tab = box(28, JOIN_THICKNESS, JOIN_HEIGHT,
              (0, PLATE_REAR-JOIN_THICKNESS/2, JOIN_CENTER_Z))
    part = (bracket() if base is None else base) + tab
    for x in JOIN_X:
        part -= cy(1.7, 10, (x, PLATE_REAR, JOIN_Z))
    return paint(part, 'compact_saddle_with_controller_bolt_tab', BLUE)


def carrier():
    rear_flange = box(28, JOIN_THICKNESS, JOIN_HEIGHT,
                      (0, PLATE_REAR+JOIN_THICKNESS/2, JOIN_CENTER_Z))
    # The rear corner joins the panel and flange, clear of the lower servo sockets.
    rear_corner = box(29, JOIN_THICKNESS, 2.75, (-.5, PLATE_REAR+JOIN_THICKNESS/2, 80.375))
    rear_corner += box(4.5, 4.5, 8, (-12.75, 35.25, 85.0))
    panel = box(CARRIER_WALL, 43, 34.8,
                (PAD_FACE-CARRIER_WALL/2, PCB_Y, 98.4))
    part = rear_flange + rear_corner + panel
    for x in JOIN_X:
        part -= cy(1.7, 10, (x, PLATE_REAR, JOIN_Z))
    for y, z in BOARD_FASTENERS:
        part += cx(3, STANDOFF_LENGTH, PAD_FACE+STANDOFF_LENGTH/2, y, z)
        # Use a short M2.5 screw from the component face into the plastic pilot.
        part -= cx(1.05, 4.5, PCB_BACK-2.0, y, z)
    return paint(part, 'screw_on_edgewise_Waveshare_adapter_carrier', BLUE)


def pcb():
    board = box(PCB_THICKNESS, PCB_LENGTH, PCB_HEIGHT, (PCB_BACK+PCB_THICKNESS/2, PCB_Y, PCB_Z))
    for y, z in BOARD_FASTENERS:
        board -= cx(1.25, 4, PCB_BACK+PCB_THICKNESS/2, y, z)
    return paint(board, 'Waveshare_Adapter_A_PCB_42x33_on_37x28_pattern', GREEN)


def components():
    # Representative connector bodies from the vendor drawing, not a board STEP.
    parts = []
    for name, y, z, width, height, depth, color in (
        ('DC_barrel_socket', 26, 110.1, 9.4, 10.3, 10.9, Color(.06, .07, .075)),
        ('terminal_block', 15.5, 111.5, 7.3, 7.0, 8.0, Color(.04, .3, .11)),
        ('USB_C_socket', 4.5, 111.8, 8.8, 6.4, 3.4, Color(.48, .50, .53)),
        ('servo_socket_1', 26.2, 84.6, 10.2, 5.2, 5.2, Color(.77, .70, .51)),
        ('servo_socket_2', 14.0, 84.6, 10.2, 5.2, 5.2, Color(.77, .70, .51)),
        ('mode_jumper', 1.1, 101.0, 5.7, 5.0, 6.5, Color(.83, .48, .03)),
    ):
        front = PCB_BACK + PCB_THICKNESS
        parts.append(paint(box(depth, width, height, (front+depth/2, y, z)), name, color))
    return parts


def assembly(raised=False, *, populated_board=False, crank_angle=None):
    parts = list(compact_assembly(raised, crank_angle=crank_angle).children)
    parts[0] = saddle()
    parts.append(carrier())
    if populated_board:
        from adapter_reference import pcb_reference
        parts.append(pcb_reference())
    else:
        parts.extend([pcb(), *components()])
    for index, x in enumerate(JOIN_X, 1):
        shank = cy(1.49, 12, (x, PLATE_REAR+JOIN_THICKNESS-6, JOIN_Z))
        head = cy(2.8, 2.5, (x, PLATE_REAR+JOIN_THICKNESS+1.25, JOIN_Z))
        nut = cy(3.1, 2.4, (x, PLATE_REAR-JOIN_THICKNESS-1.2, JOIN_Z))
        nut -= cy(1.5, 4, (x, PLATE_REAR-JOIN_THICKNESS-1.2, JOIN_Z))
        parts.extend([paint(shank+head, f'M3x12_extension_bolt_{index}', HARDWARE),
                      paint(nut, f'M3_extension_nut_envelope_{index}', HARDWARE)])
    for index, (y, z) in enumerate(BOARD_FASTENERS, 1):
        head_x = PCB_BACK+PCB_THICKNESS
        head = cx(2.05, 1.3, head_x+.65, y, z)
        shank = cx(1.03, 5, head_x-2.5, y, z)
        parts.append(paint(head+shank, f'M2p5x5_PCB_screw_{index}', HARDWARE))
    return Compound(children=parts, label=f'compact_eye_with_Waveshare_raised_{raised}')
