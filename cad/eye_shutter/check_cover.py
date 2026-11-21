"""Recheck the installed guard, front removal path, connector exits and print meshes."""
from pathlib import Path
import json
from math import ceil

import trimesh

from adapter_reference import pcb_reference
from compact_shutter import PILOT_Y, eye
from removable_cover import (BACK_Y, BORE_DEPTH, BOTTOM_Z, FRONT_SCREW_LENGTH, FRONT_Y,
                             SEAT_Y, TOP_Z, cover, with_cover)
from shutter_parts import box
from stacked_adapter import JOIN_THICKNESS, PLATE_REAR

HERE = Path(__file__).resolve().parent
EPS = .00001


def overlap(a, b):
    bounds_a, bounds_b = a.bounding_box(), b.bounding_box()
    if any(p <= q + EPS or r <= s + EPS for p, q, r, s in zip(
            bounds_a.max, bounds_b.min, bounds_b.max, bounds_a.min)):
        return 0.0
    common = a.intersect(b)
    return sum(solid.volume for solid in common.solids()) if common is not None else 0.0


def over_box(shape, delta):
    """Axis-aligned solid containing every pose of a part as it translates by delta."""
    b = shape.bounding_box()
    return box(*(size + abs(travel) for size, travel in zip(b.size, delta)),
               tuple(center + travel/2 for center, travel in zip(b.center(), delta)))


def review():
    shell = cover()
    model = with_cover(True)
    fixed = [s for s in model.children if s.label != shell.label]
    assert shell.is_valid and len(shell.solids()) == 1
    assert all(overlap(shell, s) < EPS for s in fixed)

    # Front removal moves the cover in -Y. In its frame the hardware moves +Y.
    # The box for each component encloses its entire linear displacement, so
    # passing this test also clears all intervening positions.
    pull = ceil(BACK_Y - min(s.bounding_box().min.Y for s in fixed
                              if not s.label.startswith('M3x6_cover_')))
    probe = [s for s in fixed if not s.label.startswith(('M3x6_cover_', 'M3_female_female_'))]
    for s in probe:
        leaves = list(s.solids()) if s.label == 'Waveshare_Bus_Servo_Adapter_A' else [s]
        if s.label.startswith('compact_saddle_'):
            # Only the narrow motor plate rises to the height of the cover.
            leaves = [s.intersect(box(100, 160, 180, (0, 0, BOTTOM_Z + 90)))]
        for leaf in leaves:
            assert overlap(shell, over_box(leaf, (0, pull, 0))) < EPS, s.label
    # Unlike the conservative rectangular envelopes above the standoff touches
    # the boss at its exact seat. It stays between the front boss and rear opening.
    spacers = [s for s in fixed if s.label.startswith('M3_female_female_')]
    for spacer in spacers:
        assert abs(spacer.bounding_box().min.Y - SEAT_Y) < EPS
        assert overlap(shell, over_box(spacer, (0, pull, 0))) < EPS
        assert all(overlap(spacer, s) < EPS for s in fixed if s is not spacer)

    board = pcb_reference()
    exits = {}
    for s in board.children:
        if s.label in ('USB_C', 'DC_barrel', 'power_terminal'):
            delta = (0, 0, 30)
        elif s.label in ('servo_socket_1', 'servo_socket_2', 'UART_header'):
            delta = (30, 0, 0)
        else:
            continue
        corridor = over_box(s, delta)
        assert overlap(shell, corridor) < EPS, s.label
        exits[s.label] = round(shell.distance_to(corridor), 2)

    # Check the complete moving envelope using conservative bounds in X/Y,
    # including the follower head, even for angles between sampled poses.
    # The full mechanism fits inside the hood's parallel side walls. The rear
    # limit is the catalog horn face. The Z range covers both ends of the stroke.
    from compact_shutter import (CRANK_LIMIT, CRANK_RADIUS, SLIDE_HALF_WIDTH,
                                 MOTOR_Z, TRAVEL, crank, crank_pose, linkage_pin)
    samples = [crank_pose(a, crank()) for a in (-CRANK_LIMIT, 0, CRANK_LIMIT)]
    samples += [linkage_pin(a) for a in (-CRANK_LIMIT, 0, CRANK_LIMIT)]
    # A rotating crank's forward/back faces are invariant under rotation around Y.
    front = min(part.bounding_box().min.Y for part in samples)
    from compact_shutter import MOTOR_X, PADDLE_WIDTH
    left = min(MOTOR_X - 10.5, -SLIDE_HALF_WIDTH)
    right = max(SLIDE_HALF_WIDTH, MOTOR_X + CRANK_RADIUS + 2.8)
    lower, upper = -PADDLE_WIDTH / 2, max(TRAVEL + 28, MOTOR_Z + CRANK_RADIUS + 2.8)
    rear = 0
    sweep = box(right-left, rear-front, upper-lower,
                ((left+right)/2, (front+rear)/2, (upper+lower)/2))
    assert overlap(shell, sweep) < EPS
    assert shell.distance_to(sweep) > .5

    mesh_results = {}
    for name, count in [('compact_stack_cover', 1), ('compact_stack_base_and_cover', 2)]:
        mesh = trimesh.load_mesh(HERE/'print'/f'{name}.stl')
        pieces = mesh.split(only_watertight=False)
        assert len(pieces) == count and all(p.is_volume for p in pieces)
        assert abs(mesh.bounds[0, 2]) < EPS
        mesh_results[name] = {'solids': count, 'size_mm': mesh.extents.round(2).tolist()}
    return {
        'cover_size_xyz_mm': [round(v, 2) for v in shell.bounding_box().size],
        'bottom_above_eye_top_mm': round(BOTTOM_Z - eye().bounding_box().max.Z, 2),
        'top_above_eye_top_mm': round(TOP_Z - eye().bounding_box().max.Z, 2),
        'cover_solid_cm3': round(shell.volume/1000, 3),
        'straight_front_removal_verified_mm': pull,
        'conservative_shutter_swept_box_clearance_to_cover_mm': round(shell.distance_to(sweep), 3),
        'cover_to_servo_mm': round(shell.distance_to(next(s for s in fixed if 'upright_ST3215' in s.label)), 3),
        'cover_to_populated_pcb_mm': round(shell.distance_to(board), 3),
        'shell_clearance_from_connector_body_extruded_30mm_in_mating_direction_mm': exits,
        'cover_screw_engagement_mm': round(FRONT_SCREW_LENGTH - (SEAT_Y-FRONT_Y-BORE_DEPTH), 2),
        'carrier_screw_engagement_mm': round(12 - (PLATE_REAR + JOIN_THICKNESS - PILOT_Y), 2),
        'meshes': mesh_results,
    }


if __name__ == '__main__':
    result = review()
    report = json.dumps(result, indent=2)
    (HERE/'reports'/'servo_cover_fit.json').write_text(report+'\n', encoding='utf-8')
    print(report)
