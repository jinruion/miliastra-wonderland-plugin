"""Rigid animation in exported scenes and native levels, without the editor."""

import json
import math
import tempfile
import unittest
from pathlib import Path

from authoring_io import read_json, write_json
from miliastra.native.motion import mover, verify_movers, waypoints
from miliastra.native.motion_bake import bake
from miliastra.native.rig import bake_rig, expand_rigs
from miliastra.native.scene_edits import read_path_movers, retime_path_mover


def flight(t):
    s = (1 - math.cos(t * math.pi)) / 2
    return [6 * s, 1.25 * math.sin(s * math.pi), 0], [0, 90 * s, 0]


def flight_clip():
    rows = []
    for i in range(121):
        pos, rot = flight(i / 120)
        rows.append({'time_s': i / 30, 'position_m': pos, 'rotation_deg': rot})
    return {'frames': rows, 'position_error_m': 0.03, 'rotation_error_deg': 0.5}


def replay(steps, time):
    """Independently replay the preview's per-segment linear interpolation."""
    prev = {'position_m': [0] * 3, 'rotation_deg': [0] * 3}
    for step in steps:
        if time <= step['seconds']:
            f = time / step['seconds']
            return tuple([x + f * (y - x) for x, y in zip(prev[k], step[k])]
                         for k in ('position_m', 'rotation_deg'))
        time -= step['seconds']
        prev = step
    return prev['position_m'], prev['rotation_deg']


def part(key, position, **kwargs):
    return {'key': key, 'model': key, 'name': key, 'position_m': position, **kwargs}


def machine():
    # Ordering is intentionally different from the transform hierarchy.
    return {'loop': 'bounce', 'parts': [
        part('tip', [1, 0, 0], parent='arm', drive={'source': 'arm', 'ratio': -1}),
        part('base', [3, 3, 3]),
        part('arm', [1, 0, 0], parent='base', pivot_m=[-1, 0, 0],
             frames=[{'time_s': 0}, {'time_s': 2, 'rotation_deg': [0, 90, 0]}]),
    ]}


class BakeTests(unittest.TestCase):
    def test_dense_flight_preserves_motion_and_switch(self):
        clip = flight_clip()
        result, stats = bake(clip)
        self.assertEqual(stats['samples'], 121)
        self.assertEqual(stats['waypoints'], 16)
        self.assertAlmostEqual(stats['duration_s'], 4, places=5)
        built = mover({'active': False, 'bake': clip}, 'flight')
        self.assertEqual(built, {'name': 'flight', 'active': False, **result, 'loop': 'once'})
        for i in range(1201):
            position, rotation = replay(built['waypoints'], i / 300)
            pos, rot = flight(i / 1200)
            self.assertLess(math.dist(pos, position), 0.03)
            self.assertLess(math.dist(rot, rotation), 0.5)

    def test_uneven_times_holds_long_steps_and_full_turns(self):
        frames = [{'time_s': 0}, {'time_s': 0.5, 'position_m': [1, 0, 0]},
                  {'time_s': 3, 'position_m': [1, 0, 0]}]
        steps, loop = waypoints({'bake': {'frames': frames, 'loop': 'bounce'}})
        self.assertEqual(loop, 'bounce')
        self.assertEqual([s['seconds'] for s in steps], [0.5, 2.5])
        frames = [{'time_s': 0}, {'time_s': 1200, 'rotation_deg': [0, -360, 0]}]
        steps, _ = waypoints({'bake': {'frames': frames}})
        self.assertEqual(sum(s['seconds'] for s in steps), 1200)
        self.assertEqual(steps[-1]['rotation_deg'], [0, -360, 0])
        self.assertTrue(all(s['seconds'] <= 600 for s in steps))
        self.assertGreaterEqual(len(steps), 3)

    def test_refuse_invalid_unrepresentable_and_over_budget(self):
        frames = [{'time_s': 0}, {'time_s': 1, 'rotation_deg': [0, 30, 0]}]
        for options in ({'loop': 'again'}, {'position_error_m': False}, {'rotation_error_deg': 0},
                        {'unexpected': True}, {'frames': []}, {'frames': frames[::-1]},
                        {'frames': [frames[0], frames[0]]}, {'frames': [{'time_s': 0, 'position_m': [2, 0, 0]},
                                                                      frames[-1]]},
                        {'frames': [frames[0], {'time_s': 2, 'rotation_deg': [0, float('inf'), 0]}]},
                        {'frames': [frames[0], {'time_s': 1e-52}]}):
            with self.subTest(options=options), self.assertRaises(ValueError):
                waypoints({'bake': {'frames': frames, **options}})
        with self.assertRaisesRegex(ValueError, '20'):
            bake({'frames': [{'time_s': i, 'position_m': [i % 2, 0, 0]} for i in range(22)]})
        with self.assertRaisesRegex(ValueError, '原生浮点'):
            bake({'frames': [frames[0], {'time_s': 1, 'position_m': [1 / 3, 0, 0]}],
                  'position_error_m': 1e-10})


class RigTests(unittest.TestCase):
    def test_hinge_and_driven_counter_rotation_share_the_same_clock(self):
        rig = machine()
        reports = []
        spec = {'objects': [{'key': 'old'}], 'rigs': [rig]}
        expanded = expand_rigs(spec, reports)
        self.assertEqual(spec['objects'], [{'key': 'old'}])
        self.assertNotIn('rigs', expanded)
        _, tip, base, arm = expanded['objects']
        self.assertNotIn('motion', base)
        self.assertEqual(tip['position_m'], [5, 3, 3])
        self.assertEqual(arm['position_m'], [4, 3, 3])
        paths = [obj['motion']['path']['waypoints'] for obj in (tip, arm)]
        self.assertEqual([s['seconds'] for s in paths[0]], [s['seconds'] for s in paths[1]])
        self.assertEqual(set(reports[0]['parts']), {'tip', 'arm'})
        for i in range(401):
            angle = math.pi / 2 * i / 400
            for j, (steps, radius) in enumerate(zip(paths, (2, 1))):
                pos, rot = replay(steps, 2 * i / 400)
                expected = [radius * (math.cos(angle) - 1), 0, -radius * math.sin(angle)]
                self.assertLess(math.dist(pos, expected), 0.03)
                self.assertLess(math.dist(rot, [0, math.degrees(angle) * j, 0]), 0.5)

    def test_rotated_parent_and_gimbal_crossing(self):
        rows = [{'time_s': 0}, {'time_s': 2, 'rotation_deg': [-360, 0, 0]}]
        parent = part('parent', [0, 0, 0], rotation_deg=[0, 90, 0])
        rotor = part('rotor', [1, 0, 0], parent='parent', frames=rows)
        (_, rotor), _ = bake_rig({'parts': [parent, rotor], 'active': False})
        self.assertLess(math.dist(rotor['position_m'], [0, 0, -1]), 1e-6)
        self.assertFalse(rotor['motion']['active'])
        steps, _ = waypoints(rotor['motion'])
        self.assertLess(math.dist(steps[-1]['rotation_deg'], [-360, 0, 0]), 1e-5)
        self.assertLess(math.dist(replay(steps, 0.75)[1], [-135, 0, 0]), 1e-5)

    def test_reject_dangling_cycles_invalid_drives_and_budget_overflow(self):
        for fields in ({'parent': 'tip'}, {'parent': 'missing'}, {'drive': {'source': 'tip', 'ratio': 1}},
                       {'drive': {'source': 'no', 'ratio': 1}}, {'drive': {'source': 'arm', 'ratio': 0}},
                       {'key': 'arm'}, {'pivot_m': [1, 2]}, {'frames': []}):
            rig = machine()
            rig['parts'][0].update(fields)
            with self.subTest(fields=fields), self.assertRaises(ValueError):
                bake_rig(rig)
        rig = machine()
        rig['parts'][1]['parent'] = 'tip'
        with self.assertRaisesRegex(ValueError, '环路'):
            bake_rig(rig)
        with self.assertRaisesRegex(ValueError, '20'):
            bake_rig(dict(machine(), position_error_m=0.00001))

    def test_scene_to_native_templates_instances_and_preview(self):
        from production_core import produce

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            rig = machine()
            models = [{'key': name, 'name': name, 'parts': [{'shape': 'cube', 'solid': False}]}
                      for name in ('tip', 'base', 'arm', 'ship')]
            write_json(root / 'models.json', {'schema': 1, 'elements': models})
            ship = part('ship', [-3, 6, 0], motion={'bake': flight_clip()})
            scene = {'schema': 1, 'version': '7.2', 'mode': 'beyond', 'models': 'models.json',
                     'objects': [ship], 'rigs': [rig], 'offset_m': [2, 0, 0]}
            write_json(root / 'scene.json', scene)
            write_json(root / 'level.json', {'schema': 'miliastra-level-spec/v1', 'id': 'rig', 'templates': []})
            write_json(root / 'job.json', {'schema': 2, 'level': {'spec': 'level.json'},
                                           'scene': {'spec': 'scene.json'}})
            produce(root / 'job.json', root / 'out')
            data = (root / 'out/level.gil').read_bytes()
            self.assertEqual(read_json(root / 'out/client-bindings.json')['editor_build'], 'CNRELWin7.2.0')
            folder = root / 'out/scene'
            manifest = read_json(folder / 'level-placement.json')
            reports = read_json(folder / 'motion-readback.json')['models']
            self.assertEqual(reports['ship']['bake']['waypoints'], 16)
            self.assertLess(read_json(folder / 'rigs.json')[0]['parts']['tip']['max_position_error_m'], 0.03)
            objects = {obj['key']: obj['entity_id'] for obj in manifest['objects']}
            self.assertFalse(read_path_movers(data, objects['base']))
            instances = read_json(folder / 'model-instances.json')['instances']
            moving = {o['model']: o for o in instances if 'motion' in o}
            self.assertEqual(moving['tip']['position_m'], [7, 3, 3])
            page = (folder / 'preview.html').read_text(encoding='utf-8')
            plays, _ = json.JSONDecoder().raw_decode(page.split('const MOTIONS = ', 1)[1])
            self.assertEqual(len(plays), 3)
            for key, play in zip(moving, plays):
                actual, = read_path_movers(data, objects[key])
                self.assertEqual([actual], read_path_movers(data, manifest['elements'][key], 4))
                self.assertEqual(actual['waypoints'], play['steps'])
                self.assertEqual(actual['loop'], play['loop'])
            for section, owner in ((5, objects['tip']), (4, manifest['elements']['tip'])):
                altered, _ = retime_path_mover(data, {'op': 'retime_path_mover', 'name': 'tip',
                                                      'section': section, 'entity_id': owner,
                                                      'seconds': [1] * reports['tip']['waypoints']})
                with self.assertRaisesRegex(ValueError, '回读不一致'):
                    verify_movers(altered, moving, manifest['objects'], manifest['elements'])
