"""Parametric, low-voltage prototype controller enclosure (millimeters).

CAD brief / concept assumptions
-------------------------------
The base body is 100 x 70 x 32, with a 3 mm floor and walls. Two external
mounting ears increase its overall X span to 120 mm. A 3 mm lid seats at
base Z=32, giving 35 mm assembled height. The lid's registration lip projects
2 mm below that mating plane, with 0.25 mm nominal clearance on each side.
Four full-height screw bosses take M3 clearance screws and underside metal
hex nuts. The fixed 50 x 30 mm board mounting pattern is an ASSUMPTION for a
generic 60 x 40 mm prototype board; no actual PCB or purchased device is
represented or promised to fit. Recheck board layout before fabrication.

Coordinate convention: X is the long dimension; Y is the short dimension;
the six cable entries are on the front (-Y) wall. The base underside is Z=0.
The lid is modeled with its flat seating underside at local Z=0 and its lip
at negative Z. Place it at Z=BASE_HEIGHT to close the enclosure.

This enclosure has no mains-voltage, ingress-protection, fire-rating, or
safety-certification claim. Cable holes are plain apertures, not glands.
The parent workflow owns STEP generation, geometry validation and snapshots.
"""

from build123d import (
    Align,
    Box,
    Cylinder,
    Pos,
    RectangleRounded,
    RegularPolygon,
    extrude,
)


# Primary envelope and mating datums.
BODY_LENGTH = 100.0
BODY_WIDTH = 70.0
BASE_HEIGHT = 32.0
FLOOR_THICKNESS = 3.0
WALL_THICKNESS = 3.0
OUTER_CORNER_RADIUS = 3.0
INNER_CORNER_RADIUS = 1.0  # Leaves slightly thicker material at cavity corners.
LID_THICKNESS = 3.0
ASSEMBLED_HEIGHT = BASE_HEIGHT + LID_THICKNESS
INNER_LENGTH = BODY_LENGTH - 2.0 * WALL_THICKNESS
INNER_WIDTH = BODY_WIDTH - 2.0 * WALL_THICKNESS
LID_ASSEMBLY_TRANSLATION = (0.0, 0.0, BASE_HEIGHT)

# M3 lid fastening: screws pass through the lid and full-height bosses.
SCREW_OFFSET_X = 42.0
SCREW_OFFSET_Y = 27.0
SCREW_CENTERS = tuple(
    (x, y)
    for x in (-SCREW_OFFSET_X, SCREW_OFFSET_X)
    for y in (-SCREW_OFFSET_Y, SCREW_OFFSET_Y)
)
SCREW_CLEARANCE_DIAMETER = 3.4
SCREW_BOSS_DIAMETER = 10.0
NUT_POCKET_ACROSS_FLATS = 5.7
NUT_POCKET_DEPTH = 2.6
# Positive-volume bridges avoid a merely tangent boss-to-wall connection.
BOSS_WALL_BRIDGE_WIDTH = 5.0
BOSS_WALL_BRIDGE_LENGTH = 5.0
BOSS_WALL_BRIDGE_OFFSET = 3.5

# Registration is interrupted around the bosses and their wall bridges.
LIP_CLEARANCE_PER_SIDE = 0.25
LIP_DEPTH = 2.0
LIP_WALL_THICKNESS = 1.5
LIP_OUTER_LENGTH = INNER_LENGTH - 2.0 * LIP_CLEARANCE_PER_SIDE
LIP_OUTER_WIDTH = INNER_WIDTH - 2.0 * LIP_CLEARANCE_PER_SIDE
LIP_CORNER_RADIUS = 1.0
LIP_BOSS_KEEP_OUT_RADIUS = 8.0  # remove tiny corner islands that are poor FDM features

# Generic board supports: an explicit assumed pattern, not an exact PCB fit.
ASSUMED_BOARD_LENGTH = 60.0
ASSUMED_BOARD_WIDTH = 40.0
BOARD_HOLE_PITCH_X = 50.0
BOARD_HOLE_PITCH_Y = 30.0
BOARD_SUPPORT_HEIGHT = 5.0
BOARD_SUPPORT_DIAMETER = 7.0
BOARD_M3_PILOT_DIAMETER = 2.5
BOARD_M3_PILOT_DEPTH = 4.5
BOARD_SUPPORT_TOP_Z = FLOOR_THICKNESS + BOARD_SUPPORT_HEIGHT
BOARD_SUPPORT_CENTERS = tuple(
    (x, y)
    for x in (-BOARD_HOLE_PITCH_X / 2.0, BOARD_HOLE_PITCH_X / 2.0)
    for y in (-BOARD_HOLE_PITCH_Y / 2.0, BOARD_HOLE_PITCH_Y / 2.0)
)

# Six front-wall cable apertures and raised internal zip-tie bridges.
CABLE_ENTRY_X = (-30.0, -18.0, -6.0, 6.0, 18.0, 30.0)
CABLE_ENTRY_DIAMETER = 6.5
CABLE_ENTRY_CENTER_Z = 12.0
CABLE_ENTRY_CENTER_Y = -BODY_WIDTH / 2.0 + WALL_THICKNESS / 2.0
TIE_BRIDGE_CENTER_Y = -26.0
TIE_BRIDGE_LENGTH_X = 7.0
TIE_BRIDGE_LENGTH_Y = 6.0
TIE_BRIDGE_HEIGHT = 4.0
TIE_SLOT_WIDTH = 3.2
TIE_SLOT_HEIGHT = 1.8
TIE_SLOT_FLOOR_OFFSET = 0.8

# External wood-wall mounting ears, kept separate from the lid footprint.
MOUNT_EAR_CENTER_X = 54.0
MOUNT_EAR_LENGTH = 12.0
MOUNT_EAR_WIDTH = 18.0
MOUNT_EAR_THICKNESS = 4.0
MOUNT_EAR_CORNER_RADIUS = 3.0
MOUNT_HOLE_CENTER_X = 55.0
MOUNT_HOLE_DIAMETER = 4.5

# Boolean tools deliberately extend past external faces.
CUT_OVERSHOOT = 1.0
FUSE_OVERLAP = 0.2
LIP_TO_PLATE_OVERLAP = 0.1
BASE_EXPECTED_BOUNDS = ((-60.0, -35.0, 0.0), (60.0, 35.0, 32.0))
LID_EXPECTED_BOUNDS = ((-50.0, -35.0, -2.0), (50.0, 35.0, 3.0))


def _rounded_prism(length, width, radius, height, bottom_z=0.0):
    """A centered XY rounded rectangle extruded upward from bottom_z."""
    return Pos(0, 0, bottom_z) * extrude(
        RectangleRounded(length, width, radius), amount=height
    )


def _vertical_cylinder(diameter, height, x=0.0, y=0.0, bottom_z=0.0):
    return Pos(x, y, bottom_z) * Cylinder(
        diameter / 2.0,
        height,
        align=(Align.CENTER, Align.CENTER, Align.MIN),
    )


def _single_solid(shape, label):
    """Enforce the intended monolithic part structure, without exporting."""
    solids = shape.solids()
    if len(solids) != 1:
        raise ValueError(f"{label}: expected one connected solid, got {len(solids)}")
    result = solids[0]
    result.label = label
    return result


def make_base():
    """Return the 120 x 70 x 32 mm base including its mounting ears."""
    exterior = _rounded_prism(
        BODY_LENGTH, BODY_WIDTH, OUTER_CORNER_RADIUS, BASE_HEIGHT
    )
    cavity = _rounded_prism(
        INNER_LENGTH,
        INNER_WIDTH,
        INNER_CORNER_RADIUS,
        BASE_HEIGHT - FLOOR_THICKNESS + CUT_OVERSHOOT,
        FLOOR_THICKNESS,
    )
    shell = exterior.cut(cavity)

    additions = []
    support_bottom_z = FLOOR_THICKNESS - FUSE_OVERLAP
    boss_height = BASE_HEIGHT - support_bottom_z

    for x, y in SCREW_CENTERS:
        additions.append(
            _vertical_cylinder(
                SCREW_BOSS_DIAMETER, boss_height, x, y, support_bottom_z
            )
        )
        # Tie every boss into both adjacent walls with volumetric overlap.
        sx = 1.0 if x > 0.0 else -1.0
        sy = 1.0 if y > 0.0 else -1.0
        additions.append(
            Pos(x + sx * BOSS_WALL_BRIDGE_OFFSET, y, support_bottom_z)
            * Box(
                BOSS_WALL_BRIDGE_LENGTH,
                BOSS_WALL_BRIDGE_WIDTH,
                boss_height,
                align=(Align.CENTER, Align.CENTER, Align.MIN),
            )
        )
        additions.append(
            Pos(x, y + sy * BOSS_WALL_BRIDGE_OFFSET, support_bottom_z)
            * Box(
                BOSS_WALL_BRIDGE_WIDTH,
                BOSS_WALL_BRIDGE_LENGTH,
                boss_height,
                align=(Align.CENTER, Align.CENTER, Align.MIN),
            )
        )

    for x, y in BOARD_SUPPORT_CENTERS:
        additions.append(
            _vertical_cylinder(
                BOARD_SUPPORT_DIAMETER,
                BOARD_SUPPORT_HEIGHT + FUSE_OVERLAP,
                x,
                y,
                support_bottom_z,
            )
        )

    for x in CABLE_ENTRY_X:
        additions.append(
            Pos(x, TIE_BRIDGE_CENTER_Y, support_bottom_z)
            * Box(
                TIE_BRIDGE_LENGTH_X,
                TIE_BRIDGE_LENGTH_Y,
                TIE_BRIDGE_HEIGHT + FUSE_OVERLAP,
                align=(Align.CENTER, Align.CENTER, Align.MIN),
            )
        )

    for side in (-1.0, 1.0):
        additions.append(
            Pos(side * MOUNT_EAR_CENTER_X, 0, 0)
            * _rounded_prism(
                MOUNT_EAR_LENGTH,
                MOUNT_EAR_WIDTH,
                MOUNT_EAR_CORNER_RADIUS,
                MOUNT_EAR_THICKNESS,
            )
        )

    body = shell.fuse(*additions)
    cuts = []

    for x, y in SCREW_CENTERS:
        cuts.append(
            _vertical_cylinder(
                SCREW_CLEARANCE_DIAMETER,
                BASE_HEIGHT + 2.0 * CUT_OVERSHOOT,
                x,
                y,
                -CUT_OVERSHOOT,
            )
        )
        # radius is the apothem, so across-flats is exactly the named value.
        nut_profile = RegularPolygon(
            NUT_POCKET_ACROSS_FLATS / 2.0, 6, major_radius=False, rotation=30.0
        )
        cuts.append(
            Pos(x, y, -CUT_OVERSHOOT)
            * extrude(nut_profile, amount=NUT_POCKET_DEPTH + CUT_OVERSHOOT)
        )

    for x, y in BOARD_SUPPORT_CENTERS:
        cuts.append(
            _vertical_cylinder(
                BOARD_M3_PILOT_DIAMETER,
                BOARD_M3_PILOT_DEPTH + CUT_OVERSHOOT,
                x,
                y,
                BOARD_SUPPORT_TOP_Z - BOARD_M3_PILOT_DEPTH,
            )
        )

    for x in CABLE_ENTRY_X:
        cuts.append(
            Pos(x, CABLE_ENTRY_CENTER_Y, CABLE_ENTRY_CENTER_Z)
            * Cylinder(
                CABLE_ENTRY_DIAMETER / 2.0,
                WALL_THICKNESS + 2.0 * CUT_OVERSHOOT,
                rotation=(90.0, 0.0, 0.0),
            )
        )
        slot_bottom_z = FLOOR_THICKNESS + TIE_SLOT_FLOOR_OFFSET
        cuts.append(
            Pos(x, TIE_BRIDGE_CENTER_Y, slot_bottom_z)
            * Box(
                TIE_SLOT_WIDTH,
                TIE_BRIDGE_LENGTH_Y + 2.0 * CUT_OVERSHOOT,
                TIE_SLOT_HEIGHT,
                align=(Align.CENTER, Align.CENTER, Align.MIN),
            )
        )

    for side in (-1.0, 1.0):
        cuts.append(
            _vertical_cylinder(
                MOUNT_HOLE_DIAMETER,
                MOUNT_EAR_THICKNESS + 2.0 * CUT_OVERSHOOT,
                side * MOUNT_HOLE_CENTER_X,
                0.0,
                -CUT_OVERSHOOT,
            )
        )

    return _single_solid(
        body.cut(*cuts),
        "controller_base:low_voltage_prototype_100x70x32_with_wall_ears",
    )


def make_lid():
    """Return the 3 mm lid, with a 2 mm downward registration lip."""
    plate = _rounded_prism(
        BODY_LENGTH, BODY_WIDTH, OUTER_CORNER_RADIUS, LID_THICKNESS
    )
    lip_outer = _rounded_prism(
        LIP_OUTER_LENGTH,
        LIP_OUTER_WIDTH,
        LIP_CORNER_RADIUS,
        LIP_DEPTH + LIP_TO_PLATE_OVERLAP,
        -LIP_DEPTH,
    )
    lip_inner = _rounded_prism(
        LIP_OUTER_LENGTH - 2.0 * LIP_WALL_THICKNESS,
        LIP_OUTER_WIDTH - 2.0 * LIP_WALL_THICKNESS,
        LIP_CORNER_RADIUS,
        LIP_DEPTH + LIP_TO_PLATE_OVERLAP + 2.0 * CUT_OVERSHOOT,
        -LIP_DEPTH - CUT_OVERSHOOT,
    )
    lip_keep_outs = [
        _vertical_cylinder(
            2.0 * LIP_BOSS_KEEP_OUT_RADIUS,
            LIP_DEPTH + LIP_TO_PLATE_OVERLAP + 2.0 * CUT_OVERSHOOT,
            x,
            y,
            -LIP_DEPTH - CUT_OVERSHOOT,
        )
        for x, y in SCREW_CENTERS
    ]
    interrupted_lip = lip_outer.cut(lip_inner, *lip_keep_outs)
    lid = plate.fuse(interrupted_lip)
    hole_cutters = [
        _vertical_cylinder(
            SCREW_CLEARANCE_DIAMETER,
            LID_THICKNESS + LIP_DEPTH + 2.0 * CUT_OVERSHOOT,
            x,
            y,
            -LIP_DEPTH - CUT_OVERSHOOT,
        )
        for x, y in SCREW_CENTERS
    ]
    return _single_solid(
        lid.cut(*hole_cutters),
        "controller_lid:3mm_plate_2mm_interrupted_registration_lip",
    )
