"""Replay multiplayer regions and compare with the server graph read from a built level."""

import tempfile
import unittest
from pathlib import Path

from authoring_io import read_json, write_json
from game_build import build, expand
from miliastra.native.region_switch import protect_graph_references, switch_plan, validate_regions
from miliastra.native.scene_load import replay, validate_members
from miliastra.play.timers import AGAIN
from miliastra.play.world import World


def scenery():
    return {
        'models': {'schema': 1, 'elements': [
            {'key': 'dec', 'name': '桅杆', 'parts': [{'shape': 'cube', 'solid': False}]}
        ]},
        'objects': [{'key': key, 'name': key, 'model': 'dec', 'position_m': [0, 4, i]}
                    for i, key in enumerate(('mast', 'ship', 'beacon', 'still'))],
        'regions': [
            {'key': 'dock', 'center_m': [0, 0, 0], 'enter_m': 5, 'leave_m': 8,
             'near': ['mast'], 'far': ['ship']},
            {'key': 'hill', 'center_m': [-10, 0, 0], 'enter_m': 2, 'leave_m': 5,
             'near': ['beacon'], 'far': []},
        ],
    }


def sample_frames():
    return [[[x, 0, 0], [y, 0, 0]]
            for x, y in ((0, 0), (4, 10), (10, 7), (-11, 9), (-14, 6), (5, -11), (9, 8), (11, 12))]


class RegionTests(unittest.TestCase):
    def test_switches_never_include_a_solid_part_or_host(self):
        scene = scenery()
        instances = {o['key']: o for o in scene['objects']}
        for host, solid in ((False, True), (True, False)):
            elements = {'dec': {'host_solid': host, 'parts': [{'solid': False}, {'solid': solid}]}}
            with self.subTest(host=host), self.assertRaisesRegex(ValueError, '碰撞'):
                validate_members(scene['regions'], instances, elements)

    def test_union_hysteresis_boundaries_and_player_departure(self):
        regions = scenery()['regions']
        frames = sample_frames() + [[[0, 5, 0]], [[0, 8, 0]], [], [[0, 0, 7]]]
        plan = switch_plan(regions, frames, persistent=['still'])['frames']
        self.assertEqual([p['near_regions'] for p in plan], [
            ['dock'], ['dock'], ['dock'], ['hill'], ['hill'], ['dock', 'hill'],
            ['dock'], [], ['dock'], ['dock'], [], [],
        ])
        self.assertEqual(plan[0]['activate'], ['mast'])
        self.assertEqual(plan[0]['deactivate'], ['beacon', 'ship'])
        self.assertEqual(plan[2]['activate'], [])
        self.assertEqual(plan[2]['deactivate'], [])
        self.assertEqual(plan[3]['activate'], ['beacon', 'ship'])
        self.assertEqual(plan[3]['deactivate'], ['mast'])
        for row in plan:
            self.assertIn('still', row['active'])
            self.assertNotIn('still', row['activate'] + row['deactivate'])
        swapped = switch_plan(regions, [list(reversed(p)) for p in frames], persistent=['still'])
        self.assertEqual(swapped['frames'], plan)

    def test_reject_invalid_frames_conflicting_ownership_and_collapsed_radii(self):
        regions = scenery()['regions']
        for frames in ([], [None], [[1, 2, 3]], [[[0, float('nan'), 1]]]):
            with self.subTest(frames=frames), self.assertRaises(ValueError):
                switch_plan(regions, frames)
        for change in ({'enter_m': False}, {'enter_m': -1}, {'enter_m': 7.99999999},
                       {'leave_m': 4}, {'near': []}, {'near': ['ship']}, {'far': ['ship', 'ship']},
                       {'center_m': [0]}, {'key': 'hill'}, {'near': ['beacon']}, {'bad': 9}):
            with self.subTest(change=change), self.assertRaises(ValueError):
                validate_regions([dict(regions[0], **change), regions[1]])
        with self.assertRaisesRegex(ValueError, '常驻'):
            switch_plan(regions, sample_frames(), persistent=['mast'])

    def test_game_blocks_motions_behaviors_noninstances_and_graph_targets(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for i, kind in enumerate(('motion', 'behavior', 'missing', 'plain', 'static')):
                scene = scenery()
                game = {'schema': 'miliastra-game/v1', 'name': '分区', 'scene': scene}
                first = scene['objects'][0]
                if kind == 'motion':
                    first['motion'] = {'spin': {'axis': 'y', 'seconds': 2}}
                if kind == 'behavior':
                    game['behaviors'] = [{'element': 'dec', 'trigger': {'size_m': [1, 1, 1]}}]
                if kind == 'missing':
                    scene['regions'][0]['near'] = ['unknown']
                if kind == 'plain':
                    del first['model']
                    first.update(shape='cube', solid=False)
                if kind == 'static':
                    first.update(placement='static')
                write_json(root / 'game.json', game)
                with self.subTest(kind=kind), self.assertRaisesRegex(ValueError, '分区|常驻|静态|regions'):
                    expand(root / 'game.json', root / str(i))
            path = root / 'logic.py'
            path.write_text('x = native_id("entity:still")', encoding='utf-8')
            protect_graph_references(scene['regions'], [path])
            path.write_text("x = native_id('entity:mast')", encoding='utf-8')
            with self.assertRaisesRegex(ValueError, '节点图'):
                protect_graph_references(scene['regions'], [path])

    def test_replay_and_executable_server_graph_agree(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            scene = scenery()
            write_json(root / 'game.json', {'schema': 'miliastra-game/v1', 'name': '分区', 'scene': scene})
            build(root / 'game.json', root / 'out')
            write_json(root / 'frames.json', sample_frames())
            replay(root / 'out/source/scene.json', root / 'frames.json', root / 'replay')
            plan = read_json(root / 'replay/switches.json')['frames']
            data = (root / 'out/level/level.gil').read_bytes()
            world = World(data, players=2, strict=True)
            identifiers = {o['key']: o['entity_id'] for o in
                           read_json(root / 'out/level/scene/level-placement.json')['objects']}
            permanent = world.units[identifiers['still']]
            previous = {}
            for i, (points, row) in enumerate(zip(sample_frames(), plan)):
                if i:
                    for player, position in zip(world.players, points):
                        world.space.move(player, position)
                    # Sample just after each actual timer tick, including the loop restart delay.
                    world.run(i * 0.5 + (i - 1) * AGAIN + 0.01)
                active = {key: world.units[ident] for key, ident in identifiers.items() if ident in world.units}
                self.assertEqual(set(active), {'still', *row['active']})
                self.assertIs(active['still'], permanent)
                for key in active.keys() & previous.keys():
                    self.assertIs(active[key], previous[key])
                previous = active
            self.assertFalse(world.problems)
