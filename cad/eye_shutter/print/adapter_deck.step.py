"""Export the existing controller deck with its broad face on the bed."""
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from shutter_parts import print_geometry


def gen_step():
    return print_geometry("adapter_deck")
