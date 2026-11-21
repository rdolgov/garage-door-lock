"""Bearing pads for the 29 mm saddle, in the installed ST3215 coordinates."""
from math import radians, tan

import build123d as bd

from compact_shutter import MOTOR_X, MOTOR_Z


def servo_case_rest():
    """Two transverse pads follow the 0.8 degree draft on the fixed end cases."""
    width = 14.0
    bottom = 20.6  # 0.4 mm inside the saddle deck
    section_plane = bd.Plane.YZ.offset(MOTOR_X - width / 2)
    draft = tan(radians(0.8))
    # The two drafted faces have different Z datums; both were measured in
    # the installed vendor STEP. Keep the pads clear of the case seams.
    pads = []
    for front, rear, datum_y, datum_z, slope in (
        (2.8, 5.8, 6.2, MOTOR_Z - 10.0, -draft),
        (20.0, 24.0, 19.2, MOTOR_Z - 10.11, draft),
    ):
        top_front = datum_z + (front - datum_y) * slope
        top_rear = datum_z + (rear - datum_y) * slope
        profile = section_plane * bd.Polygon(
            (front, bottom), (rear, bottom),
            (rear, top_rear), (front, top_front), align=None,
        )
        pads.append(bd.extrude(profile, amount=width))
    return bd.Compound(pads, label="ST3215_stationary_case_bearing_pads")
