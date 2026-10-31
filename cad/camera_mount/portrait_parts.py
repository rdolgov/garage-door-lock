"""Portrait-only replacement carrier; existing rail clip/side arm stay unchanged."""
from build123d import *
from cadgen.assembly import AssemblyHelper
from nexigo_parts import (make_clip, make_arm, arm_print_pose, make_platform_local,
    platform_installed_pose, camera_envelope_local, LOCAL_PIVOT, PLATE_W, PLATE_D,
    PLATE_T, LUG_W, PIVOT_BORE, PIVOT_X, PIVOT_Y, PIVOT_Z, DEFAULT_PITCH,
    box, y_cylinder)
from pod_parts import paint

SEAT_Y = -25.0
ROLL_DEGREES = 90.0
GUSSET_T = 4.0
KNOB_CLEARANCE_D = 13.0


def socket_local_pose():
    """Camera origin/seat; +90 roll leaves its optical +X direction unchanged."""
    return Pos(0, SEAT_Y, 0)*Rot(ROLL_DEGREES, 0, 0)


def make_portrait_platform_local():
    # Inherit only the proven camera-seat plate/slot/tie slots, without its lug.
    original = make_platform_local()
    slab = box(PLATE_W+2, PLATE_D+2, PLATE_T, z=-PLATE_T)
    seat = socket_local_pose()*original.intersect(slab)
    # Horizontal upper deck ends at the vertical camera face, clear of its base.
    deck_depth = PLATE_D/2-SEAT_Y
    deck = Pos(0, (PLATE_D/2+SEAT_Y)/2, -PLATE_T)*extrude(
        RectangleRounded(PLATE_W, deck_depth, 4), amount=PLATE_T)
    # Open trough behind the camera slot admits the existing 12 mm knob/driver.
    access = y_cylinder(KNOB_CLEARANCE_D/2, 80, 0, 10, -5.7).fuse(
        y_cylinder(KNOB_CLEARANCE_D/2, 80, 0, 10, 5.7),
        box(KNOB_CLEARANCE_D, 80, 11.4, y=10, z=-5.7))
    deck = deck.cut(access)
    px, py, pz = LOCAL_PIVOT
    # Same bearing crown/width and bore; keep the neck solid rather than
    # sealing the old horizontal platform's unused shallow tie-slot relief.
    lug = box(20, LUG_W, 12.2, px, py, pz).fuse(y_cylinder(9, LUG_W, px, py, pz))
    # Two external ribs support the seat/deck corner, outside the knob channel.
    ribs = []
    for x in (-25, 25):
        profile = Plane.YZ*Polygon((SEAT_Y+PLATE_T-.2, -.2),
            (SEAT_Y+PLATE_T-.2, 18), (4, -.2), align=None)
        ribs.append(Pos(x, 0, 0)*extrude(profile, amount=GUSSET_T/2, both=True))
    body = seat.fuse(deck, lug, *ribs)
    body = body.cut(y_cylinder(PIVOT_BORE/2, 40, px, py, pz))
    # Keep the original M5x35: its outboard tip enters this blind well rather
    # than the camera base. A 2.4 mm web remains behind the camera-seat face.
    body = body.cut(y_cylinder(3.0, 3.9, px, -20.65, pz))
    return paint(body, 'portrait_carrier_vertical_tripod_seat_same_m5_lug', '#E97824')


def portrait_print_pose():
    # Broad camera seat face lies at Z0; attached deck/lug rise behind it.
    return Pos(0, 0, -SEAT_Y)*Rot(90, 0, 0)


def make_portrait_platform():
    return portrait_print_pose()*make_portrait_platform_local()


def make_portrait_assembly(pitch=DEFAULT_PITCH, include_camera=False):
    asm = AssemblyHelper('portrait_camera_existing_50mm_clip_and_side_arm')
    clip = asm.add(make_clip(), 'existing_50mm_clip')
    arm = asm.add(make_arm(), 'existing_side_arm')
    asm.connect(asm.rigid_frame(clip, 'arm_root_installed_frame', Location()),
        asm.rigid_frame(arm, 'arm_root_print_frame', arm_print_pose()),
        relation='rigid', label='unchanged_two_m4_keyed_dock')
    carrier = asm.add(make_portrait_platform(), 'new_portrait_carrier_only_reprint')
    installed = platform_installed_pose(pitch)
    asm.connect(asm.rigid_frame(arm, 'existing_m5_pitch_frame',
        installed*Pos(*LOCAL_PIVOT)),
        asm.rigid_frame(carrier, 'portrait_m5_pitch_frame',
            portrait_print_pose()*Pos(*LOCAL_PIVOT)),
        relation='rigid', label='unchanged_m5_pitch_lug_and_bore')
    if include_camera:
        webcam = asm.add(camera_envelope_local(), 'unmeasured_camera_rolled_90_degrees')
        asm.connect(asm.rigid_frame(carrier, 'portrait_tripod_socket',
            installed*socket_local_pose()),
            asm.rigid_frame(webcam, 'camera_socket_origin', Location()),
            relation='rigid', label='quarter20_seat_with_90_degree_optical_roll')
    return asm.build()
