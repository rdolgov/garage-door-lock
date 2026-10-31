"""Exploded view: camera sits on flat platform top, screw enters frombelow."""
from mount_screw_parts import make_attachment


def gen_step():
    return make_attachment(exploded=True)
