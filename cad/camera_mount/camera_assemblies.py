"""Named source mates, with yaw/pitch poses about the actual M5 axes."""
from build123d import *
from cadgen.assembly import AssemblyHelper
from pod_parts import *
from track_parts import *

YAW_GAP=.4
REVIEW_YAW=0.0
REVIEW_PITCH=0.0

def make_pod(include_boards=True):
    asm=AssemblyHelper('camera_zero2w_pod')
    base=asm.add(make_pod_base(),'pod_base')
    lid=asm.add(make_pod_lid(),'camera_lid')
    asm.connect(asm.rigid_frame(base,'cover_outer_plane',Location((0,0,CASE_D+LID_T),(180,0,0))),
                asm.rigid_frame(lid,'cover_print_face',Location()),relation='rigid',label='cover_registration')
    hinge=asm.add(make_rear_hinge(),'rear_pitch_hinge')
    asm.connect(asm.rigid_frame(base,'rear_face',Location((0,0,0),(180,0,0))),
                asm.rigid_frame(hinge,'hinge_foot',Location()),relation='rigid',label='bolted_rear_hinge')
    if include_boards:
        for item in board_envelopes():
            asm.add(item,item.label)
    return asm.build()

def make_gimbal(yaw=0,pitch=0,include_boards=True):
    asm=AssemblyHelper('screw_locked_pan_tilt_pod')
    arm=asm.add(arm_in_place(),'pan_arm')
    fork=asm.add(make_pan_tilt_fork(),'yaw_fork')
    root=asm.revolute_frame(arm,'yaw_axis',Axis((0,28,-10+YAW_GAP),(0,0,1)))
    moving=asm.rigid_frame(fork,'yaw_seat',Location())
    asm.revolute(root,moving,angle=yaw%360,label='m5_yaw_pivot')
    pod=asm.add(make_pod(include_boards),'camera_pod')
    # Rigid pose of adjustable pitch joint. Coaxial X axes; optical +Z points forward +Y at pitch=0.
    fixed=asm.rigid_frame(fork,'pitch_axis_pose',fork.location*Location((0,0,FORK_PIVOT_Z),(-90+pitch,0,0)))
    moving=asm.rigid_frame(pod,'pitch_axis_in_pod',Location((0,0,-HINGE_PIVOT_Z)))
    asm.connect(fixed,moving,relation='rigid',label='m5_pitch_pivot_static_pose')
    return asm.build()

def make_track_mount(yaw=REVIEW_YAW,pitch=REVIEW_PITCH,include_reference=True,include_boards=True):
    head=AssemblyHelper('external_lip_camera_mount')
    front=head.add(make_front_jaw(),'front_track_jaw')
    rear=head.add(make_rear_jaw(),'rear_track_jaw')
    head.connect(head.rigid_frame(front,'nominal_rear_jaw_pose',Location((0,0,-JAW_GAP-JAW_T))),
                 head.rigid_frame(rear,'rear_jaw_print_face',Location()),relation='rigid',label='adjustable_clamp_gap')
    gimbal=head.add(make_gimbal(yaw,pitch,include_boards),'aiming_pod')
    head.connect(head.rigid_frame(front,'arm_mount_plane',Location((ARM_X,0,JAW_T),(90,0,0))),
                 head.rigid_frame(gimbal,'arm_rear_face',Location()),relation='rigid',label='removable_arm_m4')
    result=AssemblyHelper('garage_track_ai_camera_prototype')
    result.add(Rot(-90,0,0)*head.build(),'track_mount')
    if include_reference:
        result.add(illustrative_flange(),'illustrative_flat_lip_not_measured_track')
        for y in (0,-3):
            pad=box_at(BITE,1,52,x=-BITE/2,y=y,z=-26)
            result.add(paint(pad,'illustrative_1mm_padding','#55595C'),'contact_padding_'+str(y).replace('-','rear'))
    return result.build()

def make_exploded():
    # Static layout for assembly review; placements are explicit, not an animated motion study.
    asm=AssemblyHelper('camera_mount_parts_review')
    placements=[(make_front_jaw(),(-115,-20,0),'front_track_jaw'),
                (make_rear_jaw(),(-115,65,0),'rear_track_jaw'),
                (make_pan_arm(),(-25,0,0),'pan_arm'),
                (make_pan_tilt_fork(),(-25,70,0),'yaw_fork'),
                (make_rear_hinge(),(30,80,0),'rear_pitch_hinge'),
                (make_pod_base(),(70,0,0),'pod_base_open'),
                (make_pod_lid(),(70,-70,0),'camera_lid_inside_up'),
                (make_fit_gauge(),(-100,-95,0),'nominal_lip_fit_gauge')]
    for shape,pose,name in placements:
        asm.add(Pos(*pose)*shape,name)
    return asm.build()
