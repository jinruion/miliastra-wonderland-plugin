"""Conservative flat UI exchange. Preserve original locators, metadata, device transforms and file mode."""
import math
import struct
from pathlib import Path

from authoring_io import finish, output_directory, sha
from level_authoring import component, control, flt, integer, locator, msg, pack, vi
from level_inventory import container, fields, unique, vals
from miliastra.native import pictures
from miliastra.native.scene_edits import patch_fields
from miliastra.native.ui_check import FORMATS, inspect, message, number, preflight, split_groups

CLIENT = 'client-control'
ASSET = 'asset-group'
SERVER = 'server-control'
TEXT = {503: 508, 504: 509, 505: 510, 506: 502, 507: 513, 510: 504, 511: 505, 515: 507}
SHAPES = {1: 'rectangle', 2: 'ellipse'}


def _check(ok, reason):
    if not ok:
        raise ValueError('UI 转换：' + reason)


def _known(record, numeric=(), nested=(), floats=(), repeated=()):
    seen = set()
    for n, w, _, _ in fields(record):
        _check(n in {0: numeric, 2: nested, 5: floats}.get(w, ()), f'尚未验证的字段 {n}/{w}')
        _check(n in repeated or n not in seen, f'字段 {n} 重复')
        seen.add(n)


def _components(obj):
    return {number(item, 502): item for item in vals(fields(obj), 505)}


def _payload(comp, tag):
    return message(message(comp, 503), tag)


def _inside(comp, tag, data):
    body = patch_fields(message(comp, 503), {tag: (2, data)})
    return patch_fields(comp, {503: (2, body)})


def _check_wrapper(actual, standard, tag):
    # An unknown sibling of a mapped payload could carry an effect, binding or event.
    _check(_inside(actual, tag, b'') == _inside(standard, tag, b''), '组件含有未验证的附加设置')


def _vec(data, tags=(501, 502)):
    _known(data, floats=tags)
    values = [struct.unpack('<f', unique(fields(data), t, 5, bytes(4)))[0] for t in tags]
    _check(all(math.isfinite(v) for v in values), '非有限坐标')
    return values


def _frame(comp, preset, delta=(0, 0), *, parent=False):
    body = _payload(comp, 13)
    rect = message(body, 12)
    _known(rect, (502, 504), (501,), repeated=(501,))
    _check(number(rect, 504) == 1, '非默认设备布局模式')
    states, encoded = {}, []
    for state in vals(fields(rect), 501):
        _known(state, (501,), (502,))
        slot = number(state, 501) or 0
        _check(slot not in states, '设备状态重复')
        b = message(state, 502)
        _known(b, nested=(501, 502, 503, 504, 505, 506, 508))
        for n in (502, 503, 506):
            _check(_vec(message(b, n)) == [.5, .5], '仅支持居中锚点与枢轴')
        scale, rot = [_vec(message(b, n), (1, 2, 3)) for n in (501, 508)]
        _check(not parent or (scale == [1]*3 and rot == [0]*3), '父控件包含旋转或缩放')
        pos, size = [_vec(message(b, n)) for n in (504, 505)]
        _check(min(size) > 0, '控件尺寸无效')
        states[slot] = (pos, size, scale, rot)
        shift = delta[slot] if isinstance(delta, dict) else delta
        if any(shift):
            xy = b''.join(flt(i, v+d) for i, (v, d) in enumerate(zip(pos, shift), 501) if v+d)
            b = patch_fields(b, {504: (2, xy)})
            state = patch_fields(state, {502: (2, b)})
        encoded.append(msg(501, state))
    _check(set(states) == set(range(4)), '需要四种设备的布局')
    rect = b''.join(encoded) + integer(502, preset) + integer(504, 1)
    return _inside(comp, 13, patch_fields(body, {12: (2, rect)})), states


def _text(data, client):
    # Use server field numbers as the canonical representation for comparison.
    if client:
        _known(data, (501, 502, 503, 504, 505, 507, 508, 509, 512, 513), (510,))
        _check(number(data, 503) == 12, '不支持自定义字体')
        size = number(data, 512 if number(data, 502) else 501)
    else:
        _known(data, (502, 503, 504, 506, 507, 510, 511, 512, 515), (505,))
        _check(number(data, 512) in (None, 260326), '不支持自定义文本设置')
        size = number(data, 502)
    result = {502: size or 20}
    for server_key, client_key in TEXT.items():
        tag = client_key if client else server_key
        if server_key == 505:
            contents = message(data, tag)
            _known(contents, nested=(501,))
            message(contents, 501).decode()
            result[server_key] = contents
        else:
            value = number(data, tag)
            if value is not None or server_key in (503, 504, 506, 507):
                result[server_key] = value if value is not None else (20 if server_key == 507 else 0)
    return result


def _text_bytes(row, client):
    size = row[502]
    if client:
        values = {TEXT[tag]: v for tag, v in row.items() if tag != 502}
        values.update({501: 20 if row[506] else size, 503: 12, 512: size})
    else:
        values = {**row, 512: 260326}
    return b''.join((msg if isinstance(v, bytes) else integer)(k, v) for k, v in sorted(values.items()))


def _image(data, client):
    if client:
        _known(data, (502, 503, 504))
        ref, argb, stretch = [number(data, n) for n in (503, 502, 504)]
    else:
        _known(data, (2, 4, 5), (3, 6, 10))
        _check(message(data, 3) in (b'', integer(501, pictures.NONE))
               and not message(data, 6) and not message(data, 10), '图片存在附加引用或效果')
        ref, argb, stretch = [number(data, n) for n in (2, 4, 5)]
    _check(ref and argb is not None and argb <= 0xffffffff and stretch in (None, 0, 1), '图片字段无效')
    return ref, argb, stretch or 0


def _image_bytes(row, client):
    ref, argb, stretch = row
    if client:
        return integer(502, argb) + integer(503, ref) + (integer(504, 1) if stretch else b'')
    return (integer(2, ref) + msg(3, integer(501, pictures.NONE)) + integer(4, argb)
            + (integer(5, 1) if stretch else b'') + msg(6) + msg(10))


def _client_parts(ident, name, kind, frame, value, mask=False):
    pieces = _components(control(ident, name, kind))
    pieces[12] = frame
    if kind == 'image':
        pieces[96] = _inside(pieces[96], 84, _image_bytes(value, True))
        if mask:
            pieces[97] = _inside(pieces[97], 85, integer(501, 1) + _payload(pieces[97], 85))
    else:
        pieces[84] = _inside(pieces[84], 75, _text_bytes(value, True))
    return b''.join(msg(505, v) for v in pieces.values())


# (client, fullscreen) -> component property, type, base tag, value property, value tag, asset field.
ANIMATION = {(False, False): (22, 39, 32, 23, 32, 502), (False, True): (39, 57, 48, 41, 49, 501),
             (True, False): (75, 98, 85, 77, 86, 501), (True, True): (76, 99, 86, 78, 87, 501)}


def _animation_payload(ident, client, full, value):
    prop, kind, base, ref, tag, key = ANIMATION[client, full]
    asset, playback = value
    data = integer(key, asset) if asset is not None else b''
    if playback is not None:
        data += integer(key+1, playback)
    return component(ident, prop, kind, base, b'', ref, tag, data)


def _fullscreen(ident, client):
    if not client:
        return component(ident, 1, 11, 11, msg(11)+integer(501, 1), 4, 13,
                         msg(11, integer(501, 1))+integer(501, 1))
    # Four stretched layouts with no margins or fixed dimensions.
    body = (msg(501, flt(1, 1)+flt(2, 1)+flt(3, 1)) + msg(502) + msg(503, flt(501, 1)+flt(502, 1))
            + msg(504) + msg(505) + msg(506, flt(501, .5)+flt(502, .5)) + msg(508))
    states = b''.join(msg(501, (integer(501, n) if n else b'') + msg(502, body)) for n in range(4))
    rect = states + integer(502, 30) + integer(504, 1)
    return component(ident, 1, 12, 11, msg(12)+integer(501, 2), 4, 13, msg(12, rect)+integer(501, 2))


def _animation(ident, name, pieces, client, to_client, full, delta):
    _, kind, _, _, tag, key = ANIMATION[client, full]
    data = _payload(pieces[kind], tag)
    _known(data, (key,) if full else (key, key+1))
    value = number(data, key), number(data, key+1)
    _check(pieces[kind] == _animation_payload(ident, client, full, value), '动画包含未验证的设置')
    if full:
        _check(pieces[12 if client else 11] == _fullscreen(ident, client), '非标准全屏动画布局')
        frame, states = _fullscreen(ident, to_client), {}
    else:
        frame, states = _frame(pieces[12], 29 if to_client else 10, delta)
    payload = _animation_payload(ident, to_client, full, value)
    result = pictures.titled(name)
    if to_client:
        defaults = _components(control(ident, name, 'image'))
        result += b''.join(msg(505, p) for p in (defaults[86], frame, defaults[83], payload, defaults[90]))
    else:
        result += pictures.shown(ident) + msg(505, frame) + msg(505, payload)
    return result, value, states


def _read(record, client, root=False, standalone=False):
    _known(record, (5,), (1, 2, 3, 19), repeated=(2,))
    _known(message(record, 19), nested=(1,))
    obj = message(message(record, 19), 1)
    _known(obj, (501, 503, 504), (502, 503, 505), repeated=(502, 503, 505))
    ident = number(obj, 501)
    _check(not number(obj, 504) if root else number(record, 5) == 15 and not vals(fields(record), 2),
           '不支持额外父级或子级')
    loc = message(record, 1)
    _known(loc, (1, 2, 3, 4, 5))
    _check([number(loc, n) or 0 for n in range(1, 6)] == [0, 1, 8, ident, 0], '未验证的控件定位方式')
    pieces = _components(obj)
    name = message(message(pieces.get(15, b''), 12), 501).decode()
    _check((root and 15 not in pieces) or
           (15 in pieces and pictures.titled(name) == msg(505, pieces[15])), '非标准控件名')
    if root and 15 not in pieces:
        name = message(record, 3).decode()
    kind = 'text' if (84 if client else 25) in pieces else 'image'
    full = (99 if client else 57) in pieces
    if full or (98 if client else 39) in pieces:
        _check(not root or standalone, '动画不能作为父容器')
        tag = ANIMATION[client, full][1]
        if client:
            _check(set(pieces) == {15, 86, 12, 83, tag, 90}, '动画包含附加组件')
            defaults = _components(control(ident, name, 'image'))
            _check(all(pieces[t] == defaults[t] for t in (86, 83, 90)), '动画包含脚本、事件或显隐设置')
        else:
            _check(set(pieces) == {15, 23, 11 if full else 12, tag} and msg(505, pieces[23]) == pictures.shown(ident),
                   '动画包含附加组件或非默认显隐设置')
        return obj, ident, name, pieces, 'fullscreen' if full else 'animation'
    if client:
        if root and 91 in pieces:
            kind = 'container'
        defaults = _components(control(ident, name, kind))
        _check(pieces.keys() == defaults.keys(), '仅支持静态图文和透明图片父级')
        for tag in (83, 86, 90):
            _check(pieces[tag] == defaults[tag], f'组件 {tag} 包含脚本、事件或显隐设置')
        if 91 in pieces:
            _check(pieces[91] == defaults[91], '容器存在额外布局设置')
        if 97 in pieces:
            _check_wrapper(pieces[97], defaults[97], 85)
            effects = patch_fields(_payload(pieces[97], 85), {501: (0, None)})
            _check(effects == _payload(defaults[97], 85), '存在图片特效')
        if 96 in pieces:
            _check_wrapper(pieces[96], defaults[96], 84)
        if 84 in pieces:
            _check_wrapper(pieces[84], defaults[84], 75)
    else:
        if 23 in pieces:
            _check(msg(505, pieces[23]) == pictures.shown(ident), '非默认显隐设置')
        if root:
            _check(set(pieces) <= {12, 15, 23, 56}, '不支持服务端父级的附加组件')
            if 56 in pieces:
                _check_wrapper(pieces[56], component(ident, 38, 56, 46, b'', 40, 47, b''), 47)
        else:
            _check(set(pieces) == {15, 23, 12, 25 if kind == 'text' else 38}, '仅支持静态图片和文本')
            if kind == 'text':
                _check_wrapper(pieces[25], component(ident, 9, 25, 19, b'', 10, 19, b''), 19)
            else:
                _check_wrapper(pieces[38], component(ident, 21, 38, 31, b'', 22, 31, b''), 31)
    return obj, ident, name, pieces, kind


def _mask(pieces, client, enabled):
    offsets = {i: [0, 0] for i in range(4)}
    if 12 in pieces:
        _, states = _frame(pieces[12], 23, parent=True)
        offsets = {i: v[0] for i, v in states.items()}
        _check(not enabled or all(v[:2] == states[0][:2] for v in states.values()), '各设备的遮罩位置或尺寸不同')
    if client and 91 in pieces:
        _check(not enabled, '容器不支持遮罩')
        return offsets, None
    if client:
        _check(96 in pieces, '需要透明图片父级')
        ref, color, stretch = _image(_payload(pieces[96], 84), True)
        _check(ref in (100001, 100002) and color >> 24 == 0 and not stretch, '父级图片并非透明遮罩')
        center, size = states[0][:2]
        return offsets, dict(center=center, size=size, shape=SHAPES[ref-100000]) if enabled else None
    if not enabled:
        return offsets, None
    win = _payload(pieces[56], 47)
    _known(win, (3, 4), (1, 2))
    shape = number(win, 3)
    center, size = _vec(message(win, 1)), _vec(message(win, 2))
    _check(shape in SHAPES and min(size) > 0, '不支持的遮罩形状或尺寸')
    center = [struct.unpack('<f', struct.pack('<f', x+d))[0] for x, d in zip(center, offsets[0])]
    return offsets, dict(center=center, size=size, shape=SHAPES[shape])

def _record(record, obj, components, target=None, ids=()):
    ident = number(obj, 501)
    keep = []
    for n, w, v, raw in fields(obj):
        if n == 502:
            slot = number(v, 501)
            _check(slot in (1, 2, 4, 6), '控件包含额外的模板引用')
            if slot == 6:
                _check(target, '子控件附带导出类别')
                continue
        if n not in (503, 505):
            keep.append(raw)
    if target in (ASSET, SERVER):
        asset = target == ASSET
        prop, kind, tag = (39, 55, 46) if asset else (6, 13, 15)
        detail = msg(tag) + integer(501, prop) + integer(502, kind) + integer(503, 1) + msg(504, locator(ident))
        prefix = msg(16, msg(11) + integer(501, 1)) if asset else b''
        keep.append(msg(502, prefix + integer(501, 6) + integer(502, kind) + msg(503, detail)))
    if target:
        keep.append(msg(503, b''.join(vi(i) for i in ids)))
        locs = {number(v, 4): v for v in vals(fields(record), 2)}
        record = b''.join(raw for n, _, _, raw in fields(record) if n != 2)
        record = patch_fields(record, {5: (0, next(k for k, v in FORMATS.items() if v == target))})
        record += b''.join(msg(2, locs[i]) for i in ids)
    return patch_fields(record, {19: (2, msg(1, b''.join(keep) + components))})


def _parent(ident, name, target, ids, mask, size):
    if target == SERVER:
        return pictures.titled(name) + pictures.shown(ident)
    if target == ASSET:
        obj = pictures.group(ident, name, size, ids, mask=mask, extra=b'')
        return b''.join(raw for n, _, _, raw in fields(obj) if n == 505)
    center = mask['center'] if mask else [0, 0]
    ref = pictures.SHAPES[mask['shape']] if mask else 100001
    frame = message(pictures.frame(ident, center, size, 0, 23), 505)
    return _client_parts(ident, name, 'image', frame, (ref, 0xffffff, 0), bool(mask))


def _child(record, client, to_client, delta, *, standalone=False, asset=False):
    obj, ident, name, pieces, kind = _read(record, client, standalone, standalone)
    if kind in ('animation', 'fullscreen'):
        _check(not (asset and kind == 'fullscreen'), '全屏动画不能无损转为素材组')
        components, value, states = _animation(ident, name, pieces, client, to_client, kind == 'fullscreen', delta)
        return _record(record, obj, components), (ident, name, kind, value), states
    _check(not standalone, '仅支持独立动画模板')
    is_text = kind == 'text'
    if is_text:
        value = _text(_payload(pieces[84], 75) if client else _payload(pieces[25], 19), client)
        preset = 31 if to_client else 3
    else:
        value = _image(_payload(pieces[96], 84) if client else _payload(pieces[38], 31), client)
        preset = 23 if to_client else 9
    frame, states = _frame(pieces[12], preset, delta)
    if to_client:
        components = _client_parts(ident, name, kind, frame, value)
    else:
        payload = (component(ident, 9, 25, 19, b'', 10, 19, _text_bytes(value, False)) if is_text else
                   component(ident, 21, 38, 31, b'', 22, 31, _image_bytes(value, False)))
        components = pictures.titled(name) + pictures.shown(ident) + msg(505, frame) + msg(505, payload)
    return _record(record, obj, components), (ident, name, kind, value), states


def convert(data, target, *, drop_mask=False):
    groups = split_groups(data)
    if len(groups) == 1:
        return _single(data, target, drop_mask=drop_mask)
    source = inspect(data)
    _check(not drop_mask or (source['mask'] and target == SERVER), '当前转换无需 --drop-mask')
    if source['format'] == target:
        return data, preflight(data, target, data)
    converted = [_single(part, target, drop_mask=drop_mask and info['mask'])
                 for part, info in zip(groups, source['groups'])]
    header, rows = container(data)
    # Preserve file-level metadata exactly once, even if interleaved with root records.
    roots, children = [], []
    for part, _ in converted:
        for n, _, _, raw in container(part)[1]:
            if n in (1, 2):
                (roots if n == 1 else children).append(raw)
    stream = {1: iter(roots), 2: iter(children)}
    after = pack(b''.join(next(stream[n]) if n in stream else raw for n, _, _, raw in rows), header[1:4])
    report = preflight(data, target, after)
    _check(set(report['issues']) == ({'mask_loss', 'mask_changed'} if drop_mask else set()), '多组回读不符')
    report.update(status='passed', verified_groups=len(groups), dropped_mask=drop_mask, verified_platforms=4,
                  verified_controls=sum(r.get('verified_controls', 0) for _, r in converted))
    return after, report


def _single(data, target, *, drop_mask=False):
    source = inspect(data)
    _check(target in FORMATS.values(), '目标类别无效')
    dropping = source['mask'] and target == SERVER
    _check(not dropping or drop_mask, '服务端模板不支持遮罩，确认舍弃时显式指定 --drop-mask')
    _check(not drop_mask or dropping, '当前转换无需 --drop-mask')
    if source['format'] == target:
        return data, preflight(data, target, data)
    header, entries = container(data)
    root = unique(entries, 1)
    client, to_client = source['format'] == CLIENT, target == CLIENT
    if source['standalone']:
        _check(target != ASSET, '独立控件没有素材组父级')
        child, value, states = _child(root, client, to_client, (0, 0), standalone=True)
        child = patch_fields(child, {5: (0, 70 if to_client else 21)})
        after = pack(b''.join(msg(1, child) if n == 1 else raw for n, _, _, raw in entries), header[1:4])
        report = preflight(data, target, after)
        _, actual, frames = _child(unique(container(after)[1], 1), to_client, client, (0, 0), standalone=True)
        _check(not report['issues'] and (value, states) == (actual, frames), '独立动画回读不符')
        report.update(verified_controls=1, verified_platforms=4, dropped_mask=False)
        return after, report
    obj, ident, name, pieces, _ = _read(root, client, True)
    offset, mask = _mask(pieces, client, source['mask'])
    child_ids = source['children'][::-1] if client != to_client else source['children']
    _check(0 < len(child_ids) <= pictures.MOST, '需要有子控件的单层素材组')
    dst = mask['center'] if to_client and mask else (0, 0)
    delta = {i: [a-b for a, b in zip(v, dst)] for i, v in offset.items()}
    expected, rewritten = {}, {}
    extent = [1, 1]
    for row in vals(entries, 2):
        output, value, frames = _child(row, client, to_client, delta, asset=target == ASSET)
        expected[value[0]] = (value, frames)
        rewritten[value[0]] = output
        for slot, (pos, size, scale, rot) in frames.items():
            diameter = math.hypot(size[0]*scale[0], size[1]*scale[1])
            extent = [max(e, abs(v+d)*2+diameter) for e, v, d in zip(extent, pos, delta[slot])]
    parent = _parent(ident, name, target, child_ids, mask, mask['size'] if mask else extent)
    result = msg(1, _record(root, obj, parent, target, child_ids))
    result += b''.join(msg(2, rewritten[i]) for i in child_ids)
    result += b''.join(raw for n, _, _, raw in entries if n not in (1, 2))
    after = pack(result, header[1:4])
    report = preflight(data, target, after)
    _check(set(report['issues']) == ({'mask_loss', 'mask_changed'} if dropping else set()), '层级或遮罩检查不通过')
    _, check = container(after)
    _, gid, title, parent_parts, _ = _read(unique(check, 1), to_client, True)
    actual_offset, actual_mask = _mask(parent_parts, to_client, bool(mask) and not dropping)
    _check((ident, name) == (gid, title) and actual_mask == (None if dropping else mask), '父级回读不符')
    _check(inspect(after)['children'] == child_ids, '子控件顺序不符')
    for row in vals(check, 2):
        _, value, frames = _child(row, to_client, client, (0, 0))
        old, previous = expected[value[0]]
        _check(value == old, '控件内容回读不符')
        for key, (pos, *other) in frames.items():
            prev, *rest = previous[key]
            _check(other == rest and all(math.isclose(x+a, y+b, abs_tol=.0001, rel_tol=1e-7)
                   for x, a, y, b in zip(prev, offset[key], pos, actual_offset[key])), '设备布局回读不符')
    report.update(status='passed', scope='flat_ui_readback', dropped_mask=bool(dropping),
                  flatten_parent=source['parent_transform'] and not to_client,
                  verified_platforms=4, verified_controls=len(expected),
                  parent_offset_delta={str(k): v for k, v in delta.items()})
    return after, report


def _legacy_image(raw):
    return (sorted((k, w) for k, w, _, _ in fields(raw)) == [(501, 0), (502, 0), (503, 0)]
            and number(raw, 501) == 1)


def diagnose(data, target=None):
    """Collect all incompatible controls, even if the first failed conversion would stop early."""
    issues = []
    for group in split_groups(data):
        info = inspect(group)
        client = info['format'] == CLIENT
        dest = target or (ASSET if client else CLIENT)
        if dest == info['format']:
            continue
        for n, _, record, _ in container(group)[1]:
            if n not in (1, 2):
                continue
            obj = message(message(record, 19), 1)
            pieces = _components(obj)
            try:
                if n == 1 and not info['standalone']:
                    _read(record, client, True)
                    _mask(pieces, client, info['mask'])
                else:
                    _child(record, client, dest == CLIENT, (0, 0), standalone=n == 1, asset=dest == ASSET)
            except ValueError as err:
                name = message(message(pieces.get(15, b''), 12), 501).decode()
                row = dict(root=info['id'], control=number(obj, 501), name=name or info['name'],
                           components=sorted(pieces), reason=str(err))
                if client and 96 in pieces and _legacy_image(_payload(pieces[96], 84)):
                    row.update(component=96, field=501, repair='reference_image_required')
                issues.append(row)
    return issues


def _rewrite_image(record, image):
    obj = message(message(record, 19), 1)
    body = b''.join(msg(505, _inside(v, 84, image)) if n == 505 and number(v, 502) == 96 else raw
                    for n, _, v, raw in fields(obj))
    inner = patch_fields(message(record, 19), {1: (2, body)})
    return patch_fields(record, {19: (2, inner)})


def repair_images(data, reference):
    """Restore client image payloads from a verified counterpart. Do not interpret field 501."""
    _check(inspect(data)['format'] == CLIENT, '仅支持修复客户端图片')
    if inspect(reference)['format'] != CLIENT:
        reference, _ = convert(reference, CLIENT)
    convert(reference, ASSET)  # validate every reference control, including masks and device layouts
    candidates = {}

    def key(pieces, body):
        name = message(message(pieces[15], 12), 501).decode()
        return name, number(body, 503), number(body, 502)

    for row in vals(container(reference)[1], 2):
        pieces = _components(message(message(row, 19), 1))
        if 96 in pieces:
            raw = _payload(pieces[96], 84)
            _image(raw, True)
            candidates.setdefault(key(pieces, raw), set()).add(raw)
    header, rows = container(data)
    changed, output = [], []
    for n, _, record, raw in rows:
        if n == 2:
            obj = message(message(record, 19), 1)
            pieces = _components(obj)
            if 96 in pieces and _legacy_image(image := _payload(pieces[96], 84)):
                _read(record, True)
                k = key(pieces, image)
                matches = candidates.get(k, set())
                _check(k[0] and len(matches) == 1, f'控件 {number(obj, 501)} 缺少同名、同资源和同色的唯一参考值')
                raw = msg(2, _rewrite_image(record, next(iter(matches))))
                changed.append(number(obj, 501))
        output.append(raw)
    _check(changed, '没有可按参考修复的图片')
    result = pack(b''.join(output), header[1:4])
    _check(inspect(result) == inspect(data), '修复改变了原有引用、层级或遮罩')
    convert(result, ASSET)
    return result, changed


def repair_copy(source, reference, out):
    path, example = Path(source).resolve(), Path(reference).resolve()
    raw, ref = path.read_bytes(), example.read_bytes()
    result, changes = repair_images(raw, ref)
    with output_directory(out) as stage:
        (stage / 'asset.gia').write_bytes(result)
        return finish(stage, {str(path): sha(raw), str(example): sha(ref)}, kind='ui-repair',
                      repaired_controls=changes, checks={'static': 'passed', 'editor': 'not_checked',
                                                         'host': 'not_checked'})


def run(source, out, target, drop_mask):
    path = Path(source).resolve()
    raw = path.read_bytes()
    result, report = convert(raw, target, drop_mask=drop_mask)
    with output_directory(out) as stage:
        (stage / 'asset.gia').write_bytes(result)
        return finish(stage, {str(path): sha(raw)}, kind='ui-convert', conversion=report,
                      checks={'static': 'passed', 'editor': 'not_checked', 'host': 'not_checked'})
