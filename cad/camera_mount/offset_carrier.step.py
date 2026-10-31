from offset_parts import make_offset_carrier
from build123d import Pos, Rot

def gen_step():
    # Long receiver edge on the bed. Support the rear lug and inspect hole roofs.
    part = Rot(90, 0, 0) * make_offset_carrier()
    return Pos(0, 0, -part.bounding_box().min.Z) * part
