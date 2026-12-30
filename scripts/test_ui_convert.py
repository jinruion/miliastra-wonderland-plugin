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
    def test_diagnose_and_repair_only_with_matching_reference(self):
        from miliastra.native.ui_convert import _payload, _rewrite_image, diagnose, repair_images
        ref = original()
        raw, _ = convert(ref, CLIENT)
        header, rows = container(raw)
        row = next(r for r in vals(rows, 2) if 96 in _read(r, True)[3])
        image = _payload(_read(row, True)[3][96], 84)
        def broken(marker, mismatch=0):
            image_data = integer(501, marker) + integer(502, unique(fields(image), 502, 0) ^ mismatch)
            image_data += integer(503, unique(fields(image), 503, 0))
            patch = msg(2, _rewrite_image(row, image_data))
            return pack(b''.join(patch if n == 2 and r == row else b for n, _, r, b in rows), header[1:4])
        bad = broken(1)
        issue, = diagnose(bad)
        self.assertEqual((issue['component'], issue['field']), (96, 501))
        with self.assertRaises(ValueError):
            convert(bad, SERVER)
        repaired, changes = repair_images(bad, ref)
        self.assertEqual(repaired, raw)
        self.assertEqual(changes, [issue['control']])
        self.assertEqual(diagnose(repaired), [])
        for candidate in (broken(1, 1), broken(2), raw):
            with self.assertRaises(ValueError):
                repair_images(candidate, ref)
        with tempfile.TemporaryDirectory() as tmp:
            src, match, out = Path(tmp)/'bad.gia', Path(tmp)/'ref.gia', Path(tmp)/'out'
            src.write_bytes(bad)
            match.write_bytes(ref)
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(main(['ui-check', str(src), '--to', SERVER]), 2)
                main(['ui-check', str(src), '--repair-from', str(match), '--out', str(out)])
            self.assertEqual(src.read_bytes(), bad)
            self.assertEqual((out/'asset.gia').read_bytes(), raw)

    def test_multi_group_order_mode_and_duplicate_ids(self):
        rows = [dict(type='rectangle', size=[24, 24], name='图标')]
        groups = [picture_gia('图层', read(dict(elements=rows)), first=i) for i in (1073742500, 1073742600)]

        def bundle(items):
            records = [raw for data in items for k, _, _, raw in container(data)[1] if k in (1, 2)]
            return pack(b''.join(records) + integer(4, 1), (1, 806, 3))
        data = bundle(groups)
        self.assertEqual(convert(data, ASSET)[0], data)
        converted, report = convert(data, CLIENT)
        self.assertEqual((report['verified_groups'], report['verified_controls']), (2, 2))
        self.assertEqual(inspect(converted)['mode'], 'classic')
        back, _ = convert(converted, ASSET)
        self.assertEqual(inspect(data), inspect(back))
        with self.assertRaisesRegex(ValueError, '重复'):
            convert(bundle([groups[0]]*2), CLIENT)

    def test_animation_bundle(self):
        from level_authoring import component, locator, self_meta
        from miliastra.native.pictures import frame, shown, titled
        from miliastra.native.ui_check import split_groups

        def animation(i, full, extra=b''):
            if full:
                pose = msg(505, component(i, 1, 11, 11, msg(11)+integer(501, 1), 4, 13,
                                          msg(11, integer(501, 1))+integer(501, 1)))
                effect = component(i, 39, 57, 48, b'', 41, 49, integer(501, 10002001)+extra)
            else:
                pose = frame(i, [10, 20], [200, 76], 0, 10)
                effect = component(i, 22, 39, 32, b'', 23, 32, integer(502, 10001001)+integer(503, 1)+extra)
            obj = integer(501, i)+msg(502, self_meta(i))+titled('动画')+shown(i)+pose+msg(505, effect)
            return msg(1, msg(1, locator(i))+integer(5, 21)+msg(19, msg(1, obj)))
        data = pack(animation(1073742511, False)+animation(1073742512, True), (1, 806, 3))
        client, report = convert(data, CLIENT)
        self.assertEqual(report['verified_controls'], 2)
        self.assertEqual(len(split_groups(client)), 2)
        self.assertEqual(convert(client, SERVER)[0], data)
        with self.assertRaisesRegex(ValueError, '未验证'):
            convert(pack(animation(1073742511, False, integer(900, 5)), (1, 806, 3)), CLIENT)
        with self.assertRaises(ValueError):
            convert(client, ASSET)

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
