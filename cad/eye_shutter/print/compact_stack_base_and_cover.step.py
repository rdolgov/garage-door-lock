from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from removable_cover import base_and_cover_for_print


def gen_step():
    return base_and_cover_for_print()
