"""Longer B-fit prototype, spacer pack and real platform attachment views."""
from math import cos, sin, pi
from pathlib import Path
import sys
from build123d import *
from cadgen.assembly import AssemblyHelper
from tripod_screw_parts import make_screw, HEAD_HEIGHT

# Dependency is the authored platform, not a stale exported STEP.
CAMERA_MOUNT = Path(__file__).resolve().parent.parent/'camera_mount'
if str(CAMERA_MOUNT) not in sys.path:
    sys.path.insert(0, str(CAMERA_MOUNT))
from nexigo_parts import make_platform_local, PLATE_T
from pod_parts import paint

UNDER_HEAD_LENGTH = 10.0
MOUNT_HEAD_D = 12.0
SPACER_OD, SPACER_ID = 12.0, 6.6
ILLUSTRATED_SPACER = 2.0


def make_mount_screw():
    return paint(make_screw('b', stud_length=UNDER_HEAD_LENGTH,
                            head_diameter=MOUNT_HEAD_D),
                 'two_dot_B_fit_10mm_underhead_12mm_knob_PROTOTYPE','#376E9E')


def make_spacer(thickness):
    if thickness not in (1,2,3):
        raise ValueError('Use a 1, 2 or 3 mm spacer')
    ring=Cylinder(SPACER_OD/2,thickness,align=(Align.CENTER,Align.CENTER,Align.MIN))
    ring=ring-Cylinder(SPACER_ID/2,thickness,align=(Align.CENTER,Align.CENTER,Align.MIN))
    for i in range(thickness):
        angle=2*pi*i/thickness
        ring=ring-Pos(4.7*cos(angle),4.7*sin(angle),thickness-.25)*Cylinder(.4,.35,
            align=(Align.CENTER,Align.CENTER,Align.MIN))
    return paint(ring,f'spacer_{thickness}mm_{thickness}_dimples','#A4AFB8')


def make_spacer_pack():
    return Compound(label='1_2_3mm_spacer_rings_PRINT_each_once',
                    children=[Pos(x,0,0)*make_spacer(h) for x,h in ((-18,1),(0,2),(18,3))])


def make_attachment(exploded=False):
    asm=AssemblyHelper('camera_platform_screw_stack_'+('exploded' if exploded else 'assembled'))
    platform=asm.add(make_platform_local(),'platform_6mm_CAMERA_SITS_ON_TOP_Z0')
    spacer=asm.add(make_spacer(2),'2mm_spacer_under_platform')
    screw=asm.add(make_mount_screw(),'screw_FROM_BELOW_2mm_camera_projection')
    # Three fixed offsets form the exploded illustration, with the platform fixed.
    spacer_bottom=-PLATE_T-ILLUSTRATED_SPACER-(6 if exploded else 0)
    head_face=-PLATE_T-ILLUSTRATED_SPACER-(20 if exploded else 0)
    asm.connect(asm.rigid_frame(platform,'spacer_bottom_pose',Pos(0,0,spacer_bottom)),
                asm.rigid_frame(spacer,'ring_bed_face',Location()),
                relation='rigid',label='spacer_under_platform_'+('exploded6mm' if exploded else 'contact'))
    asm.connect(asm.rigid_frame(platform,'screw_head_bearing_pose',Pos(0,0,head_face)),
                asm.rigid_frame(screw,'head_bearing_face',Pos(0,0,HEAD_HEIGHT)),
                relation='rigid',label='screw_points_up_through_slot_'+('exploded20mm' if exploded else 'contact'))
    return asm.build()
