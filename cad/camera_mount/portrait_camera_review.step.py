"""Portrait orientation with illustrative unmeasured camera; not a print plate."""
from portrait_parts import make_portrait_assembly


def gen_step():
    return make_portrait_assembly(include_camera=True)
