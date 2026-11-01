"""Regression: STL triangle soup must become a closed indexed 3MF with an open bore."""
import importlib.util
from pathlib import Path
import unittest
import xml.etree.ElementTree as ET

import numpy as np
import trimesh

HELPER_PATH = Path(__file__).parent/'camera-mount-remaining'/'prepare_project.py'
spec = importlib.util.spec_from_file_location('native_mesh_helpers', HELPER_PATH)
helper = importlib.util.module_from_spec(spec)
spec.loader.exec_module(helper)


class NativeMeshTests(unittest.TestCase):
    def test_triangle_soup_exports_shared_indices_without_filling_the_hole(self):
        original = trimesh.creation.annulus(r_min=2.75, r_max=9, height=14.8, sections=64)
        soup = trimesh.Trimesh(vertices=original.triangles.reshape(-1, 3),
            faces=np.arange(original.faces.size).reshape(-1, 3), process=False)
        self.assertFalse(soup.is_watertight)
        xml = ET.fromstring(helper.mesh_xml({'part_id': '1'}, soup, np.zeros(3)))
        ns = {'c': helper.CORE}
        vertices = np.array([[float(v.get(a)) for a in 'xyz']
                             for v in xml.findall('.//c:vertex', ns)])
        faces = np.array([[int(f.get(a)) for a in ('v1', 'v2', 'v3')]
                          for f in xml.findall('.//c:triangle', ns)])
        exported = trimesh.Trimesh(vertices=vertices, faces=faces, process=False)
        self.assertTrue(exported.is_watertight)  # No repair/merge in this check.
        self.assertEqual(exported.body_count, 1)
        self.assertTrue(exported.is_winding_consistent)
        np.testing.assert_array_equal(vertices[faces], soup.vertices[soup.faces])
        # The exported bore must pass light; a ray through its surrounding
        # bearing wall must hit both surfaces. This catches accidental caps.
        hits, ray_indices, _ = exported.ray.intersects_location(
            ray_origins=[[0, 0, -20], [3.5, 0, -20]],
            ray_directions=[[0, 0, 1], [0, 0, 1]])
        self.assertEqual(np.count_nonzero(ray_indices == 0), 0)
        self.assertEqual(np.count_nonzero(ray_indices == 1), 2)

    def test_open_mesh_is_rejected_instead_of_silently_repaired(self):
        with self.assertRaisesRegex(ValueError, 'closed'):
            helper.indexed_mesh(trimesh.Trimesh(vertices=[[0, 0, 0], [1, 0, 0], [0, 1, 0]],
                                               faces=[[0, 1, 2]], process=False))


if __name__ == '__main__':
    unittest.main()
