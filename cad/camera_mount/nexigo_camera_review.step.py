"""Mount with UNMEASURED illustrative webcam; this is not a print plate."""
from nexigo_parts import make_assembly


def gen_step():
    return make_assembly(include_camera=True)
