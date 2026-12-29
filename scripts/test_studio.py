"""Cross-check the editable preview, hierarchy and authoring round trip."""
import json
import math
from pathlib import Path
import struct
import tempfile
import unittest

from level_authoring import initial_level
from miliastra.native.model_gia import add_elements_to_gil, comparable, decode, encode, normalize
from miliastra.native.studio import build, layered_glb, quaternion
from model_preview import _rotate, tinted
from scene_authoring import editable_spec


def sample():
    return normalize({'schema': 1, 'elements': [
        {'key': 'one', 'name': '塔</script>', 'separate_coplanar': False, 'parts': [
            dict(shape='cube', name='塔尖', position_m=[1, 2, 3], rotation_deg=[31, 17, -42],
                 solid=False, color='#4080F0', opacity=56, blend='multiply'),
            dict(shape='cube', name='塔底', scale=[4, 1, 4])]},
        {'key': 'two', 'parts': [dict(shape='cube', solid=False)]}]})


class StudioTest(unittest.TestCase):
    def test_geometry_sharing(self):
        elements = sample()
        data = layered_glb(elements, {})
        self.assertEqual(struct.unpack_from('<III', data), (0x46546c67, 2, len(data)))
        doc = json.loads(data[20:20+struct.unpack_from('<I', data, 12)[0]])
        self.assertEqual(len(doc['accessors']), 1)
        self.assertEqual(len(doc['materials']), 2)
        self.assertEqual(doc['scenes'][0]['nodes'], [0, 3])
        self.assertEqual(doc['nodes'][0]['children'], [1, 2])
        self.assertEqual(doc['nodes'][1]['translation'], [1, 2, -3])
        self.assertFalse(doc['nodes'][1]['extras']['solid'])
        self.assertEqual(doc['nodes'][2]['mesh'], doc['nodes'][4]['mesh'])
        self.assertEqual(tinted([90, 180, 90], dict(opacity=100, rgb=0xff00ff, blend='multiply')), (90, 0, 90))
        self.assertEqual(tinted([90, 180, 90], dict(opacity=0, rgb=0xff00ff, blend='cover')), (90, 180, 90))

    def test_rotation(self):
        rot = [31, 17, -42]
        x, y, z, w = quaternion(rot)
        self.assertAlmostEqual(math.hypot(x, y, z, w), 1)
        for vec, got in [
            ([1, 0, 0], [1-2*(y*y+z*z), 2*(x*y+w*z), 2*(x*z-w*y)]),
            ([0, 1, 0], [2*(x*y-w*z), 1-2*(x*x+z*z), 2*(y*z+w*x)]),
            ([0, 0, -1], [2*(x*z+w*y), 2*(y*z-w*x), 1-2*(x*x+y*y)])]:
            a, b, c = _rotate(vec, rot)
            for actual, expected in zip(got, [a, b, -c]):
                self.assertAlmostEqual(actual, expected)

    def test_rebuild_inputs(self):
        elements = sample()
        with tempfile.TemporaryDirectory() as directory:
            tmp = Path(directory)
            gil, ids = add_elements_to_gil(initial_level('测试'), elements)
            for ext, data in [('gia', encode(elements)), ('json', json.dumps(editable_spec(elements)).encode()),
                              ('gil', gil)]:
                path, out = tmp / ('input.'+ext), tmp / ext
                path.write_bytes(data)
                build(path, out, ids['one'] if ext == 'gil' else None)
                page = (out/'studio.html').read_text(encoding='utf8')
                self.assertNotIn('塔</script>', page)
                self.assertNotIn('__INPUT__', page)
                self.assertTrue((out/'model.glb').read_bytes().startswith(b'glTF'))
                rebuilt = normalize(json.loads((out/'model.json').read_bytes()))
                expected = elements[:1] if ext == 'gil' else elements
                self.assertEqual(comparable(decode(encode(rebuilt))), comparable(expected))
                self.assertEqual(data, path.read_bytes())
