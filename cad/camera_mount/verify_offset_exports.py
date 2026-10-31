"""Check the new offset mount's exact CAD and printable mesh exports."""
import importlib.util
import json
from pathlib import Path
import sys

from build123d import import_step
import trimesh

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
NAMES = ('offset_arm', 'offset_carrier', 'offset_assembly')


def bounds(shape):
    bb = shape.bounding_box()
    return [[float(v) for v in bb.min], [float(v) for v in bb.max]]


def max_delta(first, second):
    return max(abs(a - b) for aa, bb in zip(first, second) for a, b in zip(aa, bb))


def main():
    rows = []
    for name in NAMES:
        spec = importlib.util.spec_from_file_location(name, HERE / (name + '.step.py'))
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        source = module.gen_step()
        saved = import_step(str(HERE / (name + '.step')))
        assert saved.is_valid and source.is_valid, (name, 'invalid geometry')
        source_bounds, saved_bounds = bounds(source), bounds(saved)
        delta = max_delta(source_bounds, saved_bounds)
        assert delta < 1e-5, (name, 'STEP/source bounds', delta)
        row = {'name': name, 'bounds_mm': saved_bounds,
               'solid_count': len(saved.solids()), 'valid': True,
               'source_step_bound_delta_mm': delta}
        if name != 'offset_assembly':
            mesh = trimesh.load(str(HERE / (name + '.stl')), force='mesh')
            assert len(source.solids()) == 1 and source.volume > 0, (name, 'part connectivity')
            assert abs(source_bounds[0][2]) < 1e-5, (name, 'print bed datum')
            assert mesh.is_watertight and mesh.is_winding_consistent and mesh.volume > 0, (name, 'mesh topology')
            mesh_delta = max_delta(saved_bounds, mesh.bounds.tolist())
            assert mesh_delta < 0.04, (name, 'mesh bounds', mesh_delta)
            row.update(stl_watertight=True, stl_winding_consistent=True,
                       stl_faces=len(mesh.faces), stl_bound_delta_mm=mesh_delta,
                       cad_volume_mm3=source.volume, stl_volume_mm3=float(mesh.volume))
        rows.append(row)
    result = {'ok': True, 'models': rows}
    (HERE / 'reports' / 'offset-export-check.json').write_text(json.dumps(result, indent=2))
    print(json.dumps(result))


if __name__ == '__main__':
    main()
