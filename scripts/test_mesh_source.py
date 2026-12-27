"""Static mesh source tests. Only opt-in local material tests need temporary files."""
import base64
from collections import Counter
import hashlib
import io
import json
import math
from pathlib import Path
import struct
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from PIL import Image
import model_web
from miliastra.native import mesh_source as source
from miliastra.native.mesh_fit import sample_mesh


def _indexed():
    # Interleaved POSITION and normalized COLOR_0 plus a separate index view.
    vertices = [(0, 0, 0, 255, 0, 0), (1, 0, 0, 0, 255, 0), (0, 1, 0, 0, 0, 255)]
    binary = b''.join(struct.pack('<3f3Bx', *row) for row in vertices) + struct.pack('<3H', 0, 1, 2)
    doc = {
        'asset': {'version': '2.0'}, 'scenes': [{'nodes': [0]}], 'nodes': [{'mesh': 0}],
        'buffers': [{'byteLength': len(binary)}],
        'bufferViews': [{'buffer': 0, 'byteStride': 16, 'byteLength': 48},
                        {'buffer': 0, 'byteOffset': 48, 'byteLength': 6}],
        'accessors': [
            {'bufferView': 0, 'componentType': 5126, 'count': 3, 'type': 'VEC3'},
            {'bufferView': 0, 'componentType': 5121, 'count': 3, 'type': 'VEC3',
             'normalized': True, 'byteOffset': 12},
            {'bufferView': 1, 'componentType': 5123, 'count': 3, 'type': 'SCALAR'}],
        'meshes': [{'primitives': [{'attributes': {'POSITION': 0, 'COLOR_0': 1},
                                    'indices': 2, 'material': 0}]}],
        'materials': [{'pbrMetallicRoughness': {'baseColorFactor': [1, 0.5, 0, 1]}}]
    }
    return doc, binary


def _pack(doc, binary):
    text = json.dumps(doc).encode()
    text += b' ' * (-len(text) % 4)
    binary += b'\0' * (-len(binary) % 4)
    header = struct.pack('<4sIII4s', b'glTF', 2, 28 + len(text) + len(binary), len(text), b'JSON')
    return header + text + struct.pack('<I4s', len(binary), b'BIN\0') + binary


def _image(fmt='PNG'):
    pixels = Image.new('RGB', (2, 2), (128, 128, 128))
    if fmt == 'PNG':
        pixels.putdata([(255, 0, 0), (0, 255, 0), (0, 0, 255), (255, 255, 255)])
    buffer = io.BytesIO()
    pixels.save(buffer, format=fmt)
    return buffer.getvalue()


def _textured():
    doc, binary = _indexed()
    binary += b'\0\0'  # align the UVs
    uv = struct.pack('<6f', 0, 0, .875, 0, 0, .875)
    png = _image()
    doc['bufferViews'].extend([
        {'buffer': 0, 'byteOffset': len(binary), 'byteLength': len(uv)},
        {'buffer': 0, 'byteOffset': len(binary) + len(uv), 'byteLength': len(png)}])
    binary += uv + png
    doc['buffers'][0]['byteLength'] = len(binary)
    doc['accessors'].append({'bufferView': 2, 'componentType': 5126, 'count': 3, 'type': 'VEC2'})
    doc['meshes'][0]['primitives'][0]['attributes'] = {'POSITION': 0, 'TEXCOORD_0': 3}
    doc['textures'] = [{'source': 0}]
    doc['images'] = [{'bufferView': 3, 'mimeType': 'image/png'}]
    doc['materials'][0]['pbrMetallicRoughness'] = {'baseColorTexture': {'index': 0}}
    return doc, binary


_OBJ = (b'mtllib test.mtl\nusemtl paint\nv 0 0 0\nv 1 0 0\nv 0 1 0\n'
        b'vt 0 0\nvt 0.875 0\nvt 0 0.875\nf 1/-3 2/-2 3/-1\n')


class MeshSourceTest(unittest.TestCase):
    def test_obj_negative_indices_colours_and_winding(self):
        data = b"""# RGB
v 0 0 1 1 0 0
v 2 0 1 0 1 0
v 2 2 1 0 0 1
v 0 2 1 255 255 255
f -4//1 -3//1 -2//1 -1//1 # quad
"""
        tris, warnings = source.read_mesh(data, '.OBJ')
        self.assertEqual(tris, [((0, 0, -1), (2, 2, -1), (2, 0, -1), (85, 85, 85)),
                                ((0, 0, -1), (0, 2, -1), (2, 2, -1), (170, 85, 170))])
        self.assertEqual(warnings, [])

    def test_obj_ignores_materials_and_degenerate_faces(self):
        data = b'mtllib ../outside.mtl\nv 0 0 0\nv 1 0 0\nv 0 0 1\nf 1 2 2\nf 1 2 3'
        tris, warnings = source.read_mesh(data, '.obj')
        self.assertEqual(len(tris), 1)
        self.assertEqual(tris[0][3], (190, 194, 200))
        self.assertEqual(len(warnings), 2)
        with patch.object(source, 'MAX_TRIANGLES', 1), self.assertRaisesRegex(ValueError, '最多'):
            source.read_mesh(data, '.obj')

    def test_reject_obj_invalid_or_concave(self):
        points = b'v 0 0 0\nv 1 0 0\nv 0.25 0.25 0\nv 0 1 0\n'
        for face in (b'f 1 2 3 4', b'f 0 1 2', b'f -5 1 2', b'f 1 2 5', b'v inf 0 0', b'v nan 0 0', b''):
            with self.subTest(face=face), self.assertRaises(ValueError):
                source.read_mesh(points + face, '.obj')

    def test_preview_glb_round_trip(self):
        box = {'template_id': 10009001, 'position_m': [0, 0, 0], 'rotation_deg': [0, 0, 0],
               'scale': [2, 4, 6], 'colour': {'rgb': 0x478903, 'opacity': 100}}
        data = model_web.glb([], moving=[{'position_m': [2, 3, 4], 'parts': [box]}])
        tris, warnings = source.read_mesh(data, '.glb')
        self.assertEqual(warnings, [])
        self.assertEqual(len(tris), 12)
        self.assertEqual({t[3] for t in tris}, {(71, 137, 3)})
        self.assertEqual({p for t in tris for p in t[:3]},
                         {(x, y, z) for x in (1, 3) for y in (1, 5) for z in (1, 7)})

    def test_glb_hierarchy_instances_indices_and_colour(self):
        doc, binary = _indexed()
        doc['nodes'] = [
            {'matrix': [1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 3, 4, 5, 1], 'children': [1, 2]},
            {'mesh': 0, 'translation': [2, 0, 1], 'scale': [-2, 1, 1]},
            {'mesh': 0, 'rotation': [0, 0, math.sqrt(0.5), math.sqrt(0.5)], 'scale': [3, 2, 1]},
            {'mesh': 0},  # excluded from active scene
        ]
        tris, warnings = source.read_mesh(_pack(doc, binary), '.glb')
        self.assertEqual(warnings, [])
        self.assertEqual(len(tris), 2)
        self.assertEqual(tris[0], ((5, 4, -6), (3, 4, -6), (5, 5, -6), (156, 113, 0)))
        for p, q in zip(tris[1][:3], [(3, 4, -5), (1, 4, -5), (3, 7, -5)]):
            self.assertLess(math.dist(p, q), 1e-6)
        with patch.object(source, 'MAX_TRIANGLES', 1), self.assertRaisesRegex(ValueError, '最多'):
            source.read_mesh(_pack(doc, binary), '.glb')

    def test_glb_no_external_access(self):
        doc, binary = _indexed()
        doc['materials'][0]['pbrMetallicRoughness']['baseColorTexture'] = {'index': 0}
        doc['images'] = [{'uri': '../outside.png'}]
        _, warnings = source.read_mesh(_pack(doc, binary), '.glb')
        self.assertIn('贴图', ''.join(warnings))
        doc['buffers'][0]['uri'] = '../outside.bin'
        with self.assertRaisesRegex(ValueError, '内嵌'):
            source.read_mesh(_pack(doc, binary), '.glb')

    def test_glb_png_uv_winding_instances_and_cache(self):
        doc, binary = _textured()
        doc['nodes'].append({'mesh': 0, 'scale': [-1, 1, 1]})
        doc['scenes'][0]['nodes'].append(1)
        with patch.object(Image, 'open', wraps=Image.open) as opened:
            tris, warnings = source.read_mesh(_pack(doc, binary), '.glb')
            self.assertEqual(opened.call_count, 1)
        self.assertEqual(warnings, [])
        a, b = (face[3] for face in tris)
        self.assertEqual(a, (255, 0, 0))
        self.assertEqual(a.sample(1, 0), (0, 0, 255))
        self.assertEqual(a.sample(0, 1), (0, 255, 0))
        self.assertEqual(b.sample(1, 0), (0, 255, 0))
        self.assertEqual(b.sample(0, 1), (0, 0, 255))

    def test_glb_jpeg_uri_multiplies_linear_base_and_vertex_color(self):
        doc, binary = _textured()
        doc['images'][0] = {'uri': 'data:image/jpeg;base64,' + base64.b64encode(_image('JPEG')).decode()}
        doc['materials'][0]['pbrMetallicRoughness']['baseColorFactor'] = [1, .5, 0, 1]
        doc['meshes'][0]['primitives'][0]['attributes']['COLOR_0'] = 1
        tris, _ = source.read_mesh(_pack(doc, binary), '.glb')
        color = tris[0][3]
        self.assertEqual(color.sample(0, 0), (128, 0, 0))
        self.assertEqual(color.sample(0, 1), (0, 92, 0))
        self.assertEqual(color.sample(1, 0), (0, 0, 0))

    def test_glb_uv_transform_and_wrapping(self):
        doc, binary = _textured()
        info = doc['materials'][0]['pbrMetallicRoughness']['baseColorTexture']
        info['extensions'] = {'KHR_texture_transform': {'offset': [-.5, 1]}}
        doc['textures'][0]['sampler'] = 0
        for mode, expected in [(10497, (0, 255, 0)), (33071, (0, 0, 255)), (33648, (0, 0, 255))]:
            doc['samplers'] = [{'wrapS': mode, 'wrapT': mode}]
            tris, _ = source.read_mesh(_pack(doc, binary), '.glb')
            self.assertEqual(tris[0][3], expected)

    def test_glb_texture_limits_and_no_remote_load(self):
        doc, binary = _textured()
        with patch('miliastra.native.mesh_texture._MAX_PIXELS', 3), self.assertRaisesRegex(ValueError, '像素'):
            source.read_mesh(_pack(doc, binary), '.glb')
        with self.assertRaisesRegex(ValueError, '贴图'):
            source.read_mesh(_pack(doc, binary[:80] + bytes(len(binary)-80)), '.glb')
        doc['images'][0] = {'uri': 'https://example.invalid/paint.png'}
        with patch.object(Image, 'open', side_effect=AssertionError):
            tris, warnings = source.read_mesh(_pack(doc, binary), '.glb')
        self.assertEqual(tris[0][3], (190, 194, 200))
        self.assertIn('外部贴图', ''.join(warnings))

    def test_obj_opt_in_material_texture_v_origin_and_hashes(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            files = {'test.mtl': b'newmtl paint\nKd 1 1 0.5\nmap_Kd paint.png\n', 'paint.png': _image()}
            for name, raw in files.items():
                (root / name).write_bytes(raw)
            hashes = {}
            tris, _ = source.read_mesh(_OBJ, '.obj', asset_hashes=hashes)
            self.assertEqual(tris[0][3], (190, 194, 200))
            self.assertFalse(hashes)
            tris, warnings = source.read_mesh(_OBJ, '.obj', obj_dir=root, asset_hashes=hashes)
            self.assertEqual(warnings, [])
            self.assertEqual(hashes, {str(root/name): hashlib.sha256(raw).hexdigest() for name, raw in files.items()})
            color = tris[0][3]
            self.assertEqual(color, (0, 0, 188))
            self.assertEqual(color.sample(1, 0), (255, 0, 0))
            self.assertEqual(color.sample(0, 1), (255, 255, 188))

    def test_obj_rejects_traversal_streams_and_links(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            mtl = root / 'test.mtl'
            with self.assertRaisesRegex(ValueError, '同目录'):
                source.read_mesh(_OBJ.replace(b'test.mtl', b'../test.mtl'), '.obj', obj_dir=root)
            for name in ('../photo.png', '..\\photo.png', 'https://example.invalid/a.jpg', 'file:ads.png', 'CON.jpg',
                         'C:/a.png', '/a.png', 'bad.bin'):
                mtl.write_text('newmtl paint\nmap_Kd ' + name, encoding='utf-8')
                with self.subTest(name=name), self.assertRaisesRegex(ValueError, '同目录'):
                    source.read_mesh(_OBJ, '.obj', obj_dir=root)
            mtl.write_text('newmtl paint\nmap_Kd link.png', encoding='utf-8')
            (root / 'photo.png').write_bytes(_image())
            link = root / 'link.png'
            try:
                link.symlink_to(root / 'photo.png')
            except OSError:
                link.hardlink_to(root / 'photo.png')
            with self.assertRaisesRegex(ValueError, '链接'):
                source.read_mesh(_OBJ, '.obj', obj_dir=root)

    def test_closed_mesh_samples_uv_at_each_surface_hit(self):
        # Every quad has the same UV square. The two triangle centroids see only two quadrants.
        vertices = ''.join(f'v {i&1} {(i>>1)&1} {i>>2}\n' for i in range(8))
        sides = ('1243', '5687', '1573', '2684', '1265', '3487')
        faces = ''.join('f ' + ' '.join(f'{p}/{i}' for i, p in enumerate(side, 1)) + '\n' for side in sides)
        obj = f'mtllib test.mtl\nusemtl paint\n{vertices}vt 0 0\nvt 1 0\nvt 1 1\nvt 0 1\n{faces}'
        with TemporaryDirectory() as directory:
            root = Path(directory)
            (root / 'test.mtl').write_text('newmtl paint\nmap_Kd paint.png\n', encoding='utf-8')
            (root / 'paint.png').write_bytes(_image())
            tris, _ = source.read_mesh(obj.encode(), '.obj', obj_dir=root)
        self.assertEqual(len({face[3] for face in tris}), 2)
        grid, panels, *_ = sample_mesh(tris, 8, 100)
        self.assertEqual(panels, [])
        self.assertEqual(Counter(grid.values()), {(255, 0, 0): 128, (0, 255, 0): 128,
                                                   (0, 0, 255): 128, (255, 255, 255): 128})

    def test_glb_bad_structure_and_indices(self):
        for table, index, changes in (
                ('nodes', 0, {'children': [0]}), ('nodes', 0, {'mesh': -1}), ('nodes', 0, {'skin': 0}),
                ('accessors', 0, {'count': 999999999}), ('accessors', 0, {'byteOffset': -4}),
                ('accessors', 0, {'sparse': {}}), ('accessors', 1, {'count': 2}),
                ('bufferViews', 0, {'byteLength': 44}), ('bufferViews', 0, {'byteStride': 3})):
            doc, binary = _indexed()
            doc[table][index].update(changes)
            with self.subTest(table=table, changes=changes), self.assertRaises(ValueError):
                source.read_mesh(_pack(doc, binary), '.glb')
        doc, binary = _indexed()
        for bad in (b'', b'garbage', _pack(doc, binary)[:-2], _pack(doc, binary[:-2] + b'\x03\x00'),
                    _pack(doc, struct.pack('<f', math.nan) + binary[4:])):
            with self.assertRaises(ValueError):
                source.read_mesh(bad, '.glb')

    def test_unsupported_inputs_are_rejected(self):
        doc, binary = _indexed()
        data = _pack(doc, binary)
        with self.assertRaisesRegex(ValueError, '格式'):
            source.read_mesh(data, '.gltf')
        with patch.object(source, 'MAX_BYTES', len(data) - 1), self.assertRaisesRegex(ValueError, 'MiB'):
            source.read_mesh(data, '.glb')
        for fields in ({'mode': 1}, {'targets': [{'POSITION': 0}]},
                       {'extensions': {'KHR_draco_mesh_compression': {}}}):
            doc['meshes'][0]['primitives'][0] = {'attributes': {'POSITION': 0}, **fields}
            with self.subTest(fields=fields), self.assertRaisesRegex(ValueError, '静态三角面'):
                source.read_mesh(_pack(doc, binary), '.glb')


if __name__ == '__main__':
    unittest.main()
