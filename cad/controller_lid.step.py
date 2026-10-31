"""STEP entry: lid in print orientation, flat outer face down and lip upward."""

from build123d import Pos, Rot
from enclosure_parts import make_lid


def gen_step():
    return Pos(0, 0, 3) * Rot(180, 0, 0) * make_lid()
