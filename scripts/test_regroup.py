"""Only round-trip synthetic models and temporary levels."""
import json
from pathlib import Path
import tempfile
import unittest

from authoring_io import write_json
from level_authoring import initial_level
from miliastra.native.model_gia import add_elements_to_gil, decode, encode, normalize
from miliastra.native.regroup import run
from miliastra.native.scene import read_gia
from miliastra.native.world import read_world
from test_play import made


class RegroupTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.spec = dict(schema=1, elements=[
            dict(key='base', name='底', parts=[
                dict(name='灯', shape='cube', color='#fedcba', position_m=[0, 0, 3], solid=False),
                dict(name='座', shape='cube', scale=[2, 1, 2])]),
            dict(key='cap', name='顶', parts=[dict(name='檐', shape='cube', rotation_deg=[20, 40, 0])])])
        self.models = normalize(self.spec)

    def test_selection_preserves_remaining_parts_and_rejects_duplicates(self):
        source = self.root/'test.gia'
        raw = encode(self.models)
        source.write_bytes(raw)
        path = self.root/'groups.json'
        group = dict(name='灯和檐', parts=[[1, 1], [2, 1]])
        write_json(path, dict(schema=1, groups=[group]))
        out = self.root/'selected'
        run(source, out, groups=path)
        result = decode((out/'model.gia').read_bytes())
        self.assertEqual([[p['name'] for p in e['parts']] for e in result], [['灯', '檐'], ['座']])
        self.assertEqual(result[0]['parts'][0]['colour']['rgb'], 0xfedcba)
        self.assertEqual(result[0]['parts'][1]['rotation_deg'], [20, 40, 0])
        for mode, count in [('merge', 1), ('separate', 3)]:
            run(out/'model.json', self.root/mode, mode=mode)
            self.assertEqual(len(decode((self.root/mode/'model.gia').read_bytes())), count)
        group['parts'].append([1, 1])
        write_json(path, dict(schema=1, groups=[group]))
        with self.assertRaisesRegex(ValueError, '重复'):
            run(source, self.root/'bad', groups=path)
        self.assertFalse((self.root/'bad').exists())
        self.assertEqual(source.read_bytes(), raw)

    def test_host_switch_is_not_lost(self):
        self.models[1]['host_solid'] = False
        raw, _ = add_elements_to_gil(initial_level('测试'), self.models)
        source = self.root/'test.gil'
        source.write_bytes(raw)
        with self.assertRaisesRegex(ValueError, '宿主碰撞'):
            run(source, self.root/'bad', mode='merge')
        run(source, self.root/'loose', mode='objects')
        parts = read_gia((self.root/'loose/scene.gia').read_bytes(), static_only=True)
        self.assertEqual([p['solid'] for p in parts], [False, True, False])

    def test_placed_world_rotation(self):
        obj = dict(key='item', name='基座', model='base', position_m=[10, 1, 0], rotation_deg=[0, 90, 0])
        made(self.root, {'schema': 'miliastra-game/v1', 'name': '展开',
                         'scene': {'objects': [obj], 'models': self.spec}})
        path = self.root/'out/level/level.gil'
        world = read_world(path.read_bytes(), include_models=True)
        ident = next(i for i, owner in world.items() if owner['empty_host'] and owner['parts'])
        dest = self.root/'placed'
        run(path, dest, mode='objects', ids=[ident])
        rows = read_gia((dest/'scene.gia').read_bytes(), static_only=True)
        self.assertEqual(len(rows), 2)
        lamp = rows[0]
        self.assertAlmostEqual(lamp['position_m'][0], 13)
        self.assertAlmostEqual(lamp['position_m'][1], 1)
        self.assertAlmostEqual(lamp['position_m'][2], 0)
        self.assertEqual(lamp['colour']['rgb'], 0xfedcba)
        self.assertFalse(lamp['solid'])
        mapping = json.loads((dest/'mapping.json').read_bytes())
        self.assertEqual(mapping[0]['owner'], ident)
        self.assertEqual(mapping[0]['object_id'], lamp['record_id'])
