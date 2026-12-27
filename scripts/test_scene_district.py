"""Modular buildings expand to the same records as hand-placed objects."""
from copy import deepcopy
import math
from pathlib import Path
import tempfile
import unittest

from authoring_io import write_json
from miliastra.native.district import expand_arrays
from miliastra.native.model_gia import normalize
from miliastra.native.scene import read_gia, static_gia
from model_preview import _rotate
from scene_authoring import scene_spec, static_layout


def _scene():
    floor = {'pivot_m': [-1, 0, 0], 'objects': [
        {'key': 'slab', 'name': '楼板', 'shape': 'cube', 'scale': [4, .5, 4],
         'solid': True, 'position_m': [-1, .25, 0]},
        {'key': 'post', 'name': '立柱', 'template_id': 10009008, 'scale': [.5, 2.5, .5],
         'position_m': [0, 1.75, 0], 'rotation_deg': [32, 10, 5], 'color': [20, 20, 30]}]}
    tower = {'arrays': [{'key': 'level', 'module': 'floor', 'count': [1, 3, 1], 'spacing_m': [0, 3, 0]}]}
    return {'schema': 1, 'version': '7.2', 'mode': 'beyond',
            'modules': {'floor': floor, 'tower': tower}, 'arrays': [
                {'key': 'block', 'module': 'tower', 'position_m': [5, 0, 0], 'rotation_deg': [0, 90, 0],
                 'count': [3, 1, 2], 'spacing_m': [10, 0, 12]}]}


class DistrictTest(unittest.TestCase):
    def test_scene_spec_and_native_readback(self):
        scene = _scene()
        scene['offset_m'] = [1, 1, 1]
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder)/'street.json'
            write_json(path, scene)
            expanded, inputs = scene_spec(path)
            self.assertNotIn('modules', expanded)
            self.assertNotIn('arrays', expanded)
            ordered, _ = static_layout(path, expanded, inputs)
        self.assertEqual(len(ordered), 36)
        records = [obj for _, obj in ordered]
        self.assertEqual(read_gia(static_gia(records), static_only=True), records)
        objects = dict(ordered)
        self.assertEqual(objects['block.0.0.0.level.0.0.0.slab']['position_m'], [6, 1.25, 1])
        self.assertEqual(objects['block.2.0.1.level.0.2.0.post']['position_m'], [18, 8.75, -20])

    def test_keys_are_stable_when_growing_and_copies_are_independent(self):
        scene = _scene()
        scene['objects'] = [{'key': 'base', 'name': '底座', 'shape': 'cube', 'position_m': [0, 0, 0]}]
        before = deepcopy(scene)
        rows = expand_arrays(scene)['objects']
        self.assertEqual(scene, before)
        self.assertEqual(rows[0], scene['objects'][0])
        scene['arrays'][0]['count'][2] += 1
        grown = {row['key']: row for row in expand_arrays(scene)['objects']}
        self.assertEqual(rows, [grown[obj['key']] for obj in rows])
        rows[1]['scale'][1] = 100
        self.assertEqual(rows[3]['scale'][1], .5)
        self.assertEqual(scene['modules'], before['modules'])

    def test_arbitrary_rotations_pivot_and_model(self):
        scene = _scene()
        outer, inner, local = (24, 8, 90), (33, 2, 16), (10, 32, 11)
        scene['arrays'][0].update(rotation_deg=outer, count=[1, 1, 1])
        scene['modules']['tower']['arrays'][0].update(rotation_deg=inner)
        scene['modules']['floor']['objects'] = [
            {'key': 'door', 'name': '门', 'model': 'gate', 'position_m': [0, 0, 0],
             'placement': 'static', 'rotation_deg': local}]
        item = expand_arrays(scene)['objects'][1]
        self.assertEqual((item['model'], item['placement']), ('gate', 'static'))
        relative = _rotate(_rotate((1, 3, 0), inner), outer)
        self.assertLess(math.dist(item['position_m'], (5+relative[0], *relative[1:])), 1e-6)
        for axis in ((1, 0, 0), (0, 1, 0), (0, 0, 1)):
            expected = _rotate(_rotate(_rotate(axis, local), inner), outer)
            self.assertLess(math.dist(_rotate(axis, item['rotation_deg']), expected), 1e-6)

    def test_static_array_at_both_gimbal_poles(self):
        for pitch in (-45, 45, 44.999):
            outer, inner = [pitch, 40, 0], [pitch, 0, 30]
            scene = _scene()
            scene['arrays'][0].update(module='floor', rotation_deg=outer, count=[1, 1, 1])
            scene['modules']['floor']['objects'] = [
                {'key': 'rail', 'name': '栏杆', 'model': 'rail', 'position_m': [0, 0, 0],
                 'placement': 'static'}]
            element, = normalize({'schema': 1, 'elements': [{
                'key': 'rail', 'name': '栏杆', 'host_solid': False, 'parts': [
                    {'shape': 'cube', 'position_m': [0, 0, 0], 'scale': [1, 2, 3],
                     'rotation_deg': inner, 'solid': False}]}]})
            ordered, _ = static_layout(Path('street.json'), expand_arrays(scene), {}, elements={'rail': element})
            record, = read_gia(static_gia([obj for _, obj in ordered]), static_only=True)
            for axis in ((1, 0, 0), (0, 1, 0), (0, 0, 1)):
                expected = _rotate(_rotate(axis, inner), outer)
                self.assertLess(math.dist(_rotate(axis, record['rotation_deg']), expected), 1e-6)

    def test_invalid_keys_cycles_and_limits(self):
        for change in ({'key': ''}, {'module': 'unused'}, {'count': [1, 0, 1]}, {'count': [True, 1, 1]},
                       {'count': [100, 1, 100]}, {'spacing_m': [0, 1, 0]}, {'spacing_m': [1, 0, math.inf]},
                       {'rotation_deg': [0, math.nan, 0]}, {'count': []}, {'scale': [1, 1, 1]}):
            scene = _scene()
            scene['arrays'][0].update(change)
            with self.subTest(change=change), self.assertRaises(ValueError):
                expand_arrays(scene)
        scene = _scene()
        scene['modules']['floor']['arrays'] = [{'key': 'cycle', 'module': 'tower'}]
        with self.assertRaisesRegex(ValueError, '环路'):
            expand_arrays(scene)
        scene = _scene()
        scene['objects'] = [{'key': 'block.0.0.0.level.0.0.0.slab'}]
        with self.assertRaisesRegex(ValueError, '重复'):
            expand_arrays(scene)
        scene = _scene()
        scene['modules']['floor']['objects'][0].update(motion={'spin': {}})
        with self.assertRaisesRegex(ValueError, 'motion'):
            expand_arrays(scene)

    def test_oversized_instance_product_stops_before_placing(self):
        scene = _scene()
        scene['arrays'][0]['count'] = [10000, 1, 10000]
        with self.assertRaisesRegex(ValueError, '10000'):
            expand_arrays(scene)
        scene = _scene()
        for i in range(12):
            scene['modules'][str(i)] = {'arrays': [{'key': 'row', 'module': str(i-1) if i else 'floor'}]}
        with self.assertRaisesRegex(ValueError, '12'):
            expand_arrays(scene)
