"""Static mesh source tests. Build all input in memory, including the plugin's own GLB."""
import json
import math
import struct
import unittest
from unittest.mock import patch

import model_web
from miliastra.native import mesh_source as source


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
