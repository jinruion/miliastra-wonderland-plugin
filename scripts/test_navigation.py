"""Offline collision samples, including the query node and a real serialized scene."""
import json
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest

from miliastra.play.client_nodes import path_available
from miliastra.play.navigation import analyse
from miliastra.play.world import World
from test_play import made


def box(name, pos, size):
    return dict(key=name, name=name, shape='cube', position_m=pos, scale=size)


class NavigationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        temp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(temp.cleanup)
        cls.root = root = Path(temp.name)
        made(root, {'schema': 'miliastra-game/v1', 'name': '绕路', 'spawn': {'position_m': [-3, 4, 0]},
                    'scene': {'objects': [box('deck', [0, 3.5, 0], [10, 1, 8]),
                                          box('wall', [0, 5.5, 0], [.1, 3, 4]),
                                          box('low', [3, 5.6, -2], [1, .2, 1]),
                                          box('island', [7, 3.5, 0], [2, 1, 2]),
                                          box('a', [-2.5, 5, 3], [.5, 2, 1]),
                                          box('b', [-1.5, 5, 3], [.5, 2, 1])]}})
        cls.level = root / 'out/level/level.gil'
        cls.data = cls.level.read_bytes()

    def setUp(self):
        self.world = World(self.data, players=1, scripts=False)
        self.space = self.world.space
        self.nav = self.space.navigation()
        self.start, self.goal = (-3, 4, 0), (3, 4, 0)

    def test_path_replaces_target_presence(self):
        actor = self.world._unit(999998, 'creature', None, {}, pos=self.start)
        target = self.world.players[0].here()
        self.space.move(target, (7, 4, 0))
        frame = SimpleNamespace(inst=SimpleNamespace(unit=actor, context={'target': target}))
        self.assertFalse(path_available(self.world, frame, None))
        self.assertEqual(actor.navigation_status, 'disconnected')
        self.space.move(target, self.goal)
        self.assertTrue(path_available(self.world, frame, None))
        self.assertIsNone(self.nav.trace(self.start, self.goal)[0])
        done = []
        self.space.walk(actor, self.goal, 3, .05, lambda: done.append(True))
        around = False
        for _ in range(100):
            if actor not in self.space.walkers:
                break
            self.space._walk(actor, self.space.walkers[actor], .1)
            x, y, z = actor.pos
            self.assertEqual(self.nav.probe(x, z, y)[1], 'clear')
            around |= abs(actor.pos[2]) > 2
        self.assertTrue(around)
        self.assertEqual(done, [True])
        self.assertAlmostEqual(actor.pos[0], 3, delta=.05)

    def test_reissued_order_keeps_route_until_switching_to_flight(self):
        actor = self.world._unit(999998, 'creature', None, {}, pos=self.start)
        self.space.walk(actor, self.goal, 3)
        self.space._walk(actor, self.space.walkers[actor], .1)
        route = self.space.walkers[actor][4]
        self.assertIsNotNone(route)
        self.space.walk(actor, self.goal, 4)
        self.assertIs(self.space.walkers[actor][4], route)
        self.space.walk(actor, self.goal, 4, aerial=True)
        self.assertEqual(len(self.space.walkers[actor]), 4)
        self.space.walk(actor, self.goal, 4)
        self.assertIsNone(self.space.walkers[actor][4])

    def test_height_width_and_frame_change(self):
        self.assertEqual(self.nav.probe(3, -2, 4)[1], 'low_ceiling')
        self.assertEqual(self.nav.probe(-2, 3, 4)[1], 'narrow')
        self.assertEqual(self.nav.path(self.start, self.goal, budget=1)[1], 'budget')
        self.assertFalse(self.nav.path(self.start, (3, 9, 0))[0])
        wall = next(u for u in self.world.units.values() if u.name == 'wall')
        wall.solid = False
        self.assertEqual(len(self.space.navigation().path(self.start, self.goal)[0]), 2)

    def test_body_not_just_pivot_must_fit_the_scene(self):
        from level_authoring import initial_level, set_section
        from miliastra.native.scene_settings import set_scene_size

        data = initial_level('边界')
        start, end = (45, 0, 0), (49.7, 0, 0)
        for raw, reason in ((data, 'boundary'), (set_section(data, 11, b''), 'unknown'),
                            (set_section(data, 7, b''), 'gap'),
                            (set_scene_size(data, 500), 'clear')):
            with self.subTest(reason):
                w = World(raw, players=1, scripts=False)
                actor = w._unit(999998, 'creature', None, {}, pos=start)
                target = w.players[0].here()
                w.space.move(target, end)
                frame = SimpleNamespace(inst=SimpleNamespace(unit=actor, context={'target': target}))
                self.assertEqual(path_available(w, frame, None), reason == 'clear')
                self.assertEqual(actor.navigation_status, reason)
                done = []
                w.space.walk(actor, end, 4.5, then=lambda: done.append(True))
                w.run(2)
                self.assertEqual(done, [True] if reason == 'clear' else [])
                self.assertEqual(actor.pos, end if done else start)
        nav = World(data, players=1, scripts=False).space.navigation()
        self.assertEqual(nav.path(start, (49.65, 0, 0))[1], 'clear')
        self.assertEqual(nav.path(end, start)[1], 'boundary')
        self.assertEqual(nav.probe(0, -49.7, 0)[1], 'boundary')
        self.assertEqual(nav.probe(0, 0, 48.3)[1], 'boundary')

    def test_moving_wall_cancels_path_and_never_fires_arrival(self):
        actor = self.world._unit(999998, 'creature', None, {}, pos=(-3, 4.8, 0))
        self.space.walk(actor, self.goal, 3, then=lambda: self.fail('blocked actor arrived'))
        self.space._walk(actor, self.space.walkers[actor], .1)
        self.assertEqual(actor.pos[1], 4)
        wall = next(u for u in self.world.units.values() if u.name == 'wall')
        self.space.move(wall, (3, 5.5, 0))
        self.space._walk(actor, self.space.walkers[actor], .1)
        self.assertNotIn(actor, self.space.walkers)
        self.assertEqual(actor.navigation_status, 'obstacle')

    def test_elevations_and_bounded_tiles(self):
        from miliastra.native.scene_settings import preset_box
        from miliastra.play.navigation import Navigation
        from miliastra.play.ground import Ground

        class Decks(Ground):
            def __init__(self, radius, heights):
                self.scene = preset_box(1000)
                self.land, self.unbounded = {}, set()
                self.parts = [((-radius, h-.5, -radius), (radius, h, radius), (0, h-.25, 0),
                               [(1, 0, radius), (0, 1, radius)], i, None, False) for i, h in enumerate(heights)]

            def _parts(self):
                return self.parts

        start = (0, 0, 0)
        nav = Navigation(Decks(4, [0, 5]))
        _, grid = nav.survey(start, .5, tiles=[(1, 5, 0)])
        pos = 8 * grid['width'] + 10
        lower, upper = grid['layers']
        self.assertIn(pos, lower['reachable'])
        self.assertIn(pos, upper['other'])
        self.assertNotIn(pos, upper['reachable'])
        self.assertNotIn('reachable', grid['tiles'][0]['counts'])
        _, grid = Navigation(Decks(500, [0])).survey(start, .5, goals=[(450, 0, 0)])
        self.assertTrue(grid['overview'])
        self.assertLess(grid['width'] * grid['depth'], 180000)
        self.assertEqual(grid['tiles'][1]['cell_m'], .5)
        self.assertEqual(grid['tiles'][1]['counts']['reachable'], 625)
        self.assertNotIn('isolated', grid['counts'])

    def test_report_from_gil(self):
        output = self.root / 'survey'
        report = analyse(self.level, output, goals=[self.goal, (7, 4, 0)])
        self.assertEqual([t['reachable'] for t in report['targets']], [True, False])
        data = json.loads((output / 'navigation.json').read_text('utf-8'))
        self.assertGreater(len(data['targets'][0]['path_m']), 2)
        self.assertGreater(data['grid']['counts']['isolated'], 0)
        self.assertEqual(len(data['cells_zx']), data['grid']['depth'])
        self.assertEqual(len(data['cells_zx'][0]), data['grid']['width'])
        self.assertIn('navigation.png', report['files'])
        self.assertFalse(report['host_tested'])
        self.assertEqual(self.level.read_bytes(), self.data)
        with self.assertRaises(ValueError):
            analyse(self.level, self.root / 'bad', cell=0)
