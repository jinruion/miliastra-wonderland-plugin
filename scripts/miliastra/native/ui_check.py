"""Read-only preflight for exported UI groups. Format changes are distinct from mode changes."""
from level_authoring import msg, pack, stream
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


def split_groups(data):
    """Partition by declared child links, rejecting shared records and dangling references."""
    header, rows = container(data)
    if header[1:4] != (1, 806, 3) or any(n in (1, 2) and w != 2 for n, w, _, _ in rows):
        raise ValueError('需要界面 GIA 控件记录')
    roots = vals(rows, 1)
    if len(roots) <= 1:
        return [data]
    if len({number(root, 5) for root in roots}) != 1:
        raise ValueError('同一文件含不同格式的根控件')
    parents = [control(row) for row in roots]
    children = {control(row)['id']: row for row in vals(rows, 2)}
    if len({p['id'] for p in parents} | children.keys()) != len(roots) + len(vals(rows, 2)):
        raise ValueError('重复控件编号')
    mode = b''.join(raw for n, _, _, raw in rows if n == 4)
    parts = []
    for root, parent in zip(roots, parents):
        content = [msg(1, root)]
        for child in parent['children']:
            if child not in children:
                raise ValueError('跨组共用或缺失的子控件')
            content.append(msg(2, children.pop(child)))
        parts.append(pack(b''.join(content) + mode, header[1:4]))
    if children:
        raise ValueError('存在未归属的子控件')
    return parts


def inspect(data):
    header, entries = container(data)
    if header[1:4] != (1, 806, 3):
        raise ValueError('需要界面 GIA')
    parts = split_groups(data)
    if len(parts) > 1:
        groups = [inspect(p) for p in parts]
        return dict(format=groups[0]['format'], mode=gia_mode(data), groups=groups,
                    mask=any(g['mask'] for g in groups),
                    parent_transform=any(g['parent_transform'] for g in groups),
                    children=[i for g in groups for i in g['children']],
                    names=[name for g in groups for name in g['names']])
    root = unique(entries, 1)
    source = FORMATS.get(number(root or b'', 5))
    if not source:
        raise ValueError('仅支持界面素材组、服务端或客户端控件模板')
    parent = control(root)
    required = {'server-control': 13, 'asset-group': 55}.get(source)
    standalone = not parent['children'] and source != 'asset-group' and parent['metadata'] is None
    if parent['parent'] or (required and not standalone and parent['metadata'] != required):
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
                id=parent['id'], name=parent['name'], standalone=standalone,
                children=parent['children'], names=[by_id[i] for i in parent['children']])


def check_display(report, data, client):
    """Read actual animation references and client text independently of the structural checks."""
    from media_review import animation_references
    from miliastra.client.ui_tree import outlined_records

    objects = (message(message(row, 19), 1) for n, _, row, _ in container(data)[1] if n in (1, 2))
    records = [(number(obj, 501), obj) for obj in objects]
    animations = animation_references(records, client)
    if animations:
        report['animation_references'] = animations
    if not client:
        return report
    outline = outlined_records(records)
    report.update(structure_status=report['status'], text_outline=outline)
    if outline['status'] == 'failed':
        report['issues'].append('text_outline.length')
        report['status'] = 'failed'
    return report


def preflight(data, target=None, after=None):
    report = check_links(data, target, after)
    current = after if after is not None else data
    client = FORMATS.get(number(vals(container(current)[1], 1)[0], 5)) == 'client-control'
    return check_display(report, current, client)


def check_links(data, target=None, after=None):
    """Check what is preserved, and flag ambiguous order instead of asserting equivalence."""
    source = inspect(data)
    actual = inspect(after) if after is not None else None
    target = target or (actual or source)['format']
    if target not in FORMATS.values():
        raise ValueError('未知的目标格式')
    issues = []
    if 'groups' in source or (actual and 'groups' in actual):
        src = split_groups(data)
        dst = split_groups(after) if actual else [None] * len(src)
        if len(src) != len(dst):
            issues.append('root_count_changed')
        if actual and [g['id'] for g in source.get('groups', [source])] != [
                g['id'] for g in actual.get('groups', [actual])]:
            issues.append('root_order_changed')
        reports = [check_links(a, target, b) for a, b in zip(src, dst)]
        issues.extend(issue for r in reports for issue in r['issues'] if issue not in issues)
        return dict(status='failed' if issues else 'passed', scope='ui_group_links_order_and_masks',
                    source=source, target=target, compared=actual is not None, issues=issues,
                    reverse_children=reports[0]['reverse_children'],
                    flatten_parent=any(r['flatten_parent'] for r in reports), editor_tested=False, host_tested=False)
    crossing = (source['format'] == 'client-control') != (target == 'client-control')
    if source['mask'] and target == 'server-control':
        issues.append('mask_loss')
    if source['standalone'] and target == 'asset-group':
        issues.append('missing_group_parent')
    if actual:
        if source['standalone'] and (actual['id'], actual['name']) != (source['id'], source['name']):
            issues.append('root_identity_changed')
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
