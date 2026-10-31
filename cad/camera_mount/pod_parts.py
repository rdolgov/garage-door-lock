"""AI Camera / Zero 2 W mounting pod, dimensions mm. Bed-facing XY, +Z up."""
from build123d import *
from cadgen import srgb

CASE_W, CASE_H, CASE_D = 88.0, 50.0, 36.0
WALL, FLOOR, LID_T = 3.0, 3.0, 3.0
PI_W, PI_H, PI_T, PI_BOTTOM = 65.0, 30.0, 1.6, 8.0
PI_HOLES = [(x, y) for x in (-29.0, 29.0) for y in (-11.5, 11.5)]
CAM_W, CAM_H, CAM_T = 25.0, 23.862, 1.12
CAM_HOLES = [(x, y) for x in (-10.5, 10.5) for y in (CAM_H/2-2.0, CAM_H/2-14.5)]
CAM_LENS_Y = CAM_H/2-14.4
CAM_FRONT_Z = CASE_D-4.0
CAM_WINDOW_W, CAM_WINDOW_H, CAM_WINDOW_Y = 15.2, 21.0, -2.181
LID_HOLES = [(x, y) for x in (-37.0, 37.0) for y in (-18.5, 18.5)]
HINGE_HOLES = [(x, y) for x in (-15.0, 15.0) for y in (-15.0, 15.0)]
HINGE_PIVOT_Z = 32.0
HINGE_WIDTH = 14.8
FORK_GAP, FORK_T, FORK_PIVOT_Z = 16.0, 4.0, 31.0
ARM_HOLES_Z = (-21.0, 9.0)

def paint(shape, name, colour='#263747'):
    shape.label, shape.color = name, srgb(colour)
    return shape

def box_at(w, h, d, x=0, y=0, z=0):
    return Pos(x,y,z)*Box(w,h,d,align=(Align.CENTER,Align.CENTER,Align.MIN))

def hole(d, h, x=0, y=0, z=-1):
    return Pos(x,y,z)*Cylinder(d/2,h,align=(Align.CENTER,Align.CENTER,Align.MIN))

def hex_cut(af, height, x=0, y=0, z=0):
    return Pos(x,y,z)*extrude(RegularPolygon(af/(3**.5),6),amount=height)

def make_pod_base():
    body=extrude(RectangleRounded(CASE_W,CASE_H,4),amount=CASE_D)
    cavity=Pos(0,0,FLOOR)*extrude(RectangleRounded(CASE_W-2*WALL,CASE_H-2*WALL,2),amount=CASE_D)
    body=body.cut(cavity)
    bosses=[hole(9.0,CASE_D,x,y,0) for x,y in LID_HOLES]
    posts=[hole(6.0,PI_BOTTOM-FLOOR+.1,x,y,FLOOR-.1) for x,y in PI_HOLES]
    body=body.fuse(*bosses,*posts)
    cuts=[hole(3.4,CASE_D+2,x,y) for x,y in LID_HOLES]
    cuts += [hex_cut(5.7,2.7,x,y,-.1) for x,y in LID_HOLES]
    cuts += [hole(2.9,PI_BOTTOM+2,x,y) for x,y in PI_HOLES]
    cuts += [hex_cut(5.3,2.3,x,y,-.1) for x,y in PI_HOLES]
    cuts += [hole(3.4,FLOOR+2,x,y) for x,y in HINGE_HOLES]
    # Openings admit plug bodies through the recessed enclosure wall; actual plugs need fit tests.
    cuts += [box_at(28,12,13,18,-25,5.5),box_at(17,12,11,-20.1,-25,5.5)]
    cuts += [box_at(10,19,9,-44,0,5.5),box_at(20,12,12,-15,25,10)]
    for y in (-10,0,10):
        cuts += [box_at(8,3,12,44,y,19)]
    return paint(body.cut(*cuts),'pod_base_ventilated')

def make_pod_lid():
    # Work in assembly coordinates (seating plane CASE_D), then turn outer face onto bed.
    panel=Pos(0,0,CASE_D)*extrude(RectangleRounded(CASE_W,CASE_H,4),amount=LID_T)
    lip=Pos(0,0,CASE_D-2)*extrude(RectangleRounded(CASE_W-2*WALL-.6,CASE_H-2*WALL-.6,2),amount=2.1)
    lip=lip.cut(box_at(CASE_W-2*WALL-3.6,CASE_H-2*WALL-3.6,4,z=CASE_D-3))
    lip=lip.cut(*[hole(11,5,x,y,CASE_D-3) for x,y in LID_HOLES])
    posts=[hole(5.0,4.1,x,y,CAM_FRONT_Z) for x,y in CAM_HOLES]
    body=panel.fuse(lip,*posts)
    cuts=[hole(3.4,7,x,y,CASE_D-3) for x,y in LID_HOLES]
    cuts += [hole(2.4,9,x,y,CAM_FRONT_Z-1) for x,y in CAM_HOLES]
    cuts += [hex_cut(4.3,2.0,x,y,CASE_D+LID_T-1.8) for x,y in CAM_HOLES]
    cuts += [box_at(CAM_WINDOW_W,CAM_WINDOW_H,10,y=CAM_WINDOW_Y,z=CAM_FRONT_Z-1)]
    for x in (-26,26):
        for y in (-6,0,6):
            cuts.append(Pos(x,y,CASE_D-1)*extrude(SlotOverall(14,2.4),amount=6))
    body=body.cut(*cuts)
    return paint(Pos(0,0,CASE_D+LID_T)*Rot(180,0,0)*body,'pod_lid_camera_carrier','#E97824')

def lid_in_place():
    return Pos(0,0,CASE_D+LID_T)*Rot(180,0,0)*make_pod_lid()

def make_rear_hinge():
    foot=extrude(RectangleRounded(40,42,3),amount=4)
    lug=box_at(HINGE_WIDTH,18,HINGE_PIVOT_Z-3.9,z=3.9)
    crown=Pos(0,0,HINGE_PIVOT_Z)*Rot(0,90,0)*Cylinder(9,HINGE_WIDTH,align=(Align.CENTER,Align.CENTER,Align.CENTER))
    # Crown and broad root form a single solid; pivot is a metal M5 bolt.
    body=foot.fuse(lug,crown)
    axle=Pos(0,0,HINGE_PIVOT_Z)*Rot(0,90,0)*Cylinder(2.75,30,align=(Align.CENTER,Align.CENTER,Align.CENTER))
    cuts=[axle]+[hole(3.4,6,x,y) for x,y in HINGE_HOLES]
    return paint(body.cut(*cuts),'rear_pitch_hinge','#E97824')

def make_pan_tilt_fork():
    body=Cylinder(18,6,align=(Align.CENTER,Align.CENTER,Align.MIN))
    for side in (-1,1):
        x=side*(FORK_GAP/2+FORK_T/2)
        web=box_at(FORK_T,20,25.1,x=x,z=5.9)
        crown=Pos(x,0,FORK_PIVOT_Z)*Rot(0,90,0)*Cylinder(10,FORK_T,align=(Align.CENTER,Align.CENTER,Align.CENTER))
        body=body.fuse(web,crown)
    axle=Pos(0,0,FORK_PIVOT_Z)*Rot(0,90,0)*Cylinder(2.75,35,align=(Align.CENTER,Align.CENTER,Align.CENTER))
    return paint(body.cut(hole(5.5,8),axle),'pan_tilt_fork','#263747')

def make_pan_arm():
    # Functional axes: back mating face Y=0, yaw pad top Z=-10.
    back=box_at(36,5,46,y=2.5,z=-29)
    beam=box_at(30,26,6,y=18,z=-16)
    disc=Pos(0,28,-16)*Cylinder(18,6,align=(Align.CENTER,Align.CENTER,Align.MIN))
    ribs=[]
    profile=Plane.YZ*Polygon((4.9,-16),(4.9,-28),(28,-16),align=None)
    for x in (-12,12):
        ribs.append(Pos(x,0,0)*extrude(profile,amount=2,both=True))
    body=back.fuse(beam,disc,*ribs)
    cuts=[Pos(0,28,-17)*Cylinder(2.75,9,align=(Align.CENTER,Align.CENTER,Align.MIN))]
    for z in ARM_HOLES_Z:
        cuts.append(Pos(0,2.5,z)*Rot(90,0,0)*Cylinder(2.25,12,align=(Align.CENTER,Align.CENTER,Align.CENTER)))
    cuts.append(Pos(7,2.5,0)*Rot(90,0,0)*Cylinder(3,12,align=(Align.CENTER,Align.CENTER,Align.CENTER)))
    body=body.cut(*cuts)
    # Rear mounting face is flat on the print bed, arm grows upward.
    return paint(Rot(90,0,0)*body,'gusseted_pan_arm')

def arm_in_place():
    return Rot(-90,0,0)*make_pan_arm()

def board_envelopes():
    pi=box_at(PI_W,PI_H,PI_T,z=PI_BOTTOM).cut(*[hole(2.75,4,x,y,PI_BOTTOM-1) for x,y in PI_HOLES])
    cam=box_at(CAM_W,CAM_H,CAM_T,z=CAM_FRONT_Z-CAM_T).cut(*[hole(2.2,4,x,y,CAM_FRONT_Z-2) for x,y in CAM_HOLES])
    # Drawing-derived camera envelope, not vendor-accurate CAD.
    cam_front=box_at(12.8,19.5,4.875,y=-2.181,z=CAM_FRONT_Z)
    lens=hole(5.75,7.98,x=0,y=CAM_LENS_Y,z=CAM_FRONT_Z)
    cam=cam.fuse(cam_front,lens)
    cam_rear=box_at(19.61,5.71,2.75,y=-CAM_H/2+5.71/2,z=CAM_FRONT_Z-CAM_T-2.75)
    cam=cam.fuse(cam_rear)
    # Approximate separate component clearance solids are deliberately labeled assumptions.
    components=box_at(54,23,4,z=PI_BOTTOM+PI_T)
    gpio=box_at(51,5,8.5,y=11.5,z=PI_BOTTOM+PI_T)
    return [paint(pi,'reference_zero2w_pcb_envelope','#268053'),paint(cam,'reference_imx500_camera_envelope','#186646'),paint(components,'assumed_pi_component_keepout','#33353A'),paint(gpio,'assumed_gpio_header_keepout','#15171A')]
