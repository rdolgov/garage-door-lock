"""Measure running clearances; zero intersection volume alone permits rubbing."""
import json
from math import acos, degrees, radians, sin
from pathlib import Path

from build123d import Pos

from compact_shutter import (
    CRANK_LIMIT, CRANK_RADIUS, HALF_TRAVEL, MOTOR_PLATE_WIDTH, MOTOR_X,
    PADDLE_WIDTH, PILOT_X, PILOT_Z, SLOT_START_X, TRAVEL, crank, crank_pose,
    guides, linkage_nut, linkage_pin, slider, upright_motor,
)
from stacked_adapter import saddle


def review():
    base, guide, arm, flag = saddle(), guides(), crank(), slider()
    nominal, expanded = {}, {}
    span = [float('inf'), float('-inf')]
    angles = [i * 2.5 for i in range(-29, 30)]
    for angle in angles:
        lift = HALF_TRAVEL - CRANK_RADIUS * sin(radians(angle))
        blade = Pos(0, 0, lift) * flag
        rotating = crank_pose(angle, arm)
        pin, nut = linkage_pin(angle), linkage_nut(angle)
        motor = upright_motor(angle)
        for moved in (blade, rotating, pin, nut):
            bounds = moved.bounding_box()
            span = [min(span[0], bounds.min.X), max(span[1], bounds.max.X)]
        pairs = {
            'crank_guide': (rotating, guide), 'pin_guide': (pin, guide),
            'nut_guide': (nut, guide), 'nut_servo': (nut, motor),
            'pin_servo': (pin, motor), 'pin_slider': (pin, blade),
            'guide_slider': (guide, blade), 'crank_slider': (rotating, blade),
            'pin_base': (pin, base), 'nut_base': (nut, base),
            'crank_base': (rotating, base), 'slider_base': (blade, base),
            'slider_nut': (blade, nut),
        }
        for name, (first, second) in pairs.items():
            gap = first.distance_to(second)
            expanded[name] = min(expanded.get(name, gap), gap)
            if abs(angle) <= CRANK_LIMIT:
                nominal[name] = min(nominal.get(name, gap), gap)
    assert min(expanded.values()) > .19, expanded
    assert nominal['crank_guide'] >= .69 and nominal['nut_servo'] >= .63
    assert nominal['pin_servo'] >= 1.19 and nominal['pin_guide'] >= .44
    assert span[0] > -16 and span[1] < 16
    slack = nominal['pin_slider']
    slot_overtravel = degrees(acos((SLOT_START_X - slack - MOTOR_X) / CRANK_RADIUS)) - CRANK_LIMIT
    return {
        'rear_pilot_pitch_mm': [round(PILOT_X[1]-PILOT_X[0], 2), round(PILOT_Z[1]-PILOT_Z[0], 2)],
        'saddle_outer_width_mm': round(base.bounding_box().size.X, 2),
        'upper_bracket_width_mm': MOTOR_PLATE_WIDTH,
        'shutter_travel_mm': round(TRAVEL, 3),
        'guide_outer_width_mm': round(guide.bounding_box().size.X, 2),
        'open_lens_clearance_mm': round(TRAVEL-PADDLE_WIDTH/2-9, 3),
        'shutter_in_front_of_eye_mm': sorted(round(abs(v.Y), 2) for v in
                                              [flag.bounding_box().min, flag.bounding_box().max]),
        'leading_guide_in_front_of_eye_mm': round(-guide.bounding_box().min.Y, 2),
        'sweep_samples': sum(abs(a) <= CRANK_LIMIT for a in angles),
        'additional_angle_checks_deg': [a for a in angles if abs(a) > CRANK_LIMIT],
        'slot_geometric_endpoint_allowance_deg': round(slot_overtravel, 2),
        'shutter_and_linkage_stay_inside_eye_width': True,
        'moving_lateral_extent_mm': [round(x, 3) for x in span],
        'nominal_minimum_gaps_mm': {k: round(v, 3) for k, v in nominal.items()},
        'expanded_minimum_gaps_mm': {k: round(v, 3) for k, v in expanded.items()},
    }


if __name__ == '__main__':
    result = json.dumps(review(), indent=2) + '\n'
    output = Path(__file__).resolve().parent / 'reports' / 'compact_32mm_fit.json'
    output.write_text(result, encoding='utf-8')
    print(result)
