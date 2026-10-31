"""Actual platform + latest B14 screw, exposing its path and head clearance.

CAD brief: inspection assembly, mm. Platform seat XY at Z0, plate -6..0;
the screw enters upward through the central 6.6x18 clearance slot. Its head
bears on the plate underside at Z-6, with the 14mm under-head shaft ending
at Z+8. Two source-dependent, closed positive solids; expected bounds
60x44x35mm. No spacer or camera shown: 8mm is free projection, NOT verified
socket engagement. Keep existing printable parts and assemblies unchanged.
Validate bearing contact, shaft alignment/projection, head/lug clearance,
kernel soundness and source/STEP correspondence; review top/side/underside.
"""
import importlib.util
from pathlib import Path
from build123d import Pos
from cadgen.assembly import AssemblyHelper
from mount_screw_parts import make_platform_local, PLATE_T, HEAD_HEIGHT


def load_screw_entry():
    path = Path(__file__).with_name('tripod_mount_b14.step.py')
    spec = importlib.util.spec_from_file_location('tripod_mount_b14_entry', path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


screw_entry = load_screw_entry()


def gen_step():
    asm = AssemblyHelper('B14_screw_through_6mm_platform_REACH_REVIEW_NOT_SOCKET_DEPTH')
    plate = asm.add(make_platform_local(), 'camera_base_sits_on_top_Z0_plate_6mm')
    screw = asm.add(screw_entry.gen_step(), '14mm_shaft_12mm_knob_FROM_BELOW_tip_Z8')
    asm.connect(asm.rigid_frame(plate, 'central_slot_underside', Pos(0, 0, -PLATE_T)),
                asm.rigid_frame(screw, 'top_of_knob_bearing_face', Pos(0, 0, HEAD_HEIGHT)),
                relation='rigid', label='head_under_plate_shaft_up_through_slot')
    return asm.build()
