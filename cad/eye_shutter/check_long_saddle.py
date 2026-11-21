"""Inspect the exported 29 mm saddle mesh and its seated servo STEP."""
import json
from pathlib import Path

from build123d import GeomType, import_step
import trimesh

from check_cover import overlap
from compact_shutter import guides
from removable_cover import cover
from shutter_parts import box
from stacked_adapter import carrier, saddle

HERE = Path(__file__).resolve().parent


def review(*, down=False):
    name = 'compact_stack_saddle_29mm'
    fit_stem = name + ('_60mm_down_servo_fit' if down else '_servo_fit')
    mesh_stem = name + ('_gap_60mm_down_30mm_depth' if down else '_gap_60mm_grip')
    fit = import_step(HERE / (fit_stem + '.step'))
    base, motor = fit.children[:2]
    assert base.is_valid and len(base.solids()) == 1
    assert motor.is_valid and len(motor.solids()) > 1
    assert all(overlap(base, s) < 1e-5 for s in (
        motor, guides(), carrier(), cover(), box(29, 32, 32, (0, 16, 0))))
    # Material above the case supports contains all four servo lands and
    # the carrier interface. Both directions of the solid difference must be empty.
    upper = box(100, 150, 100, (0, 30, 76))
    original = saddle().intersect(upper)
    revised = base.intersect(upper)
    shared_upper = overlap(original, revised)
    assert abs(original.volume - shared_upper) < 1e-5 and abs(revised.volume - shared_upper) < 1e-5

    seats = [f for f in base.faces() if f.geom_type == GeomType.PLANE
             and 24.8 < f.center().Z < 25.2 and f.normal_at().Z > .99]
    case = [f for f in motor.faces() if f.geom_type == GeomType.PLANE
            and 24.8 < f.center().Z < 25.2 and f.normal_at().Z < -.99]
    contact = []
    for pad in sorted(seats, key=lambda f: f.center().Y):
        shared = [pad.intersect(f) for f in case]
        area = sum(face.area for s in shared if s is not None for face in s.faces())
        assert abs(pad.area - area) < .001
        contact.append(round(area, 3))
    assert contact == [42.004, 56.005]

    mesh = trimesh.load_mesh(HERE / 'print' / (mesh_stem + '.stl'))
    assert mesh.is_volume and len(mesh.split(only_watertight=False)) == 1
    # Rear-end-down print orientation: installed +Z maps to mesh +Y,
    # installed +Y to mesh -Z. Probe the STL itself, including its actual seats.
    mid_z, rear_y = base.bounding_box().center().Z, base.bounding_box().max.Y
    stations = (2.5, 17, 31.5) if down else (1, 30, 59)
    gaps = []
    for level in ((12, -14, -41) if down else (10,)):
        for station in stations:
            origin = [0, level - mid_z, rear_y - station]
            hits, _, _ = mesh.ray.intersects_location([origin, origin], [[1, 0, 0], [-1, 0, 0]],
                                                      multiple_hits=False)
            assert len(hits) == 2
            gaps.append(round(float(hits[:, 0].max() - hits[:, 0].min()), 3))
    assert all(g == 29.0 for g in gaps)
    depth, drops = [], []
    seat, _, _ = mesh.ray.intersects_location([[9, -mid_z, rear_y - 5]], [[0, 1, 0]], multiple_hits=False)
    assert len(seat) == 1
    for x in (-16, 16):
        hits, _, _ = mesh.ray.intersects_location([[x, 10 - mid_z, -2]], [[0, 0, 1]])
        assert len(hits) == 2
        depth.append(round(float(hits[:, 2].max() - hits[:, 2].min()), 3))
        tip, _, _ = mesh.ray.intersects_location([[x, mesh.bounds[0, 1] - 2, rear_y - 17]],
                                                 [[0, 1, 0]], multiple_hits=False)
        assert len(tip) == 1
        drops.append(round(float(seat[0, 1] - tip[0, 1]), 3))
    assert depth == ([30.0, 30.0] if down else [60.0, 60.0])
    assert drops == ([60.0, 60.0] if down else [11.6, 11.6])

    return {'clear_jaw_gap_samples_mm': gaps, 'jaw_drop_from_eye_top_mm': drops,
            'jaw_front_to_back_mm': depth, 'overall_front_to_back_mm': round(float(mesh.extents[2]), 2),
            'outside_width_mm': round(float(mesh.extents[0]), 2),
            'mesh_solids': 1, 'mesh_watertight': mesh.is_watertight,
            'installed_case_contact_area_mm2': contact,
            'seat_center_spacing_mm': round(abs(seats[0].center().Y - seats[1].center().Y), 3),
            'servo_interference_mm3': round(overlap(base, motor), 6)}


if __name__ == '__main__':
    import argparse
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--down', action='store_true', help='Check the version with 60 mm vertical jaws.')
    down = parser.parse_args().down
    result = json.dumps(review(down=down), indent=2)
    report = 'saddle_60mm_down_fit.json' if down else 'long_saddle_fit.json'
    (HERE / 'reports' / report).write_text(result + '\n', encoding='utf-8')
    print(result)
