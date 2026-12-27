"""Synthetic surface and welded attachment fixtures, including GIA readback."""
import io
from itertools import product
import math
from pathlib import Path
import struct
from tempfile import TemporaryDirectory
import unittest

from PIL import Image
from miliastra.native.fit_geometry import raster_grid
from miliastra.native.hybrid_fit import _local, fit
from miliastra.native.mesh_fit import sample_mesh
from miliastra.native.mesh_patches import detect_patches
from miliastra.native.mesh_source import read_mesh
from miliastra.native.mesh_surface import solid_core
from miliastra.native.model_gia import decode, encode, normalize
from model_preview import _rotate, triangles
from test_mesh_source import _pack, _textured


BLUE = (22, 49, 78)
GOLD = (240, 182, 58)


def _texture(vertices, image, mode='OPAQUE'):
    doc, _ = _textured()
    stream = io.BytesIO()
    image.save(stream, format='PNG')
    binary = b''.join(struct.pack('<5f', *row) for row in vertices)
    png = stream.getvalue()
    doc['buffers'][0]['byteLength'] = len(binary)+len(png)
    doc['bufferViews'] = [
        {'buffer': 0, 'byteStride': 20, 'byteLength': len(binary)},
        {'buffer': 0, 'byteOffset': len(binary), 'byteLength': len(png)}]
    doc['accessors'] = [
        {'bufferView': 0, 'componentType': 5126, 'count': len(vertices), 'type': 'VEC3'},
        {'bufferView': 0, 'componentType': 5126, 'count': len(vertices), 'type': 'VEC2', 'byteOffset': 12}]
    doc['meshes'][0]['primitives'] = [{'attributes': {'POSITION': 0, 'TEXCOORD_0': 1}, 'material': 0}]
    doc['images'][0]['bufferView'] = 1
    doc['materials'][0]['alphaMode'] = mode
    return _pack(doc, binary + png)


def _sign(mask=False, repeat=1, mode='OPAQUE'):
    image = Image.new('RGBA', (8, 8), BLUE)
    for x, y in product(range(8), repeat=2):
        if x == 2 or y == 3:
            image.putpixel((x, y), (*GOLD, 0 if mask else 255))
    vertices = [(x, y, 0, x*repeat, 1-y) for x, y in
                ((0, 0), (1, 0), (1, 1), (0, 0), (1, 1), (0, 1))]
    return _texture(vertices, image, mode)


def _cube():
    vertices = list(product((0, 1), repeat=3))
    data = []
    for i, face in enumerate(('0132', '4576', '0154', '2376', '0264', '1375')):
        for j in (0, 1, 2, 0, 2, 3):
            data.append((*vertices[int(face[j])], (i+(j in (1, 2)))/6, float(j > 1)))
    image = Image.new('RGB', (6, 1))
    image.putdata([(32*i, 128, 64) for i in range(6)])
    return _texture(data, image)


def _welded(top=2, cone=False):
    def point(r, z, i):
        theta = math.tau*i/24
        return tuple(_rotate((r*math.cos(theta), r*math.sin(theta), z), (18, 21, 13)))

    rings = [[point(r, z, i) for i in range(24)]
             for r, z in ((1, 0), (1, 1), (.5, 1), (.5, top))]
    faces = []
    for p, q in zip(rings[:2 if cone else 3], rings[1:]):
        for i in range(24):
            a, b, c, d = p[i-1], p[i], q[i], q[i-1]
            faces.extend([(a, b, c, GOLD), (a, c, d, GOLD)])
    for ring, z in ((rings[0], 0), (rings[2 if cone else 3], top)):
        for i in range(24):
            a, b = ring[i-1], ring[i]
            faces.append((point(0, z, 0), b if not z else a, a if not z else b, GOLD))
    return faces


def _obj(faces):
    lines = []
    for face in faces:
        lines.extend(f'v {x} {y} {z}' for x, y, z in face[:3])
        lines.append('f -3 -2 -1')
    return '\n'.join(lines).encode()


def _back(raw, suffix='.glb', **kwargs):
    model, report, verify = fit(raw, suffix, **kwargs)
    decoded = decode(encode(normalize(model)))
    verify(decoded)
    return [p for e in decoded for p in e['parts']], report


class SurfaceTest(unittest.TestCase):
    def test_surface_preserves_air_walls_and_occupancy(self):
        grid = {p: (p[0], 0, 0) for p in product(range(9), repeat=3)
                if p[:2] != (3, 3) and p != (6, 6, 6)}
        packed, changed = solid_core(grid)
        self.assertGreater(changed, 0)
        self.assertEqual(grid.keys(), packed.keys())
        for p in grid:
            if min(p) == 0 or max(p) == 8 or p in ((3, 4, 4), (6, 5, 6)):
                self.assertEqual(grid[p], packed[p])

    def test_cube_keeps_every_exposed_cell(self):
        raw = _cube()
        full, _ = _back(raw, resolution=12, strategy='grid')
        parts, report = _back(raw, resolution=12, surface_colors=True)
        self.assertLess(len(parts), len(full))
        self.assertEqual(len(parts), 7)
        self.assertEqual(report['mesh']['interior_recolored_cells'], 1000)
        faces, _ = read_mesh(raw, '.glb')
        grid, _, origin, step, _ = sample_mesh(faces, 12, 999)
        got = raster_grid([_local(p, origin, step) for p in parts])
        self.assertEqual(grid.keys(), got.keys())
        self.assertTrue(all(grid[p] == got[p] for p in grid if min(p) == 0 or max(p) == 11))

    def test_dense_uv_and_cutout(self):
        for mode, masked in (('OPAQUE', False), ('MASK', True)):
            parts, report = _back(_sign(mask=True, mode=mode), surface_colors=True)
            self.assertEqual(len(parts), report['mesh']['uv_parts'])
            for x, y in product(range(8), repeat=2):
                u, v = (x+.5)/8, (y+.5)/8
                hits = []
                for (a, b, c), rgb in triangles(parts):
                    def cross(p, q):
                        return (p[0]-u)*(q[1]-v) - (q[0]-u)*(p[1]-v)
                    if min(cross(a, b), cross(b, c), cross(c, a)) >= -1e-8:
                        hits.append(rgb)
                expected = set() if masked else {GOLD}
                self.assertEqual(set(hits), expected if x == 2 or y == 4 else {BLUE})

    def test_nonrectangular_chart_is_clipped(self):
        doc, data = _textured()
        parts, _ = _back(_pack(doc, data), surface_colors=True)
        self.assertEqual(len({p['colour']['rgb'] for p in parts}), 3)
        area = sum(p['scale'][1]*1.3*p['scale'][2]*2.7/2 for p in parts)
        self.assertAlmostEqual(area, .5, places=5)

    def test_atlas_float32_edge_and_repeat(self):
        image = Image.new('RGB', (3, 1))
        image.putdata([BLUE, GOLD, BLUE])
        vertices = [(x, y, 0, (1+x)/3, y) for x, y in
                    ((0, 0), (1, 0), (1, 1), (0, 0), (1, 1), (0, 1))]
        parts, _ = _back(_texture(vertices, image), surface_colors=True)
        self.assertEqual(len(parts), 1)
        self.assertEqual(parts[0]['colour']['rgb'], int.from_bytes(GOLD, 'big'))
        parts, _ = _back(_sign(repeat=2), surface_colors=True)
        self.assertAlmostEqual(sum(p['scale'][0]*p['scale'][1] for p in parts
                                   if p['colour']['rgb'] == int.from_bytes(GOLD, 'big')), 15/64)

    def test_obj_mask_and_vertical_mapping(self):
        raw = (b'mtllib panel.mtl\nusemtl panel\nv 0 0 0\nv 1 0 0\nv 1 1 0\nv 0 1 0\n'
               b'vt 0 0\nvt 1 0\nvt 1 1\nvt 0 1\nf 1/1 2/2 3/3 4/4\n')
        with TemporaryDirectory() as folder:
            root = Path(folder)
            image = Image.new('RGBA', (1, 2), (*BLUE, 0))
            image.putpixel((0, 0), (*GOLD, 255))
            image.save(root/'panel.png')
            material = root/'panel.mtl'
            material.write_text('newmtl panel\nd 1\nmap_Kd panel.png\n')
            parts, _ = _back(raw, '.obj', surface_colors=True, obj_dir=root)
            self.assertEqual(len(parts), 1)
            self.assertAlmostEqual(parts[0]['position_m'][1], .75)
            self.assertEqual(parts[0]['colour']['rgb'], int.from_bytes(GOLD, 'big'))
            material.write_text('newmtl panel\nd 0.5\nmap_Kd panel.png\n')
            with self.assertRaisesRegex(ValueError, '透明度'):
                fit(raw, '.obj', surface_colors=True, obj_dir=root)

    def test_bounds(self):
        for raw, expected in ((_sign(mode='BLEND'), 'MASK'), (_sign(repeat=1e5), 'UV')):
            with self.assertRaisesRegex(ValueError, expected):
                fit(raw, '.glb', surface_colors=True)
        with self.assertRaisesRegex(ValueError, '预算'):
            fit(_sign(), '.glb', surface_colors=True, budget=2)
        for options in ({'surface_colors': True}, {'local_curves': True}):
            for key in ('exact', 'proxy'):
                with self.assertRaisesRegex(ValueError, '碰撞'):
                    fit(_sign(), '.glb', collision=key, **options)
            with self.assertRaisesRegex(ValueError, 'OBJ'):
                fit(b'{}', '.json', **options)
            with self.assertRaisesRegex(ValueError, '匹配'):
                fit(_sign(), '.glb', native_match='auto', **options)

    def test_attachment_and_parent_round_trip(self):
        for cone in (False, True):
            raw = _obj(_welded(cone=cone))
            parts, report = _back(raw, '.obj', local_curves=True, budget=2)
            self.assertEqual(report['mesh']['local_curves'], 1)
            self.assertEqual(report['mesh']['residual_triangles'], 0)
            self.assertEqual(len(parts), 2)
            self.assertEqual(report['shapes'].get('cone', 0), int(cone))
            self.assertTrue(all(not p['solid'] for p in parts))
            self.assertEqual(sorted(round(p['scale'][0]) for p in parts), [1, 2])

    def test_no_false_peg_or_patch_across_seam(self):
        solid = _welded()
        seam = solid[:]
        seam[-1] = (*seam[-1][:3], BLUE)
        for faces, tol in ((_welded(top=.5), .04), (solid[:-1], .04), (seam, .04), (solid, .001)):
            parts, residual, _ = detect_patches(faces, tol)
            self.assertEqual(parts, [])
            self.assertEqual(len(residual), len(faces))
