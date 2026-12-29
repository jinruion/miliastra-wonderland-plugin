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
            mesh = glb(parts[0]['parts'])
            result, r = roundtrip(mesh, '.glb', resolution=32, strategy='grid')
            self.assertEqual(r['shapes'], {shape: 1})
            self.assertEqual(result[0]['parts'][0]['colour']['rgb'], 0x012345)
            self.assertGreaterEqual(r['grid_quality']['occupancy_iou'], .96)
            result, r = roundtrip(mesh, '.glb', resolution=32)
            self.assertEqual(r['mesh']['direct_parts'], 1)
            self.assertEqual(r['shapes'], {shape: 1})
            self.assertIsNone(r['grid_quality'])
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

    def test_proxy_connects_colours_without_blocking_the_gate(self):
        cells = [[x, y, 0, [80+x, 100+y, 10]] for x in range(9) for y in range(6)
                 if x not in (3, 4, 5) or y >= 4]
        data = source(cells + [[0, 7, 0, [220, 10, 10]]], collision_voxels=[p[:3] for p in cells])
        result, report = roundtrip(data, collision='proxy', max_colliders=3)
        self.assertEqual(report['solid_cells'], len(cells))
        self.assertEqual(report['proxy_parts'], 3)
        self.assertEqual(report['grid_quality']['occupancy_iou'], 1)
        contacts = [p for p in result[0]['parts'] if p['solid']]
        self.assertEqual(len(contacts), 3)
        for p in contacts:
            self.assertFalse(all(abs(v-x) <= s/2 for v, x, s in zip(
                [4.5*.125, 2.5*.125, .0625], p['position_m'], p['scale'])))
        contacts[0]['solid'] = False
        with self.assertRaisesRegex(ValueError, '碰撞'):
            fit(data, '.json', collision='proxy')[2](result)
        with self.assertRaisesRegex(ValueError, '预算'):
            fit(data, '.json', collision='proxy', max_colliders=2)
        with self.assertRaisesRegex(ValueError, '非空'):
            fit(source(FLOOR, collision_voxels=[]), '.json', collision='proxy')

    def test_preview_cap_can_trade_a_dense_curve_for_equivalent_boxes(self):
        _, r = roundtrip(source(DOME), max_triangles=700)
        self.assertEqual(set(r['shapes']), {'cube'})
        self.assertLessEqual(r['preview_triangles'], 700)
        self.assertEqual(r['grid_quality']['occupancy_iou'], 1)
        with self.assertRaisesRegex(ValueError, '预算'):
            fit(source(DOME), '.json', budget=1, max_triangles=700)
        with self.assertRaisesRegex(ValueError, '预算'):
            fit(source(FLOOR), '.json', max_elements=0)

    def test_estimates_match_standard_web_meshes(self):
        import struct
        from miliastra.native.fit_planning import WEB_FACES
        for shape, faces in WEB_FACES.items():
            part = {'template_id': 20001925} if shape == 'panel' else {'shape': shape}
            binary = glb(model_gia.normalize({'schema': 1, 'parts': [part]})[0]['parts'])
            size = struct.unpack_from('<I', binary, 12)[0]
            doc = json.loads(binary[20:20+size])
            self.assertEqual(sum(a['count']//3 for a in doc['accessors']), faces, shape)

    def test_named_prop_matching_uses_measured_bounds_only_when_requested(self):
        cells = [[x, y, z, [127, 86, 49]] for x in range(8) for y in range(10) for z in range(8)]
        raw = source(cells, name='木桶')
        self.assertEqual(roundtrip(raw)[1]['native_parts'], 0)
        elements, report = roundtrip(raw, native_match='auto')
        self.assertEqual(report['native_parts'], 1)
        self.assertFalse(report['native_match']['dimensions_verified'])
        self.assertIsNone(report['preview_triangles'])
        p = elements[0]['parts'][0]
        self.assertEqual(p['template_id'], report['native_match']['template_id'])
        self.assertFalse(p['solid'])
        bounds = scene_authoring._listed_sizes()[p['template_id']]
        for key, target in [('lo', [0, 0, 0]), ('hi', [1, 1.25, 1])]:
            for a, b, scale, expected in zip(bounds[key], p['position_m'], p['scale'], target):
                self.assertAlmostEqual(a*scale+b, expected, places=5)
        self.assertEqual(roundtrip(raw, native_match='__unlisted__')[1]['native_parts'], 0)
        with self.assertRaisesRegex(ValueError, '碰撞'):
            fit(raw, '.json', native_match='auto', collision='exact')

    def test_automatic_matching_skips_conflicting_display_meshes(self):
        cells = [[x, y, z, [1, 2, 3]] for x in range(6) for y in range(4) for z in range(20)]
        raw = source(cells, name='木质吊桥')
        _, report = roundtrip(raw, native_match='auto')
        self.assertEqual(report['native_parts'], 0)
        self.assertEqual(report['native_match']['skipped_dimension_conflicts'], [20001522])
        _, report = roundtrip(raw, native_match='木质吊桥')
        self.assertEqual(report['native_parts'], 1)
        self.assertTrue(report['native_match']['dimension_conflict'])
        self.assertEqual(report['native_match']['size_basis'], 'bounds')
        self.assertFalse(report['native_match']['dimensions_verified'])

    def test_separate_irregular_components_use_independent_pitches(self):
        parts = []
        for i, size in enumerate([1., .03]):
            parts.append({'shape': 'prism', 'scale': [size]*3, 'position_m': [2*i, 0, 0]})
        data = glb(model_gia.normalize({'schema': 1, 'parts': parts})[0]['parts'])
        _, r = roundtrip(data, '.glb', resolution=20)
        self.assertEqual(len(r['grids']), 2)
        self.assertGreater(r['grids'][0]['cell_m'], r['grids'][1]['cell_m'])
        self.assertTrue(all(len(g['candidates']) > 1 for g in r['sampling']))
        self.assertIsNone(r['grid_quality'])

    def test_hard_cap_preserves_merged_rectangles_in_alternate_plan(self):
        parts = [{'shape': 'sphere'}, {'shape': 'plane', 'position_m': [3, 0, 0]}]
        data = glb(model_gia.normalize({'schema': 1, 'parts': parts})[0]['parts'])
        _, r = roundtrip(data, '.glb', resolution=10, max_triangles=650)
        self.assertEqual(r['mesh']['mode'], 'sheets')
        self.assertEqual(r['mesh']['direct_sheets'], 1)
        self.assertLessEqual(r['preview_triangles'], 650)
        self.assertEqual(r['mesh']['rejected'][0]['mode'], 'direct')

    def test_readback_rejects_coincident_sheets_far_from_origin(self):
        obj = '\n'.join(f'v {x} {y} {z}' for x in ('700000', '700000.02')
                        for y, z in [(0, 0), (1, 0), (1, 1), (0, 1)])
        data = (obj + '\nf 1 2 3 4\nf 5 6 7 8').encode()
        for mode in ('auto', 'grid'):
            with self.assertRaisesRegex(ValueError, '单精度'):
                roundtrip(data, '.obj', strategy=mode)

    def test_obj_materials_tracked_in_scene_receipt(self):
        import hashlib
        from PIL import Image
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder).resolve()
            obj, mtl, png = root/'mesh.obj', root/'mesh.mtl', root/'test.png'
            obj.write_bytes(b'mtllib mesh.mtl\nusemtl test\nv 0 0 0\nv 1 0 0\nv 0 1 0\n'
                            b'vt 0 0\nvt 1 0\nvt 0 1\nf 1/1 2/2 3/3')
            mtl.write_bytes(b'newmtl test\nmap_Kd test.png')
            Image.new('RGB', (1, 1), (1, 2, 3)).save(png)
            out = root/'result'
            with contextlib.redirect_stdout(io.StringIO()):
                scene_authoring.main(['fit', str(obj), '--out', str(out), '--obj-materials'])
            receipt = json.loads((out/'manifest.json').read_bytes())
            self.assertEqual(receipt['inputs'], {str(p): hashlib.sha256(p.read_bytes()).hexdigest()
                                                 for p in (obj, mtl, png)})
            parts = model_gia.decode((out/'model.gia').read_bytes())[0]['parts']
            self.assertTrue(all(p['colour']['rgb'] == 0x010203 for p in parts))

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
