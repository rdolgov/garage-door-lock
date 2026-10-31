"""Custom 1/4-20 RH FDM fit gauges. Units mm; not a rated fastener."""
from math import cos, sin, pi, sqrt

from build123d import (
    Align, Compound, Cone, Cylinder, Face, GeomType, Helix, Location,
    Vector, Wire, chamfer, sweep,
)

NOMINAL_DIAMETER = 6.35
PITCH = 25.4 / 20
HEAD_DIAMETER = 20.0
HEAD_HEIGHT = 4.0
STUD_LENGTH = 4.0
TIP_LEAD = 0.65
CREST_WIDTH = PITCH / 8
THREAD_DEPTH = 0.61343466 * PITCH
ROOT_OVERLAP = 0.05
VARIANTS = {'a': (6.20, 1), 'b': (6.05, 2)}


def z_cylinder(radius, height, z=0):
    return Cylinder(radius, height, align=(Align.CENTER, Align.CENTER, Align.MIN)).moved(Location((0, 0, z)))


def make_screw(variant='a', stud_length=STUD_LENGTH, head_diameter=HEAD_DIAMETER):
    """Preserve the original 4 mm gauges; allow a longer mounting prototype.

    stud_length is measured from the top bearing face of the head to the tip.
    It includes material passing through the platform/spacer, not just engagement.
    """
    if not TIP_LEAD < stud_length <= 20 or not 12 <= head_diameter <= 30:
        raise ValueError('Unsupported screw length/head diameter')
    major_diameter, marks = VARIANTS[variant]
    major = major_diameter / 2
    root = major - THREAD_DEPTH

    # 60-degree trapezoidal ridge. Extend its feet into the root cylinder so
    # the swept ridge fuses, rather than meeting on a coincident helical face.
    base = root - ROOT_OVERLAP
    half_crest = CREST_WIDTH / 2
    half_base = half_crest + (major - base) / sqrt(3)
    start_z = HEAD_HEIGHT - PITCH
    vertices = [(base, 0, start_z-half_base),
                (major, 0, start_z-half_crest),
                (major, 0, start_z+half_crest),
                (base, 0, start_z+half_base)]
    section = Face(Wire.make_polygon([Vector(v) for v in vertices], close=True))
    path = Helix(PITCH, stud_length + 2*PITCH, root,
                 center=(0, 0, start_z), lefthand=False)
    ridge = sweep(section, path=path, is_frenet=True)

    # Clip surplus turns and taper the tip to just above the root radius.
    # A small overlap below the bearing face ensures head/stud fusion.
    envelope = z_cylinder(major + 0.001, stud_length-TIP_LEAD+0.02,
                          HEAD_HEIGHT-0.02)
    tip = Cone(major+0.001, root+0.08, TIP_LEAD,
               align=(Align.CENTER, Align.CENTER, Align.MIN)).moved(
                   Location((0, 0, HEAD_HEIGHT+stud_length-TIP_LEAD)))
    envelope = envelope + tip
    core = z_cylinder(root, stud_length+0.02, HEAD_HEIGHT-0.02)
    # Clip the helical ridge before fusing the solid core. Intersecting an
    # already-fused long helix/core can lose the inner material in OCCT.
    stud = (ridge & envelope).fuse(core & envelope)

    head_radius = head_diameter/2
    head = z_cylinder(head_radius, HEAD_HEIGHT)
    head = chamfer(head.edges().filter_by(GeomType.CIRCLE), length=0.35)
    for i in range(16):
        angle = 2*pi*(i+0.5)/16
        cutter = z_cylinder(head_radius*.11, HEAD_HEIGHT+2, -1).moved(
            Location((head_radius*1.055*cos(angle), head_radius*1.055*sin(angle), 0)))
        head = head - cutter
    # Blind round dimples are robust to font availability and identify loose B.
    mark_x, mark_r = (6, .7) if head_diameter == 20 else (head_radius*.7, .55)
    for x in ([mark_x] if marks == 1 else [-mark_x, mark_x]):
        head = head - z_cylinder(mark_r, 0.6, HEAD_HEIGHT-0.6).moved(Location((x, 0, 0)))

    screw = (head + stud).clean()
    screw.label = f'tripod_fit_{variant.upper()}_quarter_20_RH_d{major_diameter:.2f}_stud{stud_length:g}mm'
    return screw


def make_layout():
    a = make_screw('a').moved(Location((-14, 0, 0)))
    b = make_screw('b').moved(Location((14, 0, 0)))
    return Compound(label='tripod_fit_A_one_dimple_B_two_dimples', children=[a, b])
