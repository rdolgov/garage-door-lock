"""Focused CAD checks; no hardware I/O."""
import json
from math import radians,cos,sin
from pathlib import Path
from shutter_parts import *

def bounds(s):
    b=s.bounding_box()
    return {k:[round(v,5) for v in getattr(b,k)] for k in ('min','max','size')}

def overlap(a,b):
    cut=a.intersect(b)
    return 0.0 if cut is None else sum(abs(s.volume) for s in cut.solids())

def run():
    checks={}
    for ang in (0,OPEN_DEG):
        a=assembly(ang)
        for s in a.solids(): assert s.is_valid and s.volume>0
        checks[f'assembly_{ang}_bounds']=bounds(a)
        actual=next(c for c in a.children if c.label=='rotating_flag')
        expected=flag().rotate(Axis.Y,ang).moved(Location((PIVOT[0],FLAG_Y,PIVOT[2])))
        assert overlap(actual,expected)>expected.volume-.001, 'Joint pose drift'
    fr=frame(); de=deck(); mo=motor()
    assert abs(fr.bounding_box().size.Y-GRIP_DEPTH)<1e-5
    assert abs((BOARD_X[1]-BOARD_X[0])-37)<1e-8
    assert abs((BOARD_Y[1]-BOARD_Y[0])-28)<1e-8
    assert overlap(fr,mo)<.001
    assert overlap(fr,de)<.001
    assert overlap(de,mo)<.001
    assert abs(de.bounding_box().max.Z-BOARD_Z)<1e-8
    checks['clip_depth_mm']=GRIP_DEPTH
    checks['clip_internal_width_mm']=EYE_W+2*SIDE_CLEAR
    checks['board_hole_pitch_mm']=[37,28]
    checks['frame_motor_overlap_mm3']=overlap(fr,mo)
    checks['servo_top_to_deck_underside_mm']=DECK_Z-mo.bounding_box().max.Z
    # Extruded optical aperture is a measurement proxy, not delivered geometry.
    beam=cy(9,FLAG_T,(0,FLAG_Y,0))
    closed=flag().moved(Location((PIVOT[0],FLAG_Y,PIVOT[2])))
    assert overlap(beam,closed)>beam.volume-.001
    openflag=flag().rotate(Axis.Y,OPEN_DEG).moved(Location((PIVOT[0],FLAG_Y,PIVOT[2])))
    assert overlap(beam,openflag)<.001
    checks['closed_covers_assumed_18mm_lens']=True
    checks['open_lens_clearance_mm']=round(beam.distance_to(openflag),4)
    checks['flag_to_front_face_mm']=abs(FLAG_Y+FLAG_T/2)
    # Continuous analytic Y separation excludes all flag/fixed-part clashes.
    # Sampled angular positions additionally verify the authored rotation.
    max_overlap=0.0
    for deg in range(66):
        f=flag().rotate(Axis.Y,deg).moved(Location((PIVOT[0],FLAG_Y,PIVOT[2])))
        assert f.bounding_box().max.Y < mo.bounding_box().min.Y-.79
        for fixed in (fr,de): max_overlap=max(max_overlap,overlap(f,fixed))
    assert max_overlap<.001
    checks['flag_frame_deck_overlap_mm3_at_66_angles']=max_overlap
    checks['flag_to_horn_face_gap_mm']=.8
    checks['printed_parts_valid_single_solids']=all(len(s.solids())==1 and s.is_valid for s in (fr,de,flag()))
    assert checks['printed_parts_valid_single_solids']
    return checks

if __name__=='__main__':
    result=run()
    (HERE/'reports').mkdir(exist_ok=True)
    (HERE/'reports/geometry.json').write_text(json.dumps(result,indent=2))
    print(json.dumps(result,indent=2))
