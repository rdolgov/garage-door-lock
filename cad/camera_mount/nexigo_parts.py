"""NexiGo side arm: past long +X plate end; camera looks perpendicular (+Y/down)."""
from math import radians, cos, sin, atan2, degrees, hypot
from build123d import *
from cadgen.assembly import AssemblyHelper
from modular_parts import make_housing_adapter, SWAP_X, HOUSING_BACK_Z
from pushon_parts import make_pushon_clip, RECEIVER_BACK_Y, DOCK_CENTER_Z
from pod_parts import paint

CONTACT_OPENING = 50.0
ROOT_Y = RECEIVER_BACK_Y-HOUSING_BACK_Z   # adapter outer bearing face -16
OUTREACH = 75.0  # beyond the X=55 end of the 110 mm plate, not from its front
LONG_EDGE_X = 55.0
SOCKET_X = LONG_EDGE_X+OUTREACH
SOCKET_Y = -75.0  # nominal 45-degree socket setback into the garage
PIVOT_X = SOCKET_X
PIVOT_Y = SOCKET_Y-18*(cos(radians(45))+sin(radians(45)))
PIVOT_Z = DOCK_CENTER_Z
DEFAULT_PITCH = 45.0
PLATE_W, PLATE_D, PLATE_T = 60.0, 44.0, 6.0
LOCAL_PIVOT = (-18.0, 0.0, -18.0)
SLOT_W, SLOT_L = 6.6, 18.0
FORK_GAP, LUG_W, EAR_T = 16.0, 14.8, 4.0
PIVOT_BORE = 5.5
BEAM_W, BEAM_H = 12.0, 14.0
ARM_FLOOR_Z = PIVOT_Z-23.0


def box(w, d, h, x=0, y=0, z=0):
    return Pos(x,y,z)*Box(w,d,h,align=(Align.CENTER,Align.CENTER,Align.MIN))


def y_cylinder(radius, length, x=0, y=0, z=0):
    return Pos(x,y,z)*Rot(90,0,0)*Cylinder(radius,length,
        align=(Align.CENTER,Align.CENTER,Align.CENTER))


def x_cylinder(radius, length, x=0, y=0, z=0):
    return Pos(x,y,z)*Rot(0,90,0)*Cylinder(radius,length,
        align=(Align.CENTER,Align.CENTER,Align.CENTER))


def diagonal_beam(start, end):
    dx,dy=end[0]-start[0],end[1]-start[1]
    profile=SlotOverall(hypot(dx,dy)+BEAM_W,BEAM_W,
                        rotation=degrees(atan2(dy,dx)))
    return Pos((start[0]+end[0])/2,(start[1]+end[1])/2,ARM_FLOOR_Z)*extrude(profile,amount=BEAM_H)


def make_clip():
    return paint(make_pushon_clip('loose',track_width=CONTACT_OPENING),
                 'nexigo_50mm_contact_clip_65mm_along_track','#536779')


def make_arm_installed():
    foot=Pos(0,ROOT_Y,DOCK_CENTER_Z)*Rot(-90,0,0)*make_housing_adapter()
    # Backing extends to the flat underside; both M4 driver wells remain open.
    backing=box(110,8.2,33,y=ROOT_Y-4,z=ARM_FLOOR_Z)
    backing=backing.cut(*[y_cylinder(5,14,x,ROOT_Y-4,DOCK_CENTER_Z) for x in SWAP_X])
    plinth=box(110,12,1.1,y=ROOT_Y-2,z=ARM_FLOOR_Z)
    rails=[diagonal_beam((-38,ROOT_Y-4),(PIVOT_X-7,PIVOT_Y)),
           diagonal_beam((0,ROOT_Y-4),(PIVOT_X-14,PIVOT_Y))]
    pedestal=box(28,24,8,x=PIVOT_X,y=PIVOT_Y,z=ARM_FLOOR_Z)
    ears=[]
    for side in (-1,1):
        ex=PIVOT_X+side*(FORK_GAP/2+EAR_T/2)
        ears.append(box(EAR_T,20,20,x=ex,y=PIVOT_Y,z=PIVOT_Z-20))
        ears.append(x_cylinder(10,EAR_T,ex,PIVOT_Y,PIVOT_Z))
    body=foot.fuse(backing,plinth,pedestal,*rails,*ears)
    cuts=[x_cylinder(PIVOT_BORE/2,40,PIVOT_X,PIVOT_Y,PIVOT_Z)]
    # Leave this mating backing solid: the docked receiver occludes the former
    # blind root tie bores. Use the platform slots and upper clip tether holes.
    return paint(body.cut(*cuts),'nexigo_side_arm_75mm_past_long_plate_end','#536779')


def arm_print_pose():
    # Broad beam undersides on bed; root dock and pitch fork grow upward.
    return Pos(0,0,-ARM_FLOOR_Z)


def make_arm():
    return arm_print_pose()*make_arm_installed()


def make_platform_local():
    plate=Pos(0,0,-PLATE_T)*extrude(RectangleRounded(PLATE_W,PLATE_D,4),amount=PLATE_T)
    px,py,pz=LOCAL_PIVOT
    lug=box(20,LUG_W,12.2,px,py,pz)
    crown=y_cylinder(9,LUG_W,px,py,pz)
    body=plate.fuse(lug,crown)
    slot=Pos(0,0,-PLATE_T-1)*extrude(SlotOverall(SLOT_L,SLOT_W,rotation=90),amount=PLATE_T+2)
    bore=y_cylinder(PIVOT_BORE/2,32,px,py,pz)
    # Cable tie slots stay outside the socket washer land.
    ties=[]
    for x in (-23,23):
        ties.append(Pos(x,0,-PLATE_T-1)*extrude(SlotOverall(12,3.4,rotation=90),amount=PLATE_T+2))
    return paint(body.cut(slot,bore,*ties),'nexigo_tripod_platform_slotted_6p6mm','#E97824')


def platform_print_pose():
    # Broad camera seat face on bed; hinge lug rises above it.
    return Rot(180,0,0)


def make_platform():
    return platform_print_pose()*make_platform_local()


def platform_installed_pose(pitch=DEFAULT_PITCH):
    return Pos(PIVOT_X,PIVOT_Y,PIVOT_Z)*Rot(0,0,90)*Rot(0,pitch,0)*Pos(*[-n for n in LOCAL_PIVOT])


def camera_envelope_local():
    """Unmeasured illustration only. Socket origin, camera faces +X."""
    base=box(38,64,16)
    neck=Pos(0,0,15.9)*Cylinder(8,10.2,align=(Align.CENTER,Align.CENTER,Align.MIN))
    head=box(30,110,34,z=26)
    lens=Pos(16,0,43)*Rot(0,90,0)*Cylinder(10,3,
        align=(Align.CENTER,Align.CENTER,Align.CENTER))
    body=paint(base.fuse(neck,head),'UNMEASURED_N60_CAMERA_ENVELOPE_NOT_FOR_PRINT','#292F35')
    lens=paint(lens,'ILLUSTRATIVE_LENS_AXIS_PLUS_X','#50B5CA')
    return Compound(label='N60_ILLUSTRATIVE_UNMEASURED_WEBCAM',children=[body,lens])


def optical_ray(pitch=DEFAULT_PITCH):
    pose=platform_installed_pose(pitch)
    origin=(pose*Location((18,0,43))).position
    a=radians(pitch)
    return origin, Vector(0,cos(a),-sin(a))


def make_assembly(pitch=DEFAULT_PITCH,include_camera=False):
    asm=AssemblyHelper('nexigo_side_arm_beyond_long_X_plate_aim_perpendicular')
    clip=asm.add(make_clip(),'50mm_rail_clip_fixed_root')
    arm=asm.add(make_arm(),'removable_75mm_arm')
    asm.connect(asm.rigid_frame(clip,'arm_root_installed_frame',Location()),
                asm.rigid_frame(arm,'arm_root_print_frame',arm_print_pose()),
                relation='rigid',label='two_m4_keyed_modular_dock')
    platform=asm.add(make_platform(),'adjustable_tripod_platform')
    pose=platform_installed_pose(pitch)
    asm.connect(asm.rigid_frame(arm,'pitch_axis_installed_pose',
                               Pos(PIVOT_X,PIVOT_Y,PIVOT_Z)*Rot(0,0,90)*Rot(0,pitch,0)),
                asm.rigid_frame(platform,'pitch_axis_print_frame',
                    platform_print_pose()*Pos(*LOCAL_PIVOT)),
                relation='rigid',label='m5_pitch_bolt_static_pose')
    if include_camera:
        camera=asm.add(camera_envelope_local(),'unmeasured_webcam_for_orientation_only')
        asm.connect(asm.rigid_frame(platform,'socket_seat_and_yaw',pose),
                    asm.rigid_frame(camera,'illustrative_socket_seat',Location()),
                    relation='rigid',label='quarter_20_tripod_socket_contact')
    return asm.build()
