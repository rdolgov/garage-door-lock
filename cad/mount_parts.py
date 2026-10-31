"""Parametric prototype mounts; dimensions in mm, +Z up, wall at Y=0."""
from build123d import *

BASE_WIDTH = 54.0
BASE_HEIGHT = 70.0
WALL_THICKNESS = 5.0
SHELF_THICKNESS = 5.0
SHELF_LENGTH = 65.0
M4_CLEARANCE = 4.5
DEPTH_SLOT_LENGTH = 36.0
DEPTH_SLOT_CENTER = 36.0
CLAMP_X = 10.0
CLAMP_Y_LOCAL = -10.0
CARRIER_WIDTH = 40.0
CARRIER_HEIGHT = 64.0
SENSOR_HOLE_X = -8.0
SENSOR_SLOT_LOW_Z = 23.0
SENSOR_PITCH = 25.4
SENSOR_SLOT_LENGTH = 16.0
SENSOR_CLEARANCE = 3.4
REVIEW_DEPTH = 43.0
TX_BOTTOM = 22.9  # centers TX/RX offsets at +/-3.2 mm within the common slots
RX_BOTTOM = TX_BOTTOM - 6.4

def label(shape, name, rgb):
    shape.label = name
    shape.color = Color(*rgb)
    return shape

def make_wall_base():
    wall = extrude(Plane.XZ * Pos(0, BASE_HEIGHT/2) * RectangleRounded(BASE_WIDTH, BASE_HEIGHT, 2), amount=WALL_THICKNESS)
    shelf = extrude(Pos(0, (SHELF_LENGTH-1)/2) * RectangleRounded(BASE_WIDTH, SHELF_LENGTH+1, 3), amount=SHELF_THICKNESS)
    gusset_profile = Plane.YZ * Polygon((-.3, 4.5), (25, 4.5), (-.3, 55), align=None)
    gussets = [Pos(x-2, 0, 0) * extrude(gusset_profile, amount=4) for x in (-23, 23)]
    body = wall.fuse(shelf, *gussets)
    wall_slots = [Pos(0, 0, z) * extrude(Plane.XZ * SlotOverall(12, 4.5, rotation=90), amount=8, both=True) for z in (18, 55)]
    depth_slots = [Pos(x, DEPTH_SLOT_CENTER, -1) * extrude(SlotOverall(DEPTH_SLOT_LENGTH, M4_CLEARANCE, rotation=90), amount=7) for x in (-CLAMP_X, CLAMP_X)]
    return label(body.cut(*wall_slots, *depth_slots), 'printed_wall_base_adjustable', (.17, .22, .27))

def make_sensor_carrier():
    foot = extrude(Pos(0, -1) * RectangleRounded(CARRIER_WIDTH, 30, 2), amount=5)
    upright = extrude(Plane.XZ * Pos(0, CARRIER_HEIGHT/2) * RectangleRounded(32, CARRIER_HEIGHT, 2), amount=4)
    triangle = Plane.YZ * Polygon((-14, 4.5), (-3.5, 4.5), (-3.5, 35), align=None)
    ribs = [Pos(x-1.5, 0, 0) * extrude(triangle, amount=3) for x in (-17, 17)]
    body = foot.fuse(upright, *ribs)
    mount_holes = [Pos(x, CLAMP_Y_LOCAL, -1) * Cylinder(M4_CLEARANCE/2, 7, align=(Align.CENTER, Align.CENTER, Align.MIN)) for x in (-CLAMP_X, CLAMP_X)]
    sensor_slots = [Pos(x, 0, z) * extrude(Plane.XZ * SlotOverall(SENSOR_SLOT_LENGTH, SENSOR_CLEARANCE, rotation=90), amount=8, both=True) for x in (-8, 8) for z in (SENSOR_SLOT_LOW_Z, SENSOR_SLOT_LOW_Z+SENSOR_PITCH)]
    return label(body.cut(*mount_holes, *sensor_slots), 'printed_sensor_carrier_m3_25p4', (.94, .48, .12))

def make_cable_anchor():
    base = extrude(RectangleRounded(22, 14, 2), amount=3)
    bridge = Pos(5, 0, 3) * Box(10, 14, 5, align=(Align.CENTER, Align.CENTER, Align.MIN))
    passage = Pos(5, 0, 3) * Box(6, 16, 3.5, align=(Align.CENTER, Align.CENTER, Align.MIN))
    screw = Pos(-6, 0, -1) * Cylinder(2.25, 5, align=(Align.CENTER, Align.CENTER, Align.MIN))
    return label(base.fuse(bridge).cut(passage, screw), 'printed_cable_tie_anchor', (.17, .22, .27))
