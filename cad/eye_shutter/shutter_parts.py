"""Concept A. mm; lens centre origin, rear +Y, up +Z. Not a fitted print release."""
from pathlib import Path
from functools import lru_cache
from math import hypot
from build123d import *
from build123d import Shape
from cadgen.assembly import AssemblyHelper
from cadgen.step_scene import import_step

HERE = Path(__file__).resolve().parent
EYE_W, EYE_H, EYE_D = 64.0, 32.0, 32.0
GRIP_DEPTH, SIDE_WALL, SIDE_CLEAR = 30.0, 2.4, 0.4
FRAME_W = EYE_W + 2*(SIDE_CLEAR+SIDE_WALL)
NARROW_EYE_W, NARROW_SIDE_CLEAR = 32.0, 0.2
NARROW_ENTRY_RELIEF, NARROW_ENTRY_HEIGHT = 1.0, 2.0
PIVOT = (12.0, -4.5, 34.0)
SERVO_SHIFT = (PIVOT[0]-25.5, PIVOT[1]+9.6, PIVOT[2])
SERVO_BOTTOM = PIVOT[2]-12.361704007723109
DECK_Z, DECK_T, BOARD_Z = 49.0, 3.0, 56.0
POST_X, POST_Y = (-31.5,31.5), (6.0,28.0)
BOARD_X, BOARD_Y = (-18.5,18.5), (2.5,30.5)
FLAG_Y, FLAG_T, FLAG_R = -6.3, 2.0, 12.0
OPEN_DEG = 65.0
BLUE, ORANGE = Color(.025,.20,.34), Color(.95,.24,.025)
GREY, GREEN = Color(.12,.14,.16), Color(.015,.18,.06)

def box(w,d,h,c): return Pos(*c)*Box(w,d,h)
def cy(r,h,c): return Pos(*c)*Rot(90,0,0)*Cylinder(r,h)
def cz(r,h,c): return Pos(*c)*Cylinder(r,h)
def paint(s,label,color):
    s.label=label; s.color=color; return s

@lru_cache(maxsize=1)
def servo_reference():
    """Preserve raw catalog file; same external-geometry-preserving pumpkin repair."""
    from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeSolid
    from OCP.BRepAlgoAPI import BRepAlgoAPI_Cut
    raw=import_step(HERE/'vendor/st3215.step'); solids=list(raw.solids())
    if not solids[2].is_valid:
        case=solids[2]; shells=list(case.shells()); assert len(shells)==8
        fixed=Solid(BRepBuilderAPI_MakeSolid(shells[0].wrapped).Solid())
        for shell in shells[1:-1]:
            hole=Solid(BRepBuilderAPI_MakeSolid(shell.wrapped).Solid())
            if hole.volume<0: hole.wrapped.Reverse()
            op=BRepAlgoAPI_Cut(fixed.wrapped,hole.wrapped); op.Build()
            fixed=Compound(op.Shape()).solids()[0]
        fixed=fixed.solids()[0]
        assert fixed.is_valid and 0<fixed.volume-case.volume<6.2
        assert all(abs(a-b)<1e-5 for a,b in zip(tuple(case.bounding_box().min)+tuple(case.bounding_box().max),tuple(fixed.bounding_box().min)+tuple(fixed.bounding_box().max)))
        solids[2]=fixed
    for i,s in enumerate(solids): s.label=f'ST3215_vendor_body_{i+1}'
    return Compound(children=solids,label='ST3215_catalog_reference')

def motor(angle=0):
    # Source +Y points toward horn. Rz180 maps it to front -Y.
    solids=[s.moved(Location()) for s in servo_reference().solids()]
    solids[6]=solids[6].rotate(Axis((-25.5,9.6,0),(0,1,0)),-angle)
    s=Pos(*SERVO_SHIFT)*Rot(0,0,180)*Compound(children=solids)
    return paint(s,'ST3215_purchased_servo',GREY)

def frame():
    return saddle_frame(EYE_W, SIDE_CLEAR, pad_height=1.6)


def narrow_frame():
    return saddle_frame(NARROW_EYE_W, NARROW_SIDE_CLEAR, pad_height=2.0,
                        entry_relief=NARROW_ENTRY_RELIEF)


def saddle_frame(eye_width, side_clearance, *, pad_height, entry_relief=0):
    # Upper saddle is raised 2 mm for under-deck servo retention bands.
    s=box(FRAME_W,GRIP_DEPTH,3,(0,17,19.5)) # Y2..32, Z18..21
    inside = eye_width/2 + side_clearance
    jaw_bottom = 4.4
    for sign in (-1,1):
        s+=box(SIDE_WALL,GRIP_DEPTH,16.6,(sign*(inside+SIDE_WALL/2),17,12.7))
        if entry_relief:
            # Relieve the first 2 mm of insertion, with parallel walls above it.
            profile = Polygon(
                (sign*(inside-.5), jaw_bottom-.5),
                (sign*(inside+1.25*entry_relief), jaw_bottom-.5),
                (sign*inside, jaw_bottom+NARROW_ENTRY_HEIGHT),
                (sign*(inside-.5), jaw_bottom+NARROW_ENTRY_HEIGHT),
                align=None,
            )
            cutter = Pos(0,33,0) * Rot(90,0,0) * extrude(profile, amount=32, dir=(0,0,1))
            s-=cutter
    pad_offset = eye_width * 5/16
    for x in (-pad_offset,pad_offset):
        for y in (5,29): s+=box(9,5,pad_height,(x,y,18-pad_height/2))
    for y in (10,23):
        s+=box(48,5,SERVO_BOTTOM-21,(0,y,(SERVO_BOTTOM+21)/2))
    for x in POST_X:
        for y in POST_Y:
            s+=box(6,6,DECK_Z-21,(x,y,(DECK_Z+21)/2))
            s-=cz(1.25,12,(x,y,DECK_Z-5)) # M3 pilot, not thread certification
    for x in (-27,27):
        for y in (10,23): s-=box(3,5.5,8,(x,y,20))
    return paint(s,f'printed_{eye_width:g}mm_eye_saddle_with_30mm_grip',BLUE)

def deck():
    s=box(FRAME_W,35,DECK_T,(0,16.5,DECK_Z+DECK_T/2))
    for x in POST_X:
        for y in POST_Y: s-=cz(1.7,6,(x,y,DECK_Z+1.5))
    for x in BOARD_X:
        for y in BOARD_Y:
            s+=cz(3.2,BOARD_Z-(DECK_Z+DECK_T),(x,y,(BOARD_Z+DECK_Z+DECK_T)/2))
            s-=cz(1.1,9,(x,y,BOARD_Z-2)) # M2.5 pilot, verify material/screw
    return paint(s,'removable_adapter_deck_with_4mm_standoffs',BLUE)

def flag():
    # Local XZ profile. Pivot at origin, paddle targets the assumed lens centre.
    dx,dz=-PIVOT[0],-PIVOT[2]; length=hypot(dx,dz)
    nx,nz=-dz/length*4,dx/length*4
    profile=Circle(10.5)+Pos(dx,dz)*Circle(FLAG_R)
    profile+=Polygon((nx,nz),(dx+nx,dz+nz),(dx-nx,dz-nz),(-nx,-nz),align=None)
    s=Rot(90,0,0)*extrude(profile,amount=FLAG_T/2,both=True)
    s-=cy(3.4,6,(0,0,0))
    for x,z in ((7,0),(-7,0),(0,7),(0,-7)): s-=cy(1.65,6,(x,0,z))
    return paint(s,'2mm_flag_24mm_opaque_paddle',ORANGE)

def board():
    s=box(42,33,1.6,(0,16.5,BOARD_Z+.8))
    for x in BOARD_X:
        for y in BOARD_Y: s-=cz(1.25,4,(x,y,BOARD_Z+.8))
    return paint(s,'adapter_A_PCB_documented_42x33_37x28_pattern',GREEN)

def assembly(angle=0, *, narrow_eye=False):
    eye_width = NARROW_EYE_W if narrow_eye else EYE_W
    saddle = narrow_frame() if narrow_eye else frame()
    a=AssemblyHelper(f'photo_eye_shutter_on_{eye_width:g}mm_housing')
    base=a.add(saddle,'saddle_30mm_grip')
    top=a.add(deck(),'adapter_deck')
    a.face_to_face(a.rigid_frame(base,'post_tops',Location((0,0,DECK_Z))),a.rigid_frame(top,'deck_underside',Location((0,0,DECK_Z))))
    m=a.add(motor(angle),'ST3215_servo')
    a.coaxial(a.rigid_frame(base,'servo_rest',Location((0,10,SERVO_BOTTOM))),a.rigid_frame(m,'servo_bottom',Location((0,10,SERVO_BOTTOM))))
    pcb=a.add(board(),'Waveshare_adapter_A')
    a.face_to_face(a.rigid_frame(top,'board_seat',Location((0,16.5,BOARD_Z))),a.rigid_frame(pcb,'pcb_bottom',Location((0,16.5,BOARD_Z))))
    # The solid block is a reserved envelope, not a manufactured board model.
    env=box(42,33,18.4,(0,16.5,BOARD_Z+1.6+9.2))
    a.add(paint(env,'adapter_component_keepout_UNVERIFIED_20mm_total',Color(.24,.42,.24,.25)),'adapter_component_keepout')
    f=a.add(flag(),'rotating_flag')
    fixed=a.revolute_frame(base,'horn_axis',Axis((PIVOT[0],FLAG_Y,PIVOT[2]),(0,1,0)),angular_range=(0,OPEN_DEG),angle_reference=(1,0,0))
    moving=a.rigid_frame(f,'flag_axis',Axis.Y.location)
    a.revolute(fixed,moving,angle=angle,label='flag_0_blocked_65_clear')
    # Four horn spacers resolve the 0.8 mm separation between metal and flag.
    for i,(x,z) in enumerate(((7,0),(-7,0),(0,7),(0,-7))):
        ring=cy(2.7,.8,(x,-4.9-FLAG_Y,z))-cy(1.65,2,(x,-4.9-FLAG_Y,z))
        ring=ring.rotate(Axis.Y,angle).moved(Location((PIVOT[0],FLAG_Y,PIVOT[2])))
        a.add(paint(ring,f'horn_spacer_{i+1}',GREY),f'horn_spacer_{i+1}')
    eye=box(eye_width,EYE_D,EYE_H,(0,EYE_D/2,0))
    eye-=cy(9,2,(0,0,0))
    a.add(paint(eye,'eye_housing_ASSUMED_orientation_and_depth',Color(.20,.22,.25)),'existing_photo_eye_reference')
    a.add(paint(cy(9,1,(0,-.5,0)),'assumed_18mm_IR_lens',Color(.04,.06,.08)),'lens_reference')
    return a.build()

def print_geometry(part_name):
    shape = {
        "servo_saddle": frame,
        "servo_saddle_32mm": narrow_frame,
        "adapter_deck": deck,
        "shutter_flag": flag,
    }[part_name]()
    if part_name == "shutter_flag":
        shape = Rot(-90, 0, 0) * shape
    bounds = shape.bounding_box()
    return Pos(-bounds.center().X, -bounds.center().Y, -bounds.min.Z) * shape


def parts_layout():
    positions = (
        ("servo_saddle", (0, 0, 0)),
        ("adapter_deck", (0, 58, 0)),
        ("shutter_flag", (76, 20, 0)),
    )
    parts = [print_geometry(name).moved(Location(offset)) for name, offset in positions]
    return Compound(children=parts, label='concept_printed_parts_NOT_fit_released')
