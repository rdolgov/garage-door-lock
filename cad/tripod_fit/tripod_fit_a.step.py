"""First trial: 6.20 mm major, one head dimple; print at 100 percent."""
from tripod_screw_parts import make_screw


def gen_step():
    return make_screw('a')
