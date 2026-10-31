from offset_parts import make_offset_arm
from build123d import Pos, Rot

def gen_step():
    # Flat root docking face on the bed; upper fork/crossbar needs supports.
    part = Rot(-90, 0, 0) * make_offset_arm()
    return Pos(0, 0, -part.bounding_box().min.Z) * part
