from pathlib import Path
import sys

from build123d import Axis

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from compact_shutter import print_part
from stacked_adapter import carrier


def gen_step():
    return print_part(carrier().rotate(Axis.Y, -90))
