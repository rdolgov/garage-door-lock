from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from compact_shutter import print_part
from stacked_adapter import saddle


def gen_step():
    return print_part(saddle(), -90)
