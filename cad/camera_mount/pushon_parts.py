"""72 mm outside-track fit prototype. U cross-section XY, track axis +Z."""
from build123d import *
from cadgen.assembly import AssemblyHelper
from pod_parts import paint
from modular_parts import make_clip_receiver, make_housing_module, SWAP_X, HOUSING_BACK_Z

TRACK_OUTSIDE_W = 72.0
CLIP_LENGTH = 65.0
HARD_CAVITY_W = 72.4
WALL = 2.4
SPINE_W = 110.0
SPINE_D = 5.1
GRIP_REACH = 24.0  # provisional external engagement; actual track depth is not measured
BAND = 12.0
ROOT_R = 2.5
ENTRY_FLARE = 1.0
ENTRY_START_Y = 20.0
TIP_R = WALL/2
RIB_Y, RIB_HALF_LENGTH = 16.5, 2.5
UPPER_RAMP_ROOT_Z = CLIP_LENGTH-BAND-GRIP_REACH
RECEIVER_BACK_Y = -5.0
DOCK_CENTER_Z = CLIP_LENGTH/2
CONTACT_SPANS = {'loose':72.0,'standard':71.6,'tight':71.2}

def arm_profile(contact_span,hard_cavity_w=HARD_CAVITY_W):
    projection=(hard_cavity_w-contact_span)/2
    assert 0 < projection < WALL
    pieces=[]
    for side in (-1,1):
        inner=hard_cavity_w/2
        outer=inner+WALL
        points=[(side*inner,-.1),(side*outer,-.1),
                (side*outer,ENTRY_START_Y),(side*(outer+ENTRY_FLARE),GRIP_REACH-TIP_R),
                (side*(inner+ENTRY_FLARE),GRIP_REACH-TIP_R),(side*inner,ENTRY_START_Y)]
        arm=Polygon(*points,align=None)
        tip=Pos(side*((inner+outer)/2+ENTRY_FLARE),GRIP_REACH-TIP_R)*Circle(TIP_R)
        # Contact bulges remain on the outside-gripping faces; they are not retention hooks.
        rib=Pos(side*inner,RIB_Y)*Ellipse(projection,RIB_HALF_LENGTH)
        root_square=Pos(side*(outer+ROOT_R/2),ROOT_R/2)*Rectangle(ROOT_R,ROOT_R)
        root_round=Pos(side*(outer+ROOT_R),ROOT_R)*Circle(ROOT_R)
        pieces.append(arm+tip+rib+(root_square-root_round))
    return pieces[0]+pieces[1]

def make_fit_sample(variant='standard',track_width=TRACK_OUTSIDE_W):
    hard_width=track_width+.4
    contact_span=CONTACT_SPANS[variant]+track_width-TRACK_OUTSIDE_W
    profile=arm_profile(contact_span,hard_width)
    # Positive amount along global Z regardless of mirrored sketch normal.
    arms=extrude(profile,amount=BAND,dir=(0,0,1))
    width=hard_width+2*WALL+2*ROOT_R
    bridge=extrude(Pos(0,-SPINE_D/2)*RectangleRounded(width,SPINE_D,1.2),amount=BAND)
    return paint(bridge.fuse(arms),'track_fit_sample_'+variant,'#E97824')

def make_pushon_clip(variant='standard',track_width=TRACK_OUTSIDE_W):
    contact_span=CONTACT_SPANS[variant]+track_width-TRACK_OUTSIDE_W
    profile=arm_profile(contact_span,track_width+.4)
    lower=extrude(profile,amount=BAND,dir=(0,0,1))
    all_arms=extrude(profile,amount=CLIP_LENGTH,dir=(0,0,1))
    ramp=Plane.YZ*Polygon((-.2,UPPER_RAMP_ROOT_Z-.2),
                          (GRIP_REACH+.2,CLIP_LENGTH-BAND+.2),
                          (GRIP_REACH+.2,CLIP_LENGTH),(-.2,CLIP_LENGTH),align=None)
    ramp_solid=extrude(ramp,amount=SPINE_W,both=True)
    upper=all_arms.intersect(ramp_solid)
    spine=extrude(Pos(0,-SPINE_D/2)*RectangleRounded(SPINE_W,SPINE_D,1.2),amount=CLIP_LENGTH)
    receiver=Pos(0,RECEIVER_BACK_Y,DOCK_CENTER_Z)*Rot(90,0,0)*make_clip_receiver(attachment_holes=False)
    body=spine.fuse(lower,upper,receiver)
    cuts=[]
    # Blind wells give screw tips tolerance room while retaining a 2 mm spine wall.
    for x in SWAP_X:
        cuts.append(Pos(x,-6,DOCK_CENTER_Z)*Rot(-90,0,0)*Cylinder(2.4,4,align=(Align.CENTER,Align.CENTER,Align.MIN)))
    # Tether points outside the 72 mm track span and above the receiver footprint.
    for x in (-47,47):
        cuts.append(Pos(x,-7,60)*Rot(-90,0,0)*Cylinder(2.5,9,align=(Align.CENTER,Align.CENTER,Align.MIN)))
    return paint(body.cut(*cuts),'pushon_track_clip_'+variant,'#536779')

def make_pushon_assembly(variant='standard',separation=0,track_width=TRACK_OUTSIDE_W):
    asm=AssemblyHelper('track72_pushon_modular_camera')
    clip=asm.add(make_pushon_clip(variant,track_width),'track_clip_integrated_receiver')
    housing=asm.add(make_housing_module(),'removable_electronics_module')
    pose=Location((0,RECEIVER_BACK_Y-HOUSING_BACK_Z-separation,DOCK_CENTER_Z),(90,0,0))
    asm.connect(asm.rigid_frame(clip,'housing_back_pose',pose),
                asm.rigid_frame(housing,'housing_back',Location()),relation='rigid',label='two_external_m4_attachment')
    return asm.build()

def make_fit_samples_review(track_width=TRACK_OUTSIDE_W):
    asm=AssemblyHelper('track72_fit_samples_contact_span')
    spacing=track_width+23
    for offset,variant in zip((-spacing,0,spacing),('loose','standard','tight')):
        asm.add(Pos(offset,0,0)*make_fit_sample(variant,track_width),'fit_'+variant)
    return asm.build()
