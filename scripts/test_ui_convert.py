"""Round-trip supported native controls and reject unsafe lossy conversions."""
import contextlib
import io
import itertools
from pathlib import Path
import tempfile
import unittest

from level_authoring import flt, integer, msg, pack, script_component
from level_inventory import container, fields, unique, vals
from miliastra.assets.pipeline import main
from miliastra.native.changes import protected_bytes
from miliastra.native.pictures import picture_gia, read
from miliastra.native.ui_check import inspect, message
from miliastra.native.ui_convert import ASSET, CLIENT, SERVER, _child, _mask, _read, convert
from miliastra.native.ui_gia import convert_mode


def original(shape=None):
    rows = [dict(type='rectangle', size=[91, 15], rotation=17, center=[-12, 8], name='同名',
                 color='#2174AD', alpha=.4, stretch=True),
            dict(type='text', size=[72, 26], center=[4, 6], text='千星', font_size=21, name='同名')]
    drawing = dict(elements=rows)
    if shape:
        drawing['mask'] = dict(shape=shape, center=[7.5, -10], size=[50, 30])
    return picture_gia('测试', read(drawing))


def values(data):
    _, entries = container(data)
    info = inspect(data)
    client = info['format'] == CLIENT
    _, _, _, pieces, _ = _read(unique(entries, 1), client, True)
    _, mask = _mask(pieces, client, info['mask'])
    return sorted([_child(v, client, False, (0, 0))[1:] for v in vals(entries, 2)],
                  key=lambda pair: pair[0][0]), mask


class UiConversionTest(unittest.TestCase):
    def test_six_directions(self):
        for mode in ['classic', 'beyond']:
            first = convert_mode(original(), mode)
            for src, dst in itertools.permutations([ASSET, CLIENT, SERVER], 2):
                with self.subTest(src=src, dst=dst, mode=mode):
                    a, _ = convert(first, src)
                    b, report = convert(a, dst)
                    self.assertEqual(report['status'], 'passed')
                    self.assertTrue(protected_bytes(a, b, [1, 2])['unchanged'])
                    info = inspect(a)
                    order = info['children'][::-1] if CLIENT in (src, dst) else info['children']
                    self.assertEqual(inspect(b)['children'], order)
                    self.assertEqual(inspect(b)['mode'], mode)
                    back, _ = convert(b, ASSET)
                    self.assertEqual(values(first), values(back))

    def test_mask_and_offsets(self):
        for shape in ['rectangle', 'ellipse']:
            a = original(shape)
            b, _ = convert(a, CLIENT)
            back, _ = convert(b, ASSET)
            self.assertEqual(values(a), values(back))
            self.assertEqual(values(a)[1], values(b)[1])
            self.assertNotEqual(values(a)[0], values(b)[0])
            with self.assertRaisesRegex(ValueError, 'drop-mask'):
                convert(b, SERVER)
            c, report = convert(b, SERVER, drop_mask=True)
            self.assertTrue(report['dropped_mask'])
            self.assertEqual(values(c), (values(a)[0], None))
            self.assertEqual(report['issues'], ['mask_loss', 'mask_changed'])

    def test_device_specific_offsets_and_unknown_effects(self):
        from miliastra.native.pictures import frame
        from miliastra.native.scene_edits import patch_fields
        data = original()
        header, rows = container(data)
        root = unique(rows, 1)
        obj = message(message(root, 19), 1)
        ident = unique(fields(obj), 501, 0)
        transform = frame(ident, [100, 12], [120, 100], 0, 0)
        transform = transform.replace(flt(501, 100), flt(501, 101), 1)
        def with_component(extra):
            modified = patch_fields(root, {19: (2, msg(1, obj+extra))})
            return pack(b''.join(msg(1, modified) if n == 1 else raw for n, _, _, raw in rows), header[1:4])
        client, report = convert(with_component(transform), CLIENT)
        self.assertEqual(report['parent_offset_delta']['0'], [101, 12])
        self.assertEqual(report['parent_offset_delta']['3'], [100, 12])
        self.assertEqual(values(client)[0][0][1][0][0][0]-values(client)[0][0][1][1][0][0], 1)
        from miliastra.native.ui_convert import _check_wrapper
        wrapped = message(transform, 505)
        with self.assertRaisesRegex(ValueError, '附加设置'):
            _check_wrapper(wrapped+integer(900, 1), wrapped, 13)

    def test_script_and_stale_reference(self):
        data, _ = convert(original(), CLIENT)
        header, rows = container(data)
        child = vals(rows, 2)[0]
        ident = unique(fields(message(message(child, 19), 1)), 501, 0)
        from miliastra.native.scene_edits import patch_fields
        obj = message(message(child, 19), 1)
        scripted = obj.replace(msg(505, script_component(ident, [])), msg(505, script_component(ident, [111])))
        modified = patch_fields(child, {19: (2, msg(1, scripted))})
        payload = b''.join(msg(2, modified) if k == 2 and v == child else raw for k, _, v, raw in rows)
        with self.assertRaisesRegex(ValueError, '脚本'):
            convert(pack(payload, header[1:4]), SERVER)
        with self.assertRaises(ValueError):
            convert(pack(b''.join(raw for k, _, _, raw in rows if k != 2), header[1:4]), SERVER)

    def test_cli(self):
        with tempfile.TemporaryDirectory() as d, contextlib.redirect_stdout(io.StringIO()):
            path, out = Path(d)/'group.gia', Path(d)/'client'
            path.write_bytes(original())
            main(['ui-convert', str(path), '--to', CLIENT, '--out', str(out)])
            self.assertEqual(inspect((out/'asset.gia').read_bytes())['format'], CLIENT)
            self.assertEqual(path.read_bytes(), original())
