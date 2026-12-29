"""Checks on new GIL extents, their sparse terrain and offline travel."""
import tempfile
import unittest
from pathlib import Path

from authoring_io import DiagnosticError, read_json, write_json
from level_authoring import check_editor_version, compile_spec, initial_level
from level_inventory import container, fields, unique
from miliastra.native.scene_edits import place_generated_objects
from miliastra.native.scene_settings import fit_scene_range, level_range, terrain_settings
from miliastra.native.terrain_layout import terrain_cells, terrain_coverage

ROUTE = {'routes': [{'points_xz_m': [[-460, 0], [460, 0]], 'width_m': 10}]}
LEVEL = {'schema': 'miliastra-level-spec/v1', 'id': 'route'}


def grid(data):
    return terrain_settings(unique(fields(unique(container(data)[1], 7)), 1))['cells']


class TerrainTests(unittest.TestCase):
    def test_sparse_area_matches_legacy_bytes_in_native_axis_order(self):
        layout = {'areas': [{'min_xz_m': [-50, -50], 'max_xz_m': [-10, -35]}]}
        raw, _ = compile_spec({**LEVEL, 'terrain_layout': layout}, '.')
        self.assertEqual(raw, compile_spec({**LEVEL, 'map_size': [3, 8]}, '.')[0])
        self.assertEqual(grid(raw)[-1]['center_xz_m'], [-12.5, -37.5])

    def test_union_and_diagonal_cover(self):
        route = {'points_xz_m': [[-5, -5], [10, 10], [10, 25]], 'width_m': 2}
        areas = [{'min_xz_m': [-10, -10], 'max_xz_m': [0, 0]}]
        cells = terrain_cells({'areas': areas, 'routes': [route, route]})
        self.assertIn((-2, -2), cells)
        self.assertIn((0, 1), cells)
        self.assertIn((5, 2), cells)
        self.assertNotIn((5, -2), cells)
        route['points_xz_m'].reverse()
        self.assertEqual(cells, terrain_cells({'areas': areas, 'routes': [route]}))
        self.assertEqual(len(cells), len(set(cells)))

    def test_round_trip_does_not_add_a_cell_at_a_grid_corner(self):
        route = {'points_xz_m': [[268, 320], [-457, -345]], 'width_m': 9}
        cells = terrain_cells({'routes': [route]})
        self.assertEqual(len(cells), 784)
        self.assertNotIn((-31, -47), cells)
        route['points_xz_m'].reverse()
        self.assertEqual(terrain_cells({'routes': [route]}), cells)

    def test_reject_invalid_inputs_or_unsupported_budgets(self):
        for layout in (None, {}, {'extra': []}, {'areas': [None]}, {'routes': 9},
                       {'areas': [{'min_xz_m': [0, 0], 'max_xz_m': [500, 500]}]},
                       {'routes': [{'points_xz_m': [[0, 0], [500, 0]], 'width_m': 1}]},
                       {'routes': [{'points_xz_m': [[0, 0], [1, 1]], 'width_m': False}]},
                       {'routes': [{'points_xz_m': [[0, 0], [1, float('nan')]], 'width_m': 2}]}):
            with self.subTest(layout=layout), self.assertRaises(ValueError):
                compile_spec({**LEVEL, 'terrain_layout': layout}, '.')
        with self.assertRaisesRegex(ValueError, 'map_size'):
            compile_spec({**LEVEL, 'map_size': [1, 1], 'terrain_layout': ROUTE}, '.')
        with self.assertRaises(DiagnosticError) as error:
            compile_spec({**LEVEL, 'scene_size_m': 500, 'terrain_layout': ROUTE}, '.')
        self.assertEqual(error.exception.diagnostics[0]['scene_range']['outside'][0]['kind'], 'terrain')

    def test_produce_and_walk_920_metres(self):
        from miliastra.native.scene_settings import set_scene_size
        from miliastra.play.book import Book
        from miliastra.play.routes import Run
        from production_core import produce
        from scene_preview import preview
        with tempfile.TemporaryDirectory() as folder:
            base = Path(folder)
            scene = {'objects': [], 'terrain_layout': ROUTE,
                     'environment': {'terrain': [{'from_m': [452, 2], 'material': 'tile'}]}}
            write_json(base / 'game.json', {'schema': 'miliastra-game/v1', 'name': '长路', 'scene': scene})
            report = produce(base / 'game.json', base / 'out')
            raw = (base / 'out/level/level.gil').read_bytes()
            checked = read_json(base / 'out/level/terrain-coverage.json')
            self.assertEqual(checked['routes'][0]['continuous_m'], 920)
            self.assertEqual(checked['routes'][0]['status'], 'covered')
            self.assertEqual(checked['spawns'][0]['status'], 'covered')
            write_json(base / 'draft.json', {'schema': 1, 'version': '7.2', 'mode': 'beyond', **scene})
            for source, folder in [('draft.json', 'draft'), ('out/level/level.gil', 'final')]:
                drawn = preview(base / source, base / folder)
                self.assertEqual(drawn['views']['top']['min_m'], [-465, -5])
        check_editor_version(raw)
        self.assertEqual(len(grid(raw)), 372)
        self.assertEqual(sum(c['material'] == 1 for c in grid(raw)), 1)
        bounds = report['evidence']['level_generation']['scene_range']
        self.assertEqual(bounds['size_m'], [1000]*3)
        self.assertEqual(bounds['terrain'][0]['min_m'], [-465, -2.5, -5])
        short = initial_level('short')
        old = Run(Book(short))
        self.assertEqual(old.walk(old.world.players[0], [92, 1.25])['reason'], 'boundary')
        widened = Run(Book(set_scene_size(short, 500)))
        self.assertEqual(widened.walk(widened.world.players[0], [92, 1.25])['reason'], 'gap')
        run = Run(Book(raw))
        player = run.world.players[0]
        run.world.space.teleport(player, (-460, 0., 1.25))
        for i in range(1, 11):
            step = run.walk(player, [-460 + i*92, 1.25])
            self.assertTrue(step['reached'], step)
        self.assertAlmostEqual(player.character.pos[0], 460, places=2)

    def test_final_terrain_marks_first_gap_step_and_uncertain_slope(self):
        from miliastra.native.scene_settings import set_terrain_cells
        raw = initial_level('short')
        route = {'routes': [{'points_xz_m': [[0, 1], [80, 1]], 'width_m': 5}]}
        gap = terrain_coverage(raw, route)['routes'][0]
        self.assertEqual((gap['status'], gap['continuous_m']), ('gap', 50))
        for change, problem in [({'layers': 2}, 'step'), ({'layers': 2, 'slope': '+x'}, 'unknown')]:
            changed, _ = set_terrain_cells(raw, {'op': 'set_terrain_cells', 'terrain_id': 0x40000001,
                                                'version': '7.2', 'mode': 'beyond',
                                                'cells': [{'index': [113, 110], **change}]})
            issue = terrain_coverage(changed, route)['routes'][0]
            self.assertEqual((issue['status'], issue['continuous_m']), (problem, 15))


class BoundsTests(unittest.TestCase):
    def test_rotating_rod_and_unconfirmed_sweep(self):
        from miliastra.native.model_gia import add_elements_to_gil, normalize
        from miliastra.native.prefabs import author_objects
        from miliastra.native.scene_edits import add_native_movers
        part = {'name': '梁', 'shape': 'cube', 'position_m': [0, 0, 0], 'scale': [1, 1, 6]}
        elements = normalize({'schema': 1, 'elements': [{'key': 'bar', 'name': '梁', 'parts': [part]}]})
        raw, ids = add_elements_to_gil(initial_level('turn'), elements)
        for axis, status in [([0, 180, 0], 'outside'), ([180, 0, 0], 'partial')]:
            with self.subTest(turn=axis):
                moved, _ = add_native_movers(raw, {
                    'section': 4, 'entity_id': ids['bar'], 'version': '7.2', 'mode': 'beyond',
                    'motions': [{'name': '转动', 'active': True,
                                 'waypoints': [{'rotation_deg': axis, 'seconds': 1}]}]})
                level, _ = author_objects(moved, {'op': 'instantiate_object_templates', 'instances': [
                    {'key': 'a', 'name': '横杆', 'template_id': ids['bar'], 'position_m': [49, 0, 0]}]}, '.')
                bounds = level_range(level)
                self.assertEqual(bounds['status'], status)
                if status == 'outside':
                    self.assertAlmostEqual(bounds['outside'][0]['excess_m'][0], 2)
                else:
                    self.assertIn('possible_sweep_m', bounds['uncertain'][0])
                    self.assertEqual(fit_scene_range(level)[0], level)

    def test_rotated_box_and_unknown_model(self):
        obj = {'name': '梁', 'template_id': 10009001, 'position_m': [49, 0, 0],
               'rotation_deg': [0, 90, 0], 'scale': [1, 1, 8]}
        raw, _ = place_generated_objects(initial_level('edge'), [obj])
        bounds = level_range(raw)
        self.assertAlmostEqual(bounds['outside'][0]['excess_m'][0], 3)
        self.assertEqual(fit_scene_range(raw)[1]['size_m'], [500]*3)
        raw, _ = place_generated_objects(initial_level('unknown'), [{**obj, 'template_id': 20001925}])
        report = level_range(raw)
        self.assertEqual(report['status'], 'partial')
        self.assertEqual(report['uncertain'][0]['unknown_models'], [20001925])
        self.assertEqual(fit_scene_range(raw)[0], raw)

    def test_owner_local_child_and_rotated_path(self):
        from production_core import produce
        part = {'name': '杆', 'shape': 'cube', 'position_m': [0, 0, 3], 'scale': [1, 1, 4]}
        obj = {'key': 'arm', 'name': '长杆', 'model': 'rod', 'position_m': [40, 0, 0],
               'rotation_deg': [0, 90, 0], 'motion': {'move': {'offset_m': [0, 0, 6], 'seconds': 2}}}
        models = {'schema': 1, 'elements': [{'key': 'rod', 'name': '杆', 'parts': [part]}]}
        with tempfile.TemporaryDirectory() as folder:
            base = Path(folder)
            write_json(base / 'game.json', {'schema': 'miliastra-game/v1', 'name': '试验',
                                             'scene': {'objects': [obj], 'models': models}})
            result = produce(base / 'game.json', base / 'out')
        bounds = result['evidence']['level_generation']['scene_range']
        self.assertEqual(bounds['checked_parts'], 1)
        self.assertAlmostEqual(bounds['required_side_m'], 102)
        self.assertEqual(bounds['size_m'], [500]*3)


if __name__ == '__main__':
    unittest.main()
