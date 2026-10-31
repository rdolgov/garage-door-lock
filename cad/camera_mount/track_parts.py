"""External flat-lip track clamp. Nominal fit prototype, NOT a scanned C-track."""
from build123d import *
from pod_parts import paint, box_at, hole, hex_cut, ARM_HOLES_Z

REPORTED_LIP_WIDTH=32.0
JAW_WIDTH=65.0
JAW_HEIGHT=65.0
BITE=24.0
JAW_T=6.0
JAW_GAP=3.0  # illustrative 2 mm steel + 0.5 mm proud padding each side; not measured
PAD_RECESS=.5
CLAMP_BOLT_X=6.0
CLAMP_BOLT_Y=(-24.0,24.0)
ARM_X=29.0
TETHER_X=36.0

def jaw_blank(height=JAW_HEIGHT):
    return Pos(JAW_WIDTH/2-BITE,0)*extrude(RectangleRounded(JAW_WIDTH,height,3),amount=JAW_T)

def make_front_jaw():
    body=jaw_blank()
    cuts=[hole(4.5,JAW_T+2,CLAMP_BOLT_X,y) for y in CLAMP_BOLT_Y]
    cuts += [hole(4.5,JAW_T+2,ARM_X,-z) for z in ARM_HOLES_Z]
    cuts += [hex_cut(7.3,3.5,ARM_X,-z,-.1) for z in ARM_HOLES_Z]
    cuts += [hole(6,JAW_T+2,TETHER_X,0)]
    cuts += [box_at(BITE,52,.6,-BITE/2,0,-.1)]
    return paint(body.cut(*cuts),'front_track_jaw_65mm')

def make_rear_jaw():
    body=jaw_blank()
    cuts=[hole(4.5,JAW_T+2,CLAMP_BOLT_X,y) for y in CLAMP_BOLT_Y]
    cuts += [hex_cut(7.3,3.5,CLAMP_BOLT_X,y,-.1) for y in CLAMP_BOLT_Y]
    cuts += [hole(6,JAW_T+2,TETHER_X,0)]
    cuts += [box_at(BITE,52,.6,-BITE/2,0,JAW_T-PAD_RECESS)]
    return paint(body.cut(*cuts),'rear_track_jaw_65mm')

def make_fit_gauge():
    # Simple open U checks the nominal jaw gap and 24 mm lip engagement before full parts.
    body=box_at(JAW_WIDTH,18,2*JAW_T+JAW_GAP,x=JAW_WIDTH/2-BITE)
    slot=box_at(BITE+8,20,JAW_GAP,x=-BITE/2+3,z=JAW_T)
    body=body.cut(slot)
    # Closed end down: no support across the open jaw gap.
    body=Pos(0,0,JAW_WIDTH-BITE)*Rot(0,90,0)*body
    return paint(body,'nominal_lip_fit_gauge','#E97824')

def illustrative_flange():
    return paint(box_at(BITE,2,90,x=-BITE/2,y=-1.5,z=-45),'illustrative_flat_flange_NOT_actual_track','#9AA3AC')
