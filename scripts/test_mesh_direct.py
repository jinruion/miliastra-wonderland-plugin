"""Geometry-only GLB fixtures and open meshes for direct shape recognition."""
from itertools import product
import math
import unittest

import model_preview
import model_web
from miliastra.native import mesh_source
from miliastra.native.mesh_direct import detect


BLUE = (20, 116, 214)
GOLD = (249, 175, 68)
CENTER = (-2.7, 6, 2.1)
ANGLES = (42, 35, 18)


def _mesh(template, angles=ANGLES, scale=(4, 3, 2), center=CENTER, color=BLUE):
    part = {'template_id': template, 'position_m': center, 'rotation_deg': angles,
            'scale': scale, 'colour': {'rgb': int.from_bytes(color), 'opacity': 100}}
    return mesh_source.read_mesh(model_web.glb([part]), '.glb')[0]


def _world(point):
    return tuple(x+y for x, y in zip(CENTER, model_preview._rotate(point, ANGLES)))


def _tiles(omit=None):
    triangles = []
    for i, j in product(range(-2, 2), range(-3, 3)):
        if (i, j) == omit:
            continue
        a, b, c, d = [_world(p) for p in ((i, j, 0), (i+1, j, 0), (i+1, j+1, 0), (i, j+1, 0))]
        triangles.extend(((a, b, c, GOLD), (a, c, d, GOLD)))
    return triangles


class MeshDirectTest(unittest.TestCase):
    def assert_residual(self, triangles, **kwargs):
        parts, remaining, counts = detect(triangles, **kwargs)
        self.assertEqual(parts, [])
        self.assertEqual(counts['residual_triangles'], len(triangles))
        self.assertTrue(all(a is b for a, b in zip(triangles, remaining, strict=True)))

    def test_rotated_boxes_ellipsoids_cylinders_and_cones(self):
        # Distinct dimensions let us match the fitted axes even when equivalent
        # representations swap radial axes or flip the sign of a symmetric shape.
        for tid, shape in [(10009001, 'cube'), (10009002, 'sphere'),
                           (10009008, 'cylinder'), (10009009, 'cone')]:
            for angles in ((0, 0, 0), (90, 15, 32), (180, 0, 0), ANGLES):
                with self.subTest(shape=shape, angles=angles):
                    faces = _mesh(tid, angles)
                    parts, remaining, counts = detect(faces)
                    self.assertFalse(remaining)
                    self.assertEqual(counts['direct_shapes'], {shape: 1})
                    self.assertEqual(counts['direct_triangles'], len(faces))
                    part, = parts
                    self.assertLess(math.dist(part['position_m'], CENTER), 1e-5)
                    self.assertEqual(part['color'], list(BLUE))
                    self.assertFalse(part['solid'])
                    for v in ((1, 0, 0), (0, 1, 0), (0, 0, 1)):
                        i = v.index(1)
                        j = min(range(3), key=lambda k: abs(part['scale'][k] - (4-i)))
                        self.assertAlmostEqual(part['scale'][j], 4-i, places=5)
                        axis = [int(j == k) for k in range(3)]
                        actual = model_preview._rotate(axis, part['rotation_deg'])
                        expected = model_preview._rotate(v, angles)
                        dot = sum(a*b for a, b in zip(actual, expected))
                        if shape == 'cone' and i == 1:
                            self.assertEqual(j, 1)
                            self.assertGreater(dot, 0)
                        self.assertAlmostEqual(abs(dot), 1, places=5)

    def test_ball_and_tessellation_error_limit(self):
        faces = _mesh(10009002, scale=(3, 3, 3))
        parts, remaining, _ = detect(faces)
        self.assertFalse(remaining)
        self.assertEqual(parts[0]['shape'], 'sphere')
        self.assertLess(math.dist(parts[0]['scale'], (3, 3, 3)), 1e-5)
        # All vertices still fit exactly, but individual facets are too coarse.
        self.assert_residual(faces, tolerance=.001)
        self.assert_residual(_mesh(10009008), tolerance=.001)
        self.assert_residual(_mesh(10009009), tolerance=0)

    def test_tiled_rectangle_and_unmatched_triangle(self):
        spare = ((0, 0, 0), (0, 2, 0), (0, 0, 1), BLUE)
        parts, remaining, counts = detect(_tiles() + [spare])
        self.assertEqual(remaining, [spare])
        self.assertEqual(counts['direct_sheets'], 1)
        part, = parts
        self.assertEqual(part['shape'], 'cube')
        self.assertEqual(part['color'], list(GOLD))
        self.assertLess(math.dist(part['position_m'], CENTER), 1e-7)
        self.assertLess(math.dist(sorted(part['scale']), (.01, 4, 6)), 1e-7)
        for i, j in product((-1, 1), repeat=2):
            p = (part['scale'][0]*i/2, part['scale'][1]*j/2, 0)
            v = model_preview._rotate(p, part['rotation_deg'])
            corner = [x+y for x, y in zip(CENTER, v)]
            self.assertLess(min(math.dist(corner, _world((x, y, 0)))
                                for x, y in product((-2, 2), (-3, 3))), 1e-7)

    def test_multicolour_sheet_keeps_rectangular_patches_and_rejects_holes(self):
        faces = _tiles()
        tiled = [(*f[:3], BLUE if i < 24 else GOLD) for i, f in enumerate(faces)]
        for only_sheets in (False, True):
            parts, residual, counts = detect(tiled, only_sheets=only_sheets)
            self.assertFalse(residual)
            self.assertEqual(counts['direct_sheets'], 2)
            self.assertEqual([p['color'] for p in parts], [list(BLUE), list(GOLD)])
            for part in parts:
                self.assertLess(math.dist(sorted(part['scale']), (.01, 2, 6)), 1e-7)
        self.assert_residual(tiled[:14] + tiled[16:])
        self.assert_residual([(*tiled[0][:3], GOLD)] + tiled[1:])

    def test_sheet_only_pass_keeps_the_closed_mesh(self):
        sphere = _mesh(10009002)
        parts, remaining, counts = detect(sphere + _tiles(), only_sheets=True)
        self.assertEqual(remaining, sphere)
        self.assertEqual(counts['direct_sheets'], 1)
        self.assertEqual(len(parts), 1)

    def test_spherical_cap_is_not_a_complete_ball(self):
        # Every point, even on the triangulated lid, lies on the same sphere.
        faces = []
        ring = [(0, 0, 1)] * 24
        for angle in (.08, .16, .24):
            outer = [(math.sin(angle)*math.cos(t), math.sin(angle)*math.sin(t), math.cos(angle))
                     for t in (i*math.tau/24 for i in range(24))]
            for i, p in enumerate(outer):
                faces.append((p, outer[i-1], ring[i], BLUE))
                if ring[i] != ring[i-1]:
                    faces.append((outer[i-1], ring[i-1], ring[i], BLUE))
            ring = outer
        faces.extend((ring[0], p, q, BLUE) for p, q in zip(ring[1:], ring[2:]))
        self.assert_residual(faces)

    def test_holes_folds_open_solids_and_nonmanifold_edges(self):
        faces = _tiles()
        self.assert_residual(_tiles(omit=(0, 0)))
        self.assert_residual(_tiles(omit=(-2, -3)))
        self.assert_residual(faces + faces[:1])
        self.assert_residual(faces[1:])
        self.assert_residual(_mesh(10009001)[1:])
        self.assert_residual(_mesh(10009008)[1:])
        cube = _mesh(10009001)
        target = cube[0][0]
        self.assert_residual([(*(CENTER if p == target else p for p in tri[:3]), BLUE)
                              for tri in cube])

    def test_materials_may_separate_solids_but_not_peel_faces(self):
        box = _mesh(10009001, angles=(0, 0, 0), center=(0, 0, 0))
        neighbour = _mesh(10009001, angles=(0, 0, 0), center=(4, 0, 0), color=GOLD)
        parts, remaining, counts = detect(box + neighbour)
        self.assertFalse(remaining)
        self.assertEqual(counts['direct_sheets'], 0)
        self.assertCountEqual([p['color'] for p in parts], [list(BLUE), list(GOLD)])
        self.assert_residual([(*f[:3], GOLD) for f in box[:2]] + box[2:])

        class Textured(tuple):
            def sample(self, s, r):
                return GOLD

        self.assert_residual([(*box[0][:3], Textured(BLUE))] + box[1:])


if __name__ == '__main__':
    unittest.main()
