"""Interface picture groups as GIA files, and the conversion of any GIA between the classic and the beyond mode.

The controls are written by miliastra.native.pictures, the same way they go into a level. A mode is one top-level flag.
"""
import argparse
import json
from pathlib import Path

from authoring_io import finish, output_directory, sha
from miliastra.native.pictures import MOST, look, picture_gia

GIA_TAIL = b'\0\0\x06\x79'
MODES = ('beyond', 'classic')


def _varint(data, offset):
    value = shift = 0
    while True:
        if offset >= len(data):
            raise ValueError('GIA 顶层字段被截断')
        byte = data[offset]
        offset += 1
        value |= (byte & 127) << shift
        if byte < 128:
            return value, offset
        shift += 7
        if shift > 63:
            raise ValueError('GIA 顶层整数过长')


def _spans(data):
    """Top-level (field, wire, value-or-length, start, end) spans of a GIA container, checking its framing."""
    if not isinstance(data, (bytes, bytearray)) or len(data) < 24:
        raise ValueError('不是 GIA 文件：长度不足')
    total, *_, length = (int.from_bytes(data[i:i + 4], 'big') for i in range(0, 20, 4))
    if total != length + 20 or len(data) != length + 24 or data[20 + length:] != GIA_TAIL:
        raise ValueError('不是 GIA 文件：文件头、长度或结尾标记不符')
    content = data[20:20 + length]
    rows = []
    offset = 0
    while offset < len(content):
        start = offset
        key, offset = _varint(content, offset)
        field, wire = key >> 3, key & 7
        if wire == 0:
            value, offset = _varint(content, offset)
        elif wire == 2:
            value, offset = _varint(content, offset)
            offset += value
        elif wire in (1, 5):
            value = None
            offset += 8 if wire == 1 else 4
        else:
            raise ValueError('GIA 顶层含不支持的字段类型')
        if offset > len(content):
            raise ValueError('GIA 顶层字段被截断')
        rows.append((field, wire, value, start, offset))
    return rows


def top_level(data):
    """Return (field, wire, value-or-length) rows of a GIA container, checking its framing."""
    return [row[:3] for row in _spans(data)]


def gia_mode(data):
    """Classic files carry top-level field 4 = 1; beyond files omit it."""
    flags = [(wire, value) for field, wire, value in top_level(data) if field == 4]
    if not flags:
        return 'beyond'
    if flags == [(0, 1)]:
        return 'classic'
    raise ValueError('GIA 模式标记无法识别')


def convert_mode(data, mode):
    """Classic files carry top-level field 4 = 1 just before field 5; beyond files omit it. Nothing else changes."""
    if mode not in MODES:
        raise ValueError('模式只能是 classic 或 beyond')
    if gia_mode(data) == mode:
        return bytes(data)
    content = bytes(data[20:-len(GIA_TAIL)])
    spans = _spans(data)
    kept = b''.join(content[start:end] for field, _, _, start, end in spans if field != 4)
    if mode == 'classic':
        before = b''.join(content[start:end] for field, _, _, start, end in spans
                          if field != 4 and start < next((s for f, _, _, s, _ in spans if f == 5), len(content)))
        kept = before + b'\x20\x01' + kept[len(before):]
    result = (len(kept) + 20).to_bytes(4, 'big') + bytes(data[4:16]) + len(kept).to_bytes(4, 'big') + kept + GIA_TAIL
    from miliastra.native.changes import protected_bytes
    if gia_mode(result) != mode or not protected_bytes(data, result, [4])['unchanged']:
        raise ValueError('模式转换后回读不一致，未写出结果')
    return result


def image_group_gia(drawing, name, mode='beyond'):
    """The file and how many controls the group has."""
    from miliastra.native.ui_check import inspect

    if not isinstance(name, str) or not name.strip() or len(name) > 64:
        raise ValueError('名称需为 1–64 字的文字')
    data = convert_mode(picture_gia(name.strip(), drawing), mode)
    group = inspect(data)
    if len(group['children']) != len(drawing['elements']) or group['mask'] != bool(drawing.get('mask')):
        raise ValueError('图片组回读的控件数量或遮罩不一致')
    return data, len(drawing['elements'])


def _input(path):
    path = Path(path).resolve()
    return path, path.read_bytes()


def run_image_group(source, out, name=None, mode='beyond', *, size=None, shapes=None):
    path, raw = _input(source)
    drawing = look(path, list(size) if size else None, shapes)
    name = name or path.stem
    data, count = image_group_gia(drawing, name, mode)
    with output_directory(out) as stage:
        from miliastra.native.ui_preview import render

        (stage / 'asset.gia').write_bytes(data)
        render(drawing).save(stage / 'preview.png')
        return finish(stage, {str(path): sha(raw)}, kind='ui-image-group', name=name, mode=mode, size=drawing['size'],
                      controls=count, max_group_controls=MOST)


def run_convert(source, out, mode):
    path, raw = _input(source)
    data = convert_mode(raw, mode)
    with output_directory(out) as stage:
        (stage / path.name).write_bytes(data)
        return finish(stage, {str(path): sha(raw)}, kind='gia-mode', mode=mode, source_mode=gia_mode(raw),
                      changed=data != raw)


def main(argv=None):
    from miliastra.native.ui_check import FORMATS, preflight

    parser = argparse.ArgumentParser(prog='qianxing.py assets', description='界面 GIA：图片组和模式转换')
    sub = parser.add_subparsers(dest='op', required=True)
    check = sub.add_parser('ui-check', help='检查界面素材组或控件模板转换时的引用、顺序和遮罩')
    check.add_argument('source')
    check.add_argument('--to', choices=tuple(FORMATS.values()))
    check.add_argument('--after', help='已转换的 GIA，提供时核对前后顺序和遮罩开关')
    check.add_argument('--repair-from', help='参考已验证的对应控件，只另存可唯一匹配的异常图片')
    check.add_argument('--out', help='与 --repair-from 一起使用，指定新目录')
    exchange = sub.add_parser('ui-convert', help='转换多组图文、动画和两端控件模板')
    exchange.add_argument('source')
    exchange.add_argument('--to', choices=tuple(FORMATS.values()), required=True)
    exchange.add_argument('--out', required=True)
    exchange.add_argument('--drop-mask', action='store_true', help='明确允许转为服务端模板时舍弃遮罩')
    group = sub.add_parser('ui-gia', help='把图片或图形写成界面素材组 GIA')
    group.add_argument('source', help='PNG 等图片，或图形 JSON')
    group.add_argument('--size', nargs=2, type=float, metavar=('宽', '高'), help='素材组的大小，不写时用图片的大小')
    group.add_argument('--shapes', type=int, help='图片最多拆成多少个图元，默认 120')
    group.add_argument('--out', required=True)
    group.add_argument('--name')
    group.add_argument('--mode', choices=MODES, default='beyond')
    convert = sub.add_parser('gia-mode', help='在经典模式和超限模式之间转换 GIA')
    convert.add_argument('source')
    convert.add_argument('--to', dest='mode', choices=MODES, required=True)
    convert.add_argument('--out', required=True)
    args = parser.parse_args(argv)
    if args.op == 'ui-check':
        from miliastra.native.ui_convert import diagnose, repair_copy
        if args.repair_from or args.out:
            if not (args.repair_from and args.out) or args.to or args.after:
                parser.error('--repair-from 和 --out 必须配对，不能与 --to 或 --after 混用')
            result = repair_copy(args.source, args.repair_from, args.out)
        else:
            raw = Path(args.source).read_bytes()
            result = preflight(raw, args.to, Path(args.after).read_bytes() if args.after else None)
            result['conversion_issues'] = diagnose(raw, result['target'] if args.to or args.after else None)
            if result['conversion_issues'] and (args.to or args.after):
                result['status'] = 'failed'
    elif args.op == 'ui-convert':
        from miliastra.native.ui_convert import run
        result = run(args.source, args.out, args.to, args.drop_mask)
    elif args.op == 'ui-gia':
        result = run_image_group(args.source, args.out, args.name, args.mode, size=args.size, shapes=args.shapes)
    else:
        result = run_convert(args.source, args.out, args.mode)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 2 if result.get('status') == 'failed' else 0
