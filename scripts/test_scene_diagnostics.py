"""Read back independent GIL fixtures, never a game project or an editor installation."""
from contextlib import redirect_stdout
from io import StringIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from authoring_io import sha, write_json
from level_authoring import initial_level, set_section
from miliastra.native import model_gia, prefabs
from miliastra.native.scene_diagnostics import diagnose
from miliastra.native.scene_edits import add_native_movers
from scene_authoring import main


def cube(x, top, width=1, height=None, **extra):
    height = top if height is None else height
    return {'shape': 'cube', 'position_m': [x, top-height/2, 0], 'scale': [width, height, 3], **extra}


class SceneDiagnosticsTests(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / 'test.gil'
        self.raw = initial_level('test')
        self.path.write_bytes(self.raw)

    def place(self, parts, waypoints=None, **options):
        spec = {'schema': 1, 'parts': parts, 'separate_coplanar': False, **options}
        raw, ids = model_gia.add_elements_to_gil(self.raw, model_gia.normalize(spec))
        if waypoints:
            raw, _ = add_native_movers(raw, {
                'entity_id': ids['model'], 'section': 4, 'version': '7.3', 'mode': 'beyond',
                'motions': [{'name': '运动', 'active': True, 'waypoints': waypoints}],
            })
        raw, _ = prefabs.author_objects(raw, {'op': 'instantiate_object_templates', 'instances': [
            {'key': 'box', 'name': '桥', 'template_id': ids['model'], 'position_m': [0, 0, 0]}]}, '.')
        self.path.write_bytes(raw)

    def check(self, y=0, points=None, **records):
        raw = self.path.read_bytes()
        report = diagnose(self.path, {'schema': 1, 'input_sha256': sha(raw), **records,
                                      'routes': [{'name': '桥', 'points_m': points or [[-2, y, 0], [2, y, 0]]}]})
        self.assertEqual(raw, self.path.read_bytes())
        self.assertEqual(report['checks']['host'], 'not_checked')
        return report

    def test_cli_and_separate_load_measurements(self):
        no_data = diagnose(self.path)
        self.assertEqual(no_data['loads']['source'], 'not_supplied')
        self.assertEqual(no_data['checks']['routes'], 'not_supplied')
        sample = {'kind': 'client', 'metric': '内存', 'unit': 'MB', 'value': 120, 'limit': 100,
                  'position_m': [0, 0, 0], 'time_s': 5}
        evidence = self.path.with_suffix('.json')
        write_json(evidence, {'schema': 1, 'input_sha256': no_data['input_sha256'], 'loads': [
            sample, dict(sample, value=200, limit=200), dict(sample, kind='server', value=25, limit=20)]})
        with redirect_stdout(StringIO()) as stream:
            self.assertEqual(main(['diagnose', str(self.path), '--evidence', str(evidence)]), 0)
        result = json.loads(stream.getvalue())
        self.assertEqual(result['evidence_sha256'], sha(evidence.read_bytes()))
        self.assertEqual([p['sample'] for p in result['loads']['peaks']], [2, 0])
        self.assertEqual([p['ratio'] for p in result['loads']['over_limit']], [1.25, 1.2])
        self.assertEqual(result['loads']['source'], 'caller_report')
        self.assertEqual(result['checks']['editor'], 'not_checked')

    def test_invalid_input_fails_before_claiming_coverage(self):
        with self.assertRaisesRegex(ValueError, 'input_sha256'):
            diagnose(self.path, {'schema': 1, 'input_sha256': '0'*64})
        load = {'kind': 'static', 'metric': '计算', 'unit': '点', 'value': 3, 'limit': 10}
        for bad in ({'value': True}, {'value': -1}, {'limit': 0}, {'time_s': float('inf')},
                    {'kind': 'gpu'}, {'direction': [0, 0, 0]}, {'entity_ids': [1]}):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                self.check(loads=[{**load, **bad}])
        with self.assertRaises(ValueError):
            self.check(points=[[0, 0, 0], [0, 1, 0]])
        with self.assertRaises(ValueError):
            self.check(models=[{'template_id': 20001035, 'method': '尺', 'size_m': [1, 2, 3]}])

    def test_transparent_obstacle_and_collision_switches(self):
        wall = cube(0, 2, .02, opacity=0, color='#CDEFFF', rotation_deg=[0, 20, 0])
        self.place([wall])
        report = self.check()
        risk, = report['collision_risks']
        hit, = report['routes'][0]['findings']
        self.assertEqual((risk['kind'], hit['kind']), ('transparent_solid', 'obstacle'))
        self.assertEqual(risk['part_id'], hit['part_id'])
        self.assertTrue(hit['transparent'])
        self.place([dict(wall, solid=False)], host_solid=False)
        self.assertEqual(self.check()['routes'][0]['status'], 'clear_static')
        self.place([dict(wall, solid=False)], host_solid=True)
        report = self.check()
        self.assertEqual(report['collision_risks'][0]['kind'], 'empty_host_collision')
        self.assertEqual(report['routes'][0]['status'], 'partial')

    def test_seam_narrower_than_walk_stride(self):
        left = cube(-1.5, 1, 3, .5)
        self.place([left, cube(1.5, 1, 3, .5)])
        self.assertEqual(self.check(1)['routes'][0]['status'], 'clear_static')
        self.place([left, cube(1.504, 1, 3, .5)])
        gap, = self.check(1)['routes'][0]['findings']
        self.assertEqual(gap['kind'], 'gap')
        self.assertAlmostEqual(gap['position_m'][0], -.28)

    def test_bridge_support_is_independent_of_speed_and_stride_alignment(self):
        from miliastra.play.minds import WALK, RUN
        from miliastra.play.world import World

        start, end = (-2, 1, 0), (2, 1, 0)
        for offset, gap in ((.04, .004), (.05, .004), (.04, 0)):
            self.place([cube(-1.5+offset, 1, 3, .5), cube(1.5+offset+gap, 1, 3, .5)])
            route = self.check(1)['routes'][0]
            self.assertEqual([r['kind'] for r in route['findings']], ['gap'] if gap else [])
            for speed in (WALK, RUN):
                with self.subTest(offset=offset, gap=gap, speed=speed):
                    world = World(self.path.read_bytes(), players=1, scripts=False)
                    actor = world._unit(999998, 'creature', None, {}, pos=start)
                    nav = world.space.navigation()
                    self.assertEqual(nav.trace(start, end)[1], 'gap' if gap else 'clear')
                    self.assertEqual(nav.ground.advance(start, 2, 0)[1], 'gap' if gap else 'clear')
                    self.assertEqual(nav.path(start, end)[1], 'disconnected' if gap else 'clear')
                    done = []
                    world.space.walk(actor, end, speed, then=lambda: done.append(True))
                    world.run(3)
                    self.assertEqual(done, [] if gap else [True])
                    self.assertAlmostEqual(actor.pos[0], start[0] if gap else end[0], delta=.05)

        # A short segment can touch both banks exactly without any support in between.
        self.place([cube(-1.5, 1, 3, .5), cube(1.5625, 1, 3, .5)])
        nav = World(self.path.read_bytes(), players=1, scripts=False).space.navigation()
        self.assertEqual(nav.trace((0, 1, 0), (.0625, 1, 0))[1], 'gap')

    def test_step_headroom_and_body_at_boundary(self):
        self.place([cube(0, .45)])
        self.assertEqual(self.check()['routes'][0]['status'], 'clear_static')
        self.place([cube(0, .46)])
        self.assertEqual(self.check()['routes'][0]['findings'][0]['kind'], 'step')
        self.place([cube(0, 2, height=.3)])
        self.assertEqual(self.check()['routes'][0]['findings'][0]['kind'], 'overhead')
        edge = self.check(points=[[45, 0, 0], [49.7, 0, 0]])
        self.assertEqual(edge['routes'][0]['findings'][0]['kind'], 'boundary')

    def test_missing_range_is_not_an_all_clear(self):
        self.path.write_bytes(set_section(self.raw, 11, b''))
        self.assertEqual(diagnose(self.path)['scene_range'], {'status': 'unknown'})
        self.assertEqual(self.check()['routes'][0]['status'], 'partial')

    def test_requested_height_cannot_raise_the_ground_below_a_narrow_wall(self):
        self.place([{'shape': 'cube', 'position_m': [0, .4, .1], 'scale': [2, .8, .02]}])
        result = self.check(.4)['routes'][0]
        self.assertEqual(result['status'], 'review')
        self.assertAlmostEqual(result['findings'][0]['top_m'], .8)

    def test_moving_sweep_crosses_path_between_poses(self):
        waypoints = [{'position_m': [5, 0, 0], 'seconds': 2}]
        self.place([cube(-2.5, .2)], waypoints)
        report = self.check(points=[[0, 0, -3], [0, 0, 3]])
        self.assertEqual(report['moving'][0]['motion'], '运动')
        self.assertEqual(report['routes'][0]['findings'][0]['kind'], 'moving_sweep')
        self.assertEqual(report['checks']['platform_riding'], 'not_checked')
        self.place([cube(-2.5, .2, solid=False)], waypoints)
        self.assertEqual(self.check()['routes'][0]['status'], 'clear_static')

    def test_rotation_warning_retains_subsequent_translation(self):
        self.place([cube(3, .2)], [{'rotation_deg': [0, 360, 0], 'seconds': 2},
                                   {'position_m': [9, 0, 0], 'rotation_deg': [0, 360, 0], 'seconds': 2}])
        for x, z in ((0, 3), (11, 0)):
            with self.subTest(x=x):
                report = self.check(points=[[x-.5, 0, z], [x+.5, 0, z]])
                self.assertEqual(report['routes'][0]['findings'][0]['kind'], 'moving_sweep')

    def test_reference_size_cannot_prove_collision(self):
        ident = 20001035
        self.place([{'template_id': ident, 'position_m': [0, 0, 0], 'scale': [2, 1, 1]}])
        record = {'template_id': ident, 'method': 'fixture', 'size_m': [3, 2, 4]}
        report = self.check(models=[record])
        model, = report['models']
        self.assertTrue(model['size_conflict'])
        self.assertEqual(model['collision_geometry'], 'unknown')
        self.assertEqual(report['routes'][0]['status'], 'partial')
        box = {'center_m': [.5, 1, 0], 'size_m': [.5, 2, 1]}
        report = self.check(models=[dict(record, collision_boxes=[box])])
        hit, = report['routes'][0]['findings']
        self.assertEqual(hit['source'], 'caller_boxes')
        self.assertAlmostEqual(hit['position_m'][0], .15)
        for invalid in ([record, record], [dict(record, collision_boxes=[])],
                        [dict(record, collision_boxes=[dict(box, size_m=[0, 2, 1])])]):
            with self.assertRaises(ValueError):
                self.check(models=invalid)
