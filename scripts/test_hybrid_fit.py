"""Opt-in scene fitting, error metrics and native readback."""
import contextlib
import io
import json
from pathlib import Path
import tempfile
import unittest

from miliastra.native import model_gia
from miliastra.native.hybrid_fit import fit
from model_web import glb
import scene_authoring


def source(cells, **kwargs):
    return json.dumps(dict(schema=1, cell_m=.125, voxels=cells, **kwargs)).encode()


def roundtrip(data, suffix='.json', **kwargs):
    model, report, verify = fit(data, suffix, **kwargs)
    elements = model_gia.normalize(model)
    result = model_gia.decode(model_gia.encode(elements))
    report.update(verify(result))
    return result, report


FLOOR = [[x, 0, z, [180, 125, 30]] for x in range(-3, 3) for z in range(5)]
DOME = [[x, y, z, [0, 125, 180]] for x in range(-3, 3) for z in range(-3, 3) for y in range(1, 7)
        if (x+.5)**2 + (z+.5)**2 + (y-3.5)**2 <= 9]


class HybridFitTest(unittest.TestCase):
    def test_dense_curve_preview_does_not_change_native_meshes(self):
        from model_preview import triangles, MESHES
        from unittest.mock import patch
        part = model_gia.normalize({'schema': 1, 'parts': [{'shape': 'sphere'}]})[0]['parts'][0]
        with patch.dict(MESHES, {10009002: [None] * 120001}):
            self.assertLess(len(triangles([part, part])), 150)
            self.assertEqual(len(MESHES[10009002]), 120001)

    def test_separate_contacts_keep_original_grid_and_detect_modified_gia(self):
        data = source(FLOOR+DOME, collision_voxels=[c[:3] for c in FLOOR])
        result, r = roundtrip(data)
        self.assertEqual(r['shapes'], {'cube': 1, 'sphere': 1})
        self.assertEqual((r['solid_cells'], r['solid_parts']), (30, 1))
        self.assertTrue(result[0]['host_solid'])
        contacts = [p for p in result[0]['parts'] if p['solid']]
        self.assertEqual(contacts[0]['scale'], [.75, .125, .625])
        self.assertEqual(r['grid_quality']['occupancy_iou'], 1)
        self.assertEqual(len(r['grid_quality']['views']), 6)
        self.assertTrue(all(v['front_color_match'] == 1 for v in r['grid_quality']['views'].values()))
        contacts[0]['position_m'][0] += .125
        with self.assertRaisesRegex(ValueError, '碰撞'):
            fit(data, '.json')[2](result)
        for option in ('none', 'exact'):
            result, r = roundtrip(data, collision=option)
            self.assertEqual(result[0]['host_solid'], option == 'exact')
            self.assertTrue(all(p['solid'] == (option == 'exact') for p in result[0]['parts']))
            if option == 'exact':
                self.assertEqual(set(r['shapes']), {'cube'})

    def test_decorative_gia_and_budgeted_split(self):
        data = source([[i*2, 0, 0, [20, 45, 22]] for i in range(1000)])
        with self.assertRaisesRegex(ValueError, '1000.*999'):
            fit(data, '.json')
        result, r = roundtrip(data, budget=1000)
        self.assertEqual([len(e['parts']) for e in result], [999, 1])
        self.assertFalse(any(e['host_solid'] for e in result))
        self.assertEqual(r['parts'], 1000)

    def test_mesh_roundtrip_poles_colours_and_thin_panels(self):
        for shape in ('sphere', 'cylinder', 'cone', 'cube'):
            parts = model_gia.normalize({'schema': 1, 'parts': [{'shape': shape, 'color': '#012345'}]})
            result, r = roundtrip(glb(parts[0]['parts']), '.glb', resolution=32)
            self.assertEqual(r['shapes'], {shape: 1})
            self.assertEqual(result[0]['parts'][0]['colour']['rgb'], 0x012345)
            self.assertGreaterEqual(r['grid_quality']['occupancy_iou'], .96)
        obj = b'v 0 0 0\nv 1 0 0\nv 0 1 0\nf 1 2 3'
        result, r = roundtrip(obj, '.obj')
        self.assertEqual(result[0]['parts'][0]['template_id'], 20001925)
        self.assertIsNone(r['grid_quality'])
        with self.assertRaisesRegex(ValueError, '碰撞'):
            fit(obj, '.obj', collision='exact')

    def test_reject_invalid_input_and_flags(self):
        for data in (source([]), source(FLOOR*2), source(FLOOR, collision_voxels=[[0, 9, 0]]),
                     source(FLOOR, typo=False), source([[0, 0, 0, [1, True, 3]]])):
            with self.assertRaises(ValueError):
                fit(data, '.json')
        for kwargs in ({'resolution': 0}, {'budget': 5001}, {'tolerance': float('nan')},
                       {'collision': 'all'}, {'tolerance': .21}):
            with self.assertRaises(ValueError):
                fit(source(FLOOR), '.json', **kwargs)

    def test_scene_fit_command_and_reproducible_model(self):
        with tempfile.TemporaryDirectory() as folder:
            path, out = Path(folder)/'grid.json', Path(folder)/'asset'
            path.write_bytes(source(FLOOR + DOME))
            with self.assertRaisesRegex(ValueError, '预算'):
                scene_authoring.main(['fit', str(path), '--out', str(out), '--budget', '1'])
            self.assertFalse(out.exists())
            with contextlib.redirect_stdout(io.StringIO()):
                scene_authoring.main(['fit', str(path), '--out', str(out)])
            for name in ['fit.json', 'hero.png', 'preview.html', 'preview.png', 'IMPORT.md']:
                self.assertTrue((out/name).is_file())
            manifest = json.loads((out/'manifest.json').read_bytes())
            self.assertEqual(manifest['checks'], {'readback': 'passed', 'host': 'not_checked', 'editor': 'not_checked'})
            spec = json.loads((out/'model.json').read_bytes())
            gia = (out/'model.gia').read_bytes()
            self.assertEqual(model_gia.encode(model_gia.normalize(spec)), gia)
            self.assertEqual(manifest['fit']['gia_bytes'], len(gia))


if __name__ == '__main__':
    unittest.main()
