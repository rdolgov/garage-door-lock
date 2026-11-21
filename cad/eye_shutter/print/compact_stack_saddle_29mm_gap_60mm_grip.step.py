from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from long_saddle import base_for_print


def gen_step():
    return base_for_print()
