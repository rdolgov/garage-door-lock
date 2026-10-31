"""Offset camera support. mm; track +Z, open track side +Y, outreach -Y.

The arm and its root foot are authored in installed coordinates. The carrier
is authored at its receiver back plane Z=0, with its X-axis pivot at Z=-12.
No physical fit, spring retention, structural load or print strength is implied.
"""
from math import radians, sin, cos
from build123d import *
from cadgen.assembly import AssemblyHelper
from pod_parts import paint, CAM_LENS_Y, CAM_FRONT_Z
from modular_parts import (make_housing_adapter, make_clip_receiver,
                           make_housing_module, SWAP_X, HOUSING_BACK_Z)
from pushon_parts import make_pushon_clip, RECEIVER_BACK_Y, DOCK_CENTER_Z

DEFAULT_LENS_OFFSET = 55.0
DEFAULT_DOWN_ANGLE = 55.0
PIVOT_Z = DOCK_CENTER_Z
CARRIER_PIVOT_LOCAL_Z = -12.0
CARRIER_LUG_W = 14.8
FORK_GAP = 16.0
FORK_EAR_T = 4.0
PIVOT_BORE_D = 5.5
RAIL_CENTER_X = 60.0
RAIL_T = 8.0
RAIL_H = 14.0
CROSSBAR_W = 2*(RAIL_CENTER_X+RAIL_T/2)
ROOT_OUTER_Y = RECEIVER_BACK_Y-HOUSING_BACK_Z
ROOT_RAIL_Y = ROOT_OUTER_Y-3.0
ROOT_RAIL_Z = DOCK_CENTER_Z
FORK_BASE_ABOVE_AXIS = 22.0
FORK_BASE_T = 6.0
FORK_Y_DEPTH = 20.0
LENS_LOCAL_Z = HOUSING_BACK_Z+CAM_FRONT_Z+7.98


def _box(w, d, h, x=0, y=0, z=0):
    return Pos(x,y,z)*Box(w,d,h,align=(Align.CENTER,Align.CENTER,Align.MIN))


def _y_bore(d, length, x, y, z):
    return Pos(x,y,z)*Rot(-90,0,0)*Cylinder(d/2,length,
        align=(Align.CENTER,Align.CENTER,Align.CENTER))


def _x_bore(d, length, x, y, z):
    return Pos(x,y,z)*Rot(0,90,0)*Cylinder(d/2,length,
        align=(Align.CENTER,Align.CENTER,Align.CENTER))


def pitch_rotation(down_angle=DEFAULT_DOWN_ANGLE):
    """Native optical +Z becomes world (0,cos(down),-sin(down))."""
    return Rot(-90-down_angle,0,0)


def pivot_y(lens_offset_mm=DEFAULT_LENS_OFFSET, down_angle=DEFAULT_DOWN_ANGLE):
    a=radians(-90-down_angle)
    lens_from_pivot_y=CAM_LENS_Y*cos(a)-(LENS_LOCAL_Z-CARRIER_PIVOT_LOCAL_Z)*sin(a)
    return RECEIVER_BACK_Y-lens_offset_mm-lens_from_pivot_y


def carrier_pose(lens_offset_mm=DEFAULT_LENS_OFFSET, down_angle=DEFAULT_DOWN_ANGLE):
    # Lens offset specifies the arm designed for the nominal 55-degree pose.
    # Adjustment changes only carrier rotation, never the printed arm or pivot.
    return (Pos(0,pivot_y(lens_offset_mm,DEFAULT_DOWN_ANGLE),PIVOT_Z)
            *pitch_rotation(down_angle)*Pos(0,0,-CARRIER_PIVOT_LOCAL_Z))


def make_offset_arm(lens_offset_mm=DEFAULT_LENS_OFFSET, down_angle=DEFAULT_DOWN_ANGLE):
    """One-piece paired-rail cantilever with an inverted/hanging M5 fork."""
    py=pivot_y(lens_offset_mm,down_angle)
    foot=Pos(0,ROOT_OUTER_Y,DOCK_CENTER_Z)*Rot(-90,0,0)*make_housing_adapter()
    backing=_box(CROSSBAR_W,8.2,20,y=ROOT_OUTER_Y-4,z=DOCK_CENTER_Z-10)
    # Backing clears bolt heads, washers and driver; adapter bearing face stays intact.
    backing=backing.cut(*[_y_bore(10,14,x,ROOT_OUTER_Y-4,DOCK_CENTER_Z) for x in SWAP_X])
    end_z=PIVOT_Z+FORK_BASE_ABOVE_AXIS+FORK_BASE_T/2
    rail_points=[(ROOT_RAIL_Y,ROOT_RAIL_Z-RAIL_H/2),
                 (ROOT_RAIL_Y,ROOT_RAIL_Z+RAIL_H/2),
                 (py,end_z+RAIL_H/2),(py,end_z-RAIL_H/2)]
    rail_profile=Plane.YZ*Polygon(*rail_points,align=None)
    gusset_profile=Plane.YZ*Polygon((ROOT_OUTER_Y-.1,DOCK_CENTER_Z-14),
                                   (ROOT_OUTER_Y-.1,DOCK_CENTER_Z+14),
                                   (ROOT_OUTER_Y-32,DOCK_CENTER_Z+7),align=None)
    rails=[]
    for side in (-1,1):
        rails.append(Pos(side*RAIL_CENTER_X,0,0)*extrude(rail_profile,amount=RAIL_T/2,both=True,dir=(1,0,0)))
        rails.append(Pos(side*RAIL_CENTER_X,0,0)*extrude(gusset_profile,amount=RAIL_T/2,both=True,dir=(1,0,0)))
    top=_box(CROSSBAR_W,FORK_Y_DEPTH,FORK_BASE_T,y=py,z=PIVOT_Z+FORK_BASE_ABOVE_AXIS)
    ears=[]
    for side in (-1,1):
        x=side*(FORK_GAP/2+FORK_EAR_T/2)
        web=_box(FORK_EAR_T,FORK_Y_DEPTH,FORK_BASE_ABOVE_AXIS+.2,x,py,PIVOT_Z)
        crown=Pos(x,py,PIVOT_Z)*Rot(0,90,0)*Cylinder(10,FORK_EAR_T,
            align=(Align.CENTER,Align.CENTER,Align.CENTER))
        ears.extend((web,crown))
    body=foot.fuse(backing,top,*rails,*ears)
    cuts=[_x_bore(PIVOT_BORE_D,40,0,py,PIVOT_Z)]
    # Two lateral cord holes are clear of the M4 axes and center viewing corridor.
    cuts.extend(_y_bore(4,14,x,ROOT_OUTER_Y-4,DOCK_CENTER_Z) for x in (-32,32))
    return paint(body.cut(*cuts),'offset_twin_rail_arm_hanging_m5_fork','#536779')


def make_offset_carrier():
    """Unchanged keyed receiver plus a central 14.8mm-wide rear pitch lug."""
    receiver=make_clip_receiver(attachment_holes=False)
    lug=_box(CARRIER_LUG_W,18,12.1,z=CARRIER_PIVOT_LOCAL_Z)
    crown=Pos(0,0,CARRIER_PIVOT_LOCAL_Z)*Rot(0,90,0)*Cylinder(9,CARRIER_LUG_W,
        align=(Align.CENTER,Align.CENTER,Align.CENTER))
    body=receiver.fuse(lug,crown)
    return paint(body.cut(_x_bore(PIVOT_BORE_D,32,0,0,CARRIER_PIVOT_LOCAL_Z)),
                 'offset_keyed_receiver_pitch_carrier','#E97824')


def make_offset_assembly(lens_offset_mm=DEFAULT_LENS_OFFSET,
                         down_angle=DEFAULT_DOWN_ANGLE,include_boards=True):
    asm=AssemblyHelper('track53_offset_backlooking_camera')
    clip=asm.add(make_pushon_clip('standard',track_width=53),'track53_friction_clip')
    arm=asm.add(make_offset_arm(lens_offset_mm,DEFAULT_DOWN_ANGLE),'offset_arm')
    # Arm's root foot is already authored in the exact original housing-adapter pose.
    asm.connect(asm.rigid_frame(clip,'root_arm_installed_frame',Location()),
                asm.rigid_frame(arm,'root_arm_frame',Location()),
                relation='rigid',label='two_m4_keyed_root_dock')
    carrier=asm.add(make_offset_carrier(),'pitch_carrier')
    installed=carrier_pose(lens_offset_mm,down_angle)
    # Explicit static pose from the two named horizontal M5 axis datums.
    fixed=asm.rigid_frame(arm,'m5_pitch_installed_pose',
        installed*Location((0,0,CARRIER_PIVOT_LOCAL_Z)))
    moving=asm.rigid_frame(carrier,'m5_carrier_axis',Location((0,0,CARRIER_PIVOT_LOCAL_Z)))
    asm.connect(fixed,moving,relation='rigid',label='m5_pitch_static_pose')
    housing=asm.add(make_housing_module(include_boards),'removable_electronics_module')
    asm.connect(asm.rigid_frame(carrier,'housing_rear_datum',
                    carrier.location*Location((0,0,HOUSING_BACK_Z))),
                asm.rigid_frame(housing,'housing_back_plane',Location()),
                relation='rigid',label='two_m4_camera_module_swap_dock')
    return asm.build()
