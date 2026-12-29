"""Check distant GIA, static layout, region inventory and CLI integration on synthetic models."""
from pathlib import Path
import tempfile
import unittest

from authoring_io import read_json, write_json
from miliastra.native.lod import distant_model
from miliastra.native.model_gia import decode, encode, normalize
from miliastra.native.scene import read_gia
from miliastra.native.scene_load import replay
import scene_authoring


def part(x, solid=False):
    return {'shape': 'cube', 'position_m': [x, 0, 0], 'solid': solid, 'color': '#AABBCC'}


def layout():
    return {'schema': 1, 'version': '7.2', 'mode': 'beyond', 'models': 'blocks.json', 'objects': [
        {'key': 'a', 'model': 'model', 'name': 'deck', 'position_m': [0, 2, 0], 'rotation_deg': [0, 90, 0]},
        {'key': 'b', 'model': 'model', 'name': 'tower', 'position_m': [80, 2, 0]}]}


class LodTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.source = self.root / 'blocks.json'
        self.output = self.root / 'out'
        self.scene = self.root / 'scene.json'
        self.spec = {'schema': 1, 'name': 'test', 'separate_coplanar': False,
                     'parts': [part(-2), part(0), part(2)]}
        write_json(self.source, self.spec)

    def test_budget_locks_and_confirm_native_roundtrip(self):
        self.spec['parts'][1]['solid'] = True
        binary = encode(normalize(self.spec))
        src = self.root / 'source.gia'
        src.write_bytes(binary)
        distant_model(src, self.output, 2, [3], distances=[5, 8])
        self.assertEqual(read_json(self.output / 'scene.json')['version'], '7.3')
        tiers = read_json(self.output / 'tiers.json')['elements']
        self.assertEqual([len(t['parts']) for t in tiers], [2, 1])
        self.assertEqual([t['host_solid'] for t in tiers], [True, False])
        frames = self.root / 'frames.json'
        write_json(frames, [[[4, 0, 0]], [[9, 0, 0]]])
        replay(self.output / 'scene.json', frames, self.root / 'sample')
        rows = read_json(self.root / 'sample/switches.json')['frames']
        self.assertEqual([row['active'] for row in rows], [['detail-1'], []])
        report = read_json(self.output / 'lod.json')
        self.assertEqual(report['removed'], [1])
        self.assertEqual(report['protected'], [2, 3])
        self.assertEqual(len(report['holdout']), 24)
        self.assertGreater(report['quality']['worst_pct'], 0)
        self.assertEqual(src.read_bytes(), binary)
        parts = decode((self.output / 'model.gia').read_bytes())[0]['parts']
        self.assertTrue(parts[0]['solid'])
        self.assertEqual(parts[1]['position_m'], [2, 0, 0])
        self.assertTrue((self.output / 'removed.html').is_file())
        with self.assertRaisesRegex(ValueError, '预算'):
            distant_model(src, self.output, 1, [1])

    def test_reject_silhouette_loss_bad_keys_and_alpha(self):
        with self.assertRaisesRegex(ValueError, '视角'):
            distant_model(self.source, self.output, 2, max_loss=0)
        self.assertFalse(self.output.exists())
        for keep in [[0], [4], [True]]:
            with self.assertRaises(ValueError):
                distant_model(self.source, self.output, 2, keep)
        self.spec['parts'][0]['opacity'] = 50
        write_json(self.source, self.spec)
        with self.assertRaisesRegex(ValueError, '不透明'):
            distant_model(self.source, self.output, 2)

    def test_static_split_transforms_and_load(self):
        spec = layout()
        spec['objects'][0]['placement'] = 'static'
        write_json(self.scene, spec)
        scene_authoring.build(self.scene, self.output)
        items = read_gia((self.output / 'scene.gia').read_bytes(), static_only=True)
        self.assertEqual(len(items), 3)
        self.assertAlmostEqual(abs(items[0]['position_m'][2]), 2)
        self.assertTrue(all(not item['solid'] for item in items))
        stats = read_json(self.output / 'scene-load.json')
        self.assertEqual(stats['placed'], {'parts': 6, 'instances': 1, 'static': 3})
        self.assertEqual(sum(row['parts'] for row in stats['cells']), 6)
        self.assertEqual(stats['templates'][0]['expanded_parts'], 3)
        self.spec['parts'][0]['solid'] = True
        write_json(self.source, self.spec)
        with self.assertRaisesRegex(ValueError, '碰撞'):
            scene_authoring.build(self.scene, self.root / 'invalid')

    def test_regions_replay_and_solid_guard(self):
        spec = layout()
        spec['regions'] = [{'key': 'r', 'center_m': [0]*3, 'enter_m': 5, 'leave_m': 8,
                            'near': ['a'], 'far': ['b']}]
        write_json(self.scene, spec)
        frames = self.root / 'frames.json'
        write_json(frames, [[[4, 0, 0]], [[7, 0, 0]], [[10, 0, 0]]])
        replay(self.scene, frames, self.output)
        rows = read_json(self.output / 'switches.json')['frames']
        self.assertEqual([row['active'] for row in rows], [['a'], ['a'], ['b']])
        self.spec['parts'][0]['solid'] = True
        write_json(self.source, self.spec)
        with self.assertRaisesRegex(ValueError, '碰撞'):
            replay(self.scene, frames, self.root / 'blocked')
