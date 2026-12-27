"""Exercise volume sampling and reconstruct the native panels in world space."""
from itertools import product
import unittest
from unittest.mock import patch

from miliastra.native import mesh_fit
from model_preview import _rotate


STONE = (179, 143, 124)
BLUE = (37, 96, 167)


def _surface(cells):
    """Triangulate the boundary of unit cells, omitting shared faces."""
    triangles = []
    for cell in sorted(cells):
        for axis, sign in product(range(3), (-1, 1)):
            neighbour = list(cell)
            neighbour[axis] += sign
            if tuple(neighbour) in cells:
                continue
            quad = []
            for u, v in ((0, 0), (1, 0), (1, 1), (0, 1)):
                corner = list(cell)
                corner[axis] += int(sign > 0)
                corner[(axis + 1) % 3] += u
                corner[(axis + 2) % 3] += v
                quad.append(tuple(corner))
            if sign < 0:
                quad.reverse()
            a, b, c, d = quad
            triangles.extend(((a, b, c, STONE), (a, c, d, STONE)))
    return triangles


def _endpoints(panel):
    """Recover the two leg ends from a 20001925 panel's pivot and Unity angles."""
    _, sy, sz = panel['scale']
    for leg in ((0, 1.3 * sy, 0), (0, 0, -2.7 * sz)):
        delta = _rotate(leg, panel['rotation_deg'])
        yield tuple(round(p + d, 8) for p, d in zip(panel['position_m'], delta))


class MeshFitTest(unittest.TestCase):
    def test_shared_wall_does_not_cancel_an_overlapping_shell(self):
        # The narrow box shares its entire left face with the wider one. A
        # single odd/even scan over both would erase the left half of the mesh.
        small = _surface({(0, 0, 0)})
        large = [(*((x*2, y, z) for x, y, z in f[:3]), STONE) for f in small]
        interleaved = [face for pair in zip(large, small) for face in pair]
        for faces, side in ((large + small, 4), (interleaved, 4), (small + small, 8)):
            with self.subTest(side=side, interleaved=faces is interleaved):
                grid, panels, _, _, counts = mesh_fit.sample_mesh(faces, 8, 1)
                cells = product(range(8), range(side), range(side))
                self.assertEqual(grid, dict.fromkeys(cells, STONE))
                self.assertEqual(panels, [])
                self.assertEqual(counts['volumes'], 2)
                self.assertEqual(counts['overlapping_cells'], side**3)

    def test_coplanar_decal_keeps_its_colour_and_the_underlying_solid(self):
        cube = _surface({(0, 0, 0)})
        decal = [(*f[:3], BLUE) for f in cube[:2]]
        for faces in (decal + cube, cube + decal):
            grid, panels, _, _, counts = mesh_fit.sample_mesh(faces, 8, 2)
            self.assertEqual(grid, dict.fromkeys(product(range(8), repeat=3), STONE))
            self.assertEqual([p['color'] for p in panels], [list(BLUE)] * 2)
            self.assertEqual(counts['volumes'], 1)

    def test_numerically_collapsed_panel(self):
        face = ((100000, 100000, 0), (101000, 100500, 0),
                (100000.00000000001, 99999.99999999999, 0), STONE)
        with self.assertRaisesRegex(ValueError, '退化'):
            mesh_fit.sample_mesh([face], 48, 10)

    def test_touching_blocks_and_colour_from_all_six_sides(self):
        faces = _surface({(0, 0, 0)}) + _surface({(1, 0, 0)})
        grid, panels, *_ = mesh_fit.sample_mesh(faces, 8, 1)
        self.assertEqual((len(grid), panels), (8*4*4, []))
        faces = [(*f[:3], (i//2, 10, 20)) for i, f in enumerate(_surface({(0, 0, 0)}))]
        grid, *_ = mesh_fit.sample_mesh(faces, 8, 100)
        self.assertEqual(set(grid.values()), {f[3] for f in faces})

    def test_open_triangle_touches_closed_component_at_one_vertex(self):
        face = ((0, 0, 0), (-1, 0, 0), (0, -1, 0), BLUE)
        triangles = _surface({(0, 0, 0)}) + [face]
        grid, panels, origin, step, counts = mesh_fit.sample_mesh(triangles, 4, 10)
        self.assertEqual(origin, [-1, -1, 0])
        self.assertEqual(step, 0.5)
        self.assertEqual(grid, dict.fromkeys(product(range(2, 4), range(2, 4), range(2)), STONE))
        self.assertEqual((counts['volumes'], counts['panel_faces']), (1, 1))
        self.assertEqual(len(panels), 1)
        self.assertEqual(set(_endpoints(panels[0])), set(face[1:3]))

    def test_tunnel_preserves_both_walls_and_empty_centre(self):
        # A ray through the middle crosses four walls. Adjacent rays cross only two.
        cells = {(x, y, z) for x, y, z in product(range(5), repeat=3)
                 if x in (0, 4) or y in (0, 4)}
        grid, panels, _, _, counts = mesh_fit.sample_mesh(_surface(cells), 5, 20)
        self.assertEqual(grid, dict.fromkeys(cells, STONE))
        self.assertEqual(panels, [])
        self.assertEqual(counts['volumes'], 1)

    def test_subcell_closed_component_falls_back_to_panels(self):
        triangles = _surface({(0, 0, 0), (9, 0, 0)})
        grid, panels, _, _, counts = mesh_fit.sample_mesh(triangles, 4, 24)
        self.assertEqual(grid, {})
        self.assertEqual(counts['panel_faces'], 24)
        self.assertEqual(len(panels), 24)
        self.assertTrue(all(not p['solid'] for p in panels))

    def test_right_triangle_single_panel_including_vertical_leg(self):
        a = (3, -1, 7)
        for b, c in [((5, 0, 9), (4, -5, 8)), ((5, -1, 9), (3, 2, 7)),
                     ((5, -1, 9), (3, -4, 7))]:
            with self.subTest(b=b, c=c):
                grid, panels, *_ = mesh_fit.sample_mesh([(b, c, a, BLUE)], 16, 1)
                self.assertEqual(grid, {})
                self.assertEqual(len(panels), 1)
                panel = panels[0]
                self.assertEqual(panel['template_id'], 20001925)
                self.assertEqual(panel['color'], list(BLUE))
                self.assertFalse(panel['solid'])
                self.assertEqual(tuple(panel['position_m']), a)
                self.assertEqual(set(_endpoints(panel)), {b, c})

    def test_split_oblique_triangle_and_enforce_actual_panel_budget(self):
        a, b, c = (0, -1, 2), (6, 2, 8), (3, -2, 4)
        faces = [(a, b, c, BLUE)]
        _, panels, _, step, counts = mesh_fit.sample_mesh(faces, 100, 2)
        self.assertEqual(counts['panel_faces'], 1)
        self.assertEqual(len(panels), 2)
        for panel in panels:
            for actual, expected in zip(panel['position_m'], (2, 0, 4)):
                self.assertAlmostEqual(actual, expected)
            self.assertAlmostEqual(panel['scale'][0] * 0.1, step / 8)
        self.assertCountEqual([set(_endpoints(p)) for p in panels], [{a, c}, {b, c}])
        with self.assertRaisesRegex(ValueError, '预算'):
            mesh_fit.sample_mesh(faces, 100, 1)

    def test_cell_limit_across_individual_and_combined_volumes(self):
        triangles = _surface({(0, 0, 0), (2, 0, 0)})
        for limit in (7, 15):
            with self.subTest(limit=limit), patch.object(mesh_fit, 'MAX_CELLS', limit):
                with self.assertRaisesRegex(ValueError, '体素上限'):
                    mesh_fit.sample_mesh(triangles, 6, 20)


if __name__ == '__main__':
    unittest.main()
