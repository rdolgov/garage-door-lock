"""Export the existing ST3215 saddle in its upright print orientation."""
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from shutter_parts import print_geometry


def gen_step():
    return print_geometry("servo_saddle")
