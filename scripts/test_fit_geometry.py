"""Independent grid samples for the hybrid primitive fitter."""
from itertools import product
import math
import unittest

from miliastra.native import model_gia
from miliastra.native.fit_geometry import fit_grid, raster_grid


RED = (201, 32, 62)
BLUE = (36, 85, 116)


def samples(shape, dims, axis=1, sign=1):
    grid = {}
    for point in product(*(range(d) for d in dims)):
        distances = [(v + 0.5) / d for v, d in zip(point, dims)]
        radius = 0.5
        if shape == 'cone':
            h = distances[axis]
            radius *= 1 - h if sign > 0 else h
        radius2 = sum((v - 0.5)**2 for i, v in enumerate(distances)
                      if shape == 'sphere' or i != axis)
        if radius2 <= radius**2 + 1e-14:
            grid[point] = RED
    return grid


def tilted_samples(direction, half, radius):
    grid = {}
    length = math.hypot(*direction)
    extent = math.ceil(math.hypot(half, radius))
    for x, y, z in product(range(-extent, extent), repeat=3):
        center = (x + 0.5, y + 0.5, z + 0.5)
        t = sum(a*b for a, b in zip(center, direction)) / length
        if abs(t) <= half and sum(v*v for v in center) - t*t <= radius*radius:
            grid[x + 3, y - 5, z + 2] = BLUE
    return grid


def section_samples(axis, radii, cutout=lambda x, y: False):
    grid = {}
    for h, radius in enumerate(radii):
        span = range(-math.ceil(radius), math.ceil(radius))
        for x, y in product(span, span):
            if math.hypot(x + .5, y + .5) < radius and not cutout(x + .5, y + .5):
                point = [x, y]
                point.insert(axis, h)
                grid[tuple(point)] = BLUE
    return grid


class TestFitGeometry(unittest.TestCase):
    def check_sections(self, grid):
        baseline, _ = fit_grid(grid)
        parts, stats = fit_grid(grid, tolerance=.04)
        self.assertLess(len(parts), len(baseline))
        self.assertEqual((stats['added_cells'], stats['missing_cells']), (0, 0))
        self.assertEqual(raster_grid(parts), grid)
        self.assertTrue(all(not p['solid'] for p in parts))
        self.assertEqual(fit_grid(dict(reversed(grid.items())), tolerance=.04,
                                  max_parts=len(parts)), (parts, stats))
        spec = {'schema': 1, 'name': 'sections', 'parts': parts, 'separate_coplanar': False}
        decoded = model_gia.decode(model_gia.encode(model_gia.normalize(spec)))
        self.assertEqual(raster_grid(decoded[0]['parts']), grid)
        return parts

    def test_stacked_fractional_disks(self):
        for axis in range(3):
            with self.subTest(axis=axis):
                grid = section_samples(axis, (4.2, 4.2, 6.4, 6.4, 6.4, 3.6))
                parts = self.check_sections(grid)
                self.assertEqual([p['shape'] for p in parts], ['cylinder']*3)
                self.assertEqual([p['scale'][1] for p in parts], [2, 3, 1])

    def test_round_layer_keeps_flat_side_against_collision_cell(self):
        grid = section_samples(2, (4.2, 4.2, 6.4, 6.4, 6.4, 3.6))
        side, _ = fit_grid(grid, tolerance=.04, blocked={(6, 0, 3)})
        cap, _ = fit_grid(grid, tolerance=.04, blocked={(0, 0, 6)})
        self.assertEqual(raster_grid(side), grid)
        self.assertEqual(raster_grid(cap), grid)
        self.assertEqual(sum(p['shape'] == 'cylinder' for p in cap), 3)
        middle = [p for p in side if p['position_m'][2] == 3.5]
        self.assertEqual({p['shape'] for p in middle}, {'cube'})

    def test_diagonal_strips_preserve_ring_and_open_arc(self):
        for axis, open_arc in product(range(3), (True, False)):
            with self.subTest(axis=axis, open_arc=open_arc):
                grid = section_samples(axis, (8, 8), lambda x, y:
                                       math.hypot(x, y) < 6 or (open_arc and y < 0 and abs(x) < 2))
                parts = self.check_sections(grid)
                self.assertGreater(sum(abs(p['rotation_deg'][axis]) == 45 for p in parts), 1)
                self.assertTrue(all(min(p['scale']) > .7 for p in parts))
                # Strips occupy disjoint cell centres, even at the ends of an arc.
                self.assertEqual(sum(len(raster_grid([part])) for part in parts), len(grid))

    def test_diagonal_scan_is_bounded(self):
        part = {'shape': 'cube', 'color': BLUE, 'rotation_deg': [0, -45, 0],
                'position_m': [0, 0, 0], 'scale': [10**6, 1, 1]}
        with self.assertRaisesRegex(ValueError, '回读上限'):
            raster_grid([part], max_cells=100)

    def check_curve(self, grid, shape):
        exact, _ = fit_grid(grid)
        self.assertGreater(len(exact), 1)
        self.assertEqual({p['shape'] for p in exact}, {'cube'})
        self.assertEqual(raster_grid(exact), grid)
        parts, stats = fit_grid(grid, tolerance=0.01)
        self.assertEqual(stats['shape_counts'], {shape: 1})
        self.assertEqual((stats['added_cells'], stats['missing_cells']), (0, 0))
        self.assertFalse(parts[0]['solid'])
        self.assertEqual(raster_grid(parts), grid)
        elements = model_gia.normalize({'schema': 1, 'name': 'fit',
                                        'parts': parts, 'separate_coplanar': False})
        decoded = model_gia.decode(model_gia.encode(elements))
        self.assertEqual(raster_grid(decoded[0]['parts']), grid)
        return parts[0]

    def test_sphere_and_ellipsoid(self):
        for dims in [(9, 9, 9), (12, 16, 14)]:
            with self.subTest(dims=dims):
                grid = samples('sphere', dims)
                part = self.check_curve(grid, 'sphere')
                self.assertEqual(part['scale'], list(dims))

    def test_distinct_radial_scales_and_rotations(self):
        for axis, scale, up, down in [
            (0, [16, 12, 14], [0, 0, -90], [0, 0, 90]),
            (1, [12, 16, 14], [0, 0, 0], [180, 0, 0]),
            (2, [12, 14, 16], [90, 0, 0], [-90, 0, 0]),
        ]:
            for shape, sign in [('cylinder', 1), ('cone', 1), ('cone', -1)]:
                with self.subTest(shape=shape, axis=axis, sign=sign):
                    part = self.check_curve(samples(shape, (12, 16, 14), axis, sign), shape)
                    self.assertEqual(part['scale'], scale)
                    self.assertEqual(part['rotation_deg'], up if sign > 0 else down)
                    self.assertEqual(part['position_m'], [6, 8, 7])

    def test_tilted_rod_and_disk_round_trip(self):
        for half, radius in [(14, 5), (4, 8)]:
            with self.subTest(half=half, radius=radius):
                grid = tilted_samples((1, 2, 3), half, radius)
                part = self.check_curve(grid, 'cylinder')
                self.assertEqual(part['position_m'], [3, -5, 2])
                self.assertEqual(part['scale'][0], part['scale'][2])
                self.assertNotEqual(part['rotation_deg'][1], 0)
                reverse = dict(reversed(grid.items()))
                self.assertEqual(fit_grid(reverse, tolerance=0.01)[0], [part])

    def test_tilted_cylinder_never_adds_cells(self):
        grid = tilted_samples((11, -14, 4), 8, 3)
        parts, stats = fit_grid(grid, tolerance=0.04)
        self.assertEqual(stats['shape_counts'], {'cylinder': 1})
        restored = raster_grid(parts, max_cells=len(grid))
        self.assertLessEqual(restored.items(), grid.items())
        self.assertEqual(stats['missing_cells'], len(grid) - len(restored))
        self.assertLessEqual(stats['missing_cells'], 0.04 * len(grid))
        # A hole at the centre cannot be hidden by a large overlap score.
        del grid[3, -5, 2]
        parts, _ = fit_grid(grid, tolerance=0.04)
        self.assertEqual(raster_grid(parts), grid)

    def test_tilted_scan_is_bounded(self):
        part = {'shape': 'cylinder', 'color': BLUE, 'rotation_deg': [30, 40, 0],
                'position_m': [0, 0, 0], 'scale': [1, 10**6, 1]}
        with self.assertRaisesRegex(ValueError, '回读上限'):
            raster_grid([part], max_cells=100)

    def test_differently_coloured_end_caps_recover_short_barrel(self):
        core = tilted_samples((1, 2, 3), 4, 5)
        caps = {p: RED for p in tilted_samples((1, 2, 3), 6, 5) if p not in core}
        grid = {**core, **caps}
        parts, stats = fit_grid(grid, tolerance=.04)
        self.assertEqual(stats['shape_counts'], {'cylinder': 3})
        self.assertEqual(raster_grid(parts), grid)
        self.assertEqual(fit_grid(dict(reversed(grid.items())), tolerance=.04)[0], parts)

    def test_near_axis_disk_retains_both_full_layers(self):
        grid = tilted_samples((0, 20, 1), 1, 5.5)
        parts, _ = fit_grid(grid, tolerance=0.04)
        self.assertEqual({tuple(p['rotation_deg']) for p in parts}, {(0, 0, 0)})
        self.assertEqual(raster_grid(parts), grid)

    def test_preserve_door_and_negative_coordinates(self):
        grid = {p: RED for p in product(range(-8, 8), range(16), range(2))
                if abs(p[0] + 0.5) > 3 or p[1] >= 11}
        parts, stats = fit_grid(grid, tolerance=0.05)
        self.assertEqual(stats['shape_counts'], {'cube': 3})
        self.assertEqual(raster_grid(parts), grid)

    def test_alternative_box_order_can_meet_budget(self):
        # XYZ slices the long post into three pieces. Y first keeps it intact.
        grid = {(x, y, z): RED for x, y in [(0, 1), (1, 0), (1, 1), (1, 2)]
                for z in range(-4, 1)}
        parts, stats = fit_grid(grid, max_parts=2)
        self.assertEqual(stats['shape_counts'], {'cube': 2})
        self.assertEqual(raster_grid(parts), grid)
        self.assertEqual(fit_grid(dict(reversed(grid.items()))), (parts, stats))
        with self.assertRaisesRegex(ValueError, 'max_parts'):
            fit_grid(grid, max_parts=1)

    def test_avoid_filling_a_thin_bore(self):
        grid = samples('cylinder', (17, 12, 17))
        for y in range(12):
            del grid[8, y, 8]
        parts, stats = fit_grid(grid, tolerance=0.05)
        self.assertEqual(stats['added_cells'], 0)
        self.assertEqual(raster_grid(parts), grid)

    def test_preserve_gap_between_components(self):
        grid = samples('sphere', (9, 9, 9))
        del grid[0, 2, 4]
        grid[-1, 2, 4] = RED
        parts, _ = fit_grid(grid, tolerance=0.04)
        self.assertEqual(raster_grid(parts), grid)

    def test_error_is_local_and_blocked_cells_are_preserved(self):
        sphere = samples('sphere', (11, 11, 11))
        edge = min(sphere)
        grid = sphere.copy()
        del grid[edge]
        parts, stats = fit_grid(grid, tolerance=0.01)
        self.assertEqual(stats['added_cells'], 1)
        self.assertEqual(raster_grid(parts), sphere)
        protected, _ = fit_grid(grid, tolerance=0.01, blocked={edge: BLUE})
        self.assertEqual(raster_grid(protected), grid)
        # A distant component must not dilute the damaged sphere's error.
        grid.update({(10**9, y, z): RED for y in range(50) for z in range(50)})
        parts, _ = fit_grid(grid, tolerance=0.001)
        self.assertEqual(raster_grid(parts), grid)
        grid[edge] = BLUE
        parts, stats = fit_grid(grid, tolerance=0.01)
        self.assertEqual(stats['components'], 3)
        self.assertEqual(raster_grid(parts), grid)

    def test_missing_cell_and_order_independence(self):
        grid = samples('sphere', (11, 11, 11))
        target = grid.copy()
        x, y, z = min(grid)
        grid[x, y - 1, z] = RED
        grid[-7, 3, 1] = BLUE
        target[-7, 3, 1] = BLUE
        parts, stats = fit_grid(grid, tolerance=0.01)
        self.assertEqual(stats['missing_cells'], 1)
        self.assertEqual(raster_grid(parts), target)
        self.assertEqual(fit_grid(dict(reversed(grid.items())), tolerance=0.01), (parts, stats))

    def test_checkerboard_and_limits(self):
        grid = {p: BLUE if sum(p) % 2 else RED for p in product(range(8), repeat=3)}
        parts, stats = fit_grid(grid, tolerance=0.03)
        self.assertEqual(stats['components'], len(grid))
        self.assertEqual(len(parts), len(grid))
        self.assertEqual(raster_grid(parts), grid)
        with self.assertRaisesRegex(ValueError, 'max_parts'):
            fit_grid(grid, max_parts=100)
        with self.assertRaisesRegex(ValueError, 'max_cells'):
            raster_grid(parts, max_cells=500)

    def test_raster_allows_float32_noise_but_rejects_shift(self):
        grid = {(0, 0, 0): RED}
        part = fit_grid(grid)[0][0]
        part['position_m'][0] += 0.0002
        part['scale'][1] -= 0.0001
        self.assertEqual(raster_grid([part]), grid)
        part['position_m'][0] += 0.03
        with self.assertRaises(ValueError):
            raster_grid([part])

    def test_reject_bad_inputs(self):
        grid = {(0, 0, 0): RED}
        for bad in [None, {}, {(0, 0): RED}, {(1.2, 0, 1): BLUE},
                    {(1, 0, 1): (0, 256, 0)}, {(1, 2, 3): (0, True, 0)}]:
            with self.assertRaises(ValueError):
                fit_grid(bad)
        for bad in [-1, 1, True, float('nan'), float('inf')]:
            with self.assertRaises(ValueError):
                fit_grid(grid, tolerance=bad)
        part = fit_grid(grid)[0][0]
        for change in [{'rotation_deg': [0, 15, 0]}, {'shape': 'unknown'},
                       {'position_m': [0, 0, 0]}, {'scale': [1, -1, 1]},
                       {'scale': [10**7, 1, 1]}, {'color': BLUE}]:
            with self.assertRaises(ValueError):
                raster_grid([part, {**part, **change}])


if __name__ == '__main__':
    unittest.main()
