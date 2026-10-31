"""Two-dot B screw, 4mm longer than B10; same thread and 12x4mm head.

CAD brief: mm, head flat at Z0, +Z axis. Under-head stud14mm (was10),
overall18mm. Preserve B major6.05, pitch1.27, RH helix, tip lead and dots.
Closed positive solid; export STEP/STL and check shaft core and dimensions.
Physical camera socket depth/fit and printed retention remain unverified.
"""
from tripod_screw_parts import make_screw
from mount_screw_parts import paint


def gen_step():
    return paint(make_screw('b', stud_length=14.0, head_diameter=12.0),
                 'two_dot_B_fit_14mm_underhead_12mm_knob_PROTOTYPE','#376E9E')
