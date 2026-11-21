from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from compact_shutter import bracket, print_part


def gen_step():
    return print_part(bracket(), -90)
