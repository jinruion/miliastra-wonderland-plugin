"""Read-only preflight for a single exported UI group. Format changes are distinct from mode changes."""
from level_authoring import stream
from level_inventory import container, fields, unique, vals
from miliastra.native.ui_gia import gia_mode

FORMATS = {61: 'asset-group', 21: 'server-control', 70: 'client-control'}


def number(record, key):
    return unique(fields(record), key, 0)


def message(record, key):
    return unique(fields(record), key, default=b'')


def control(record):
    obj = message(message(record, 19), 1)
    ident = number(obj, 501)
    if not ident or ident != number(message(record, 1), 4):
        raise ValueError('控件编号与外层引用不一致')
    ids = []
    for n, w, v, _ in fields(obj):
        if n == 503:
            if w not in (0, 2):
                raise ValueError('子控件编号列表格式不支持')
            ids.extend([v] if w == 0 else stream(v))
    metadata = [r for r in vals(fields(obj), 502) if number(r, 501) == 6]
    if len(metadata) > 1:
        raise ValueError('控件格式声明重复')
    meta = number(metadata[0], 502) if metadata else None
    if metadata and (detail := message(metadata[0], 503)):
        if number(detail, 502) != meta or number(message(detail, 504), 4) != ident:
            raise ValueError('控件格式或内部编号引用不一致')
    components = {}
    for item in vals(fields(obj), 505):
        kind = number(item, 502)
        if kind in components:
            raise ValueError(f'控件 {ident} 的组件 {kind} 重复')
        components[kind] = item
    mask = False
    for kind, payload, switch in ((56, 47, 4), (97, 85, 501)):
        if kind not in components:
            continue
        data = message(message(components[kind], 503), payload)
        if not data or number(data, switch) not in (None, 0, 1):
            raise ValueError(f'控件 {ident} 的遮罩字段无法识别')
        mask |= number(data, switch) == 1
    title = message(message(components.get(15, b''), 12), 501).decode('utf-8')
    return dict(id=ident, parent=number(obj, 504), children=ids, metadata=meta,
                mask=mask, transform=12 in components, name=title)


def inspect(data):
    header, entries = container(data)
    if header[1:4] != (1, 806, 3):
        raise ValueError('需要界面 GIA')
    root = unique(entries, 1)
    source = FORMATS.get(number(root or b'', 5))
    if not source:
        raise ValueError('仅支持单个界面素材组、服务端或客户端控件模板')
    parent = control(root)
    required = {'server-control': 13, 'asset-group': 55}.get(source)
    if required and parent['metadata'] != required:
        raise ValueError('根控件格式与导出类别不一致')
    children = [control(c) for c in vals(entries, 2)]
    ids = [c['id'] for c in children]
    if len(set(ids + [parent['id']])) != len(ids) + 1:
        raise ValueError('重复控件编号')
    declarations = [number(locator, 4) for locator in vals(fields(root), 2)]
    if declarations != parent['children'] or sorted(ids) != sorted(parent['children']):
        raise ValueError('控件引用缺失或层级顺序不一致')
    if any(c['parent'] != parent['id'] or c['children'] or c['mask'] for c in children):
        raise ValueError('子控件包含无效父引用、嵌套层级或嵌套遮罩')
    by_id = {c['id']: c['name'] for c in children}
    return dict(format=source, mode=gia_mode(data), mask=parent['mask'], parent_transform=parent['transform'],
                children=parent['children'], names=[by_id[i] for i in parent['children']])


def preflight(data, target=None, after=None):
    """Check what is preserved, and flag ambiguous order instead of asserting equivalence."""
    source = inspect(data)
    actual = inspect(after) if after is not None else None
    target = target or (actual or source)['format']
    if target not in FORMATS.values():
        raise ValueError('未知的目标格式')
    issues = []
    crossing = (source['format'] == 'client-control') != (target == 'client-control')
    if source['mask'] and target == 'server-control':
        issues.append('mask_loss')
    if actual:
        if actual['format'] != target:
            issues.append('wrong_format')
        if actual['mode'] != source['mode']:
            issues.append('mode_changed')
        if actual['mask'] != source['mask']:
            issues.append('mask_changed')
        names = source['names'][::-1] if crossing else source['names']
        if len(set(names)) != len(names) or not all(names):
            if actual['children'] != (source['children'][::-1] if crossing else source['children']):
                issues.append('ambiguous_child_identity')
        if names != actual['names']:
            issues.append('child_order_or_name_changed')
    return dict(status='failed' if issues else 'passed', scope='ui_links_order_and_mask_switch',
                source=source, target=target, compared=actual is not None, issues=issues,
                reverse_children=crossing, flatten_parent=source['parent_transform'] and target == 'server-control',
                editor_tested=False, host_tested=False)
