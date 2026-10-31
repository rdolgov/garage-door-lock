"""Interchangeable clip receiver / housing adapter. mm; print face XY at Z0."""
from build123d import *
from cadgen.assembly import AssemblyHelper
from pod_parts import (paint, box_at, hole, hex_cut, HINGE_HOLES, CASE_D, LID_T,
                       make_pod_base, make_pod_lid, board_envelopes)

DOCK_W, DOCK_H = 110.0, 44.0
ADAPTER_T, RECEIVER_T = 4.0, 7.0
SWAP_X = (-49.0,49.0)
KEY_W, KEY_H, KEY_D = 30.0,20.0,1.2
KEY_CLEARANCE, POCKET_D = .2,1.5
M3_HEAD_D, M3_HEAD_DEPTH = 6.5,2.0
M4_NUT_AF, M4_NUT_POCKET_D = 7.3,3.5
M4_NUT_POCKET_Z = 1.5
HOUSING_BACK_Z = ADAPTER_T+RECEIVER_T

def make_housing_adapter():
    # Flat housing face on bed; all recesses open upward on the mating face.
    body=extrude(RectangleRounded(DOCK_W,DOCK_H,4),amount=ADAPTER_T)
    pocket=Pos(0,0,ADAPTER_T-POCKET_D)*extrude(RectangleRounded(KEY_W+2*KEY_CLEARANCE,KEY_H+2*KEY_CLEARANCE,2+KEY_CLEARANCE),amount=POCKET_D+1)
    cuts=[pocket]+[hole(3.4,ADAPTER_T+2,x,y) for x,y in HINGE_HOLES]
    cuts += [hole(M3_HEAD_D,M3_HEAD_DEPTH+1,x,y,ADAPTER_T-M3_HEAD_DEPTH) for x,y in HINGE_HOLES]
    cuts += [hole(4.5,ADAPTER_T+2,x,0) for x in SWAP_X]
    return paint(body.cut(*cuts),'housing_adapter_external_m4_ears','#E97824')

def make_clip_receiver(attachment_holes=True):
    body=extrude(RectangleRounded(DOCK_W,DOCK_H,4),amount=RECEIVER_T)
    key=Pos(0,0,RECEIVER_T-.1)*extrude(RectangleRounded(KEY_W,KEY_H,2),amount=KEY_D+.1)
    body=body.fuse(key)
    cuts=[]
    if attachment_holes:
        cuts += [hole(3.4,RECEIVER_T+2,x,y) for x,y in HINGE_HOLES]
        cuts += [hole(M3_HEAD_D,M3_HEAD_DEPTH+1,x,y,RECEIVER_T-M3_HEAD_DEPTH) for x,y in HINGE_HOLES]
    cuts += [hole(4.5,RECEIVER_T+2,x,0) for x in SWAP_X]
    for x in SWAP_X:
        cuts.append(hex_cut(M4_NUT_AF,M4_NUT_POCKET_D,x,0,M4_NUT_POCKET_Z))
        # Side loading: nuts cannot fall toward the housing or track through the faces.
        # Keep them temporarily in place while the first screw is inserted.
        sign=1 if x>0 else -1
        outside=sign*(DOCK_W/2+1)
        cuts.append(box_at(abs(outside-x),M4_NUT_AF,M4_NUT_POCKET_D,
                           x=(x+outside)/2,z=M4_NUT_POCKET_Z))
    return paint(body.cut(*cuts),'clip_receiver_keyed_captive_m4','#536779')

def make_housing_module(include_boards=True):
    asm=AssemblyHelper('removable_electronics_housing')
    base=asm.add(make_pod_base(),'electronics_base')
    lid=asm.add(make_pod_lid(),'camera_cover')
    asm.connect(asm.rigid_frame(base,'cover_outer_plane',Location((0,0,CASE_D+LID_T),(180,0,0))),
                asm.rigid_frame(lid,'cover_print_face',Location()),relation='rigid',label='cover_to_housing')
    adapter=asm.add(make_housing_adapter(),'housing_adapter')
    asm.connect(asm.rigid_frame(base,'rear_mount_plane',Location((0,0,0),(180,0,0))),
                asm.rigid_frame(adapter,'housing_contact_face',Location()),relation='rigid',label='permanent_m3_attachment')
    if include_boards:
        for shape in board_envelopes():
            asm.add(shape,shape.label)
    return asm.build()

def make_modular_bay():
    asm=AssemblyHelper('modular_camera_bay_receiver')
    receiver=asm.add(make_clip_receiver(),'clip_receiver')
    housing=asm.add(make_housing_module(),'complete_electronics_module')
    asm.connect(asm.rigid_frame(receiver,'housing_back_pose',Location((0,0,HOUSING_BACK_Z))),
                asm.rigid_frame(housing,'housing_back',Location()),relation='rigid',label='removable_m4_dock')
    return asm.build()

def make_modular_exploded():
    # Static assembly illustration; no clip profile or physical motion is simulated.
    asm=AssemblyHelper('modular_bay_exploded_review')
    asm.add(make_clip_receiver(),'receiver_one_per_clip')
    asm.add(Pos(0,0,25)*Rot(180,0,0)*make_housing_adapter(),'permanent_housing_adapter')
    asm.add(Pos(0,0,38)*make_pod_base(),'electronics_housing')
    for shape in board_envelopes()[:1]:
        asm.add(Pos(0,0,38)*shape,shape.label)
    asm.add(Pos(0,0,92)*Rot(180,0,0)*make_pod_lid(),'camera_cover')
    return asm.build()
