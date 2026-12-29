"""Bind offline edits to the exact level, template and decoration records shown in Studio."""
import json
import math
import struct
from pathlib import Path

from authoring_io import finish, output_directory, schema, sha, write_json
from level_authoring import msg, set_section
from level_inventory import container, fields, unique
from miliastra.native.core import get, replace_message
from miliastra.native.model_gia import HOST, appearance, apply_host_scale, collision, colour_record, comparable, normalize
from miliastra.native.scene import TRS, read_templates, typed_record
from miliastra.native.scene_edits import (decoration_links, describe_decoration, patch_fields, select_record,
                                           transform_edits)


def binding(data, elements, template_id):
    return {'schema': 1, 'base_sha256': sha(data), 'template_id': template_id,
            'ids': [{'template': e['record_id'], 'parts': [p['record_id'] for p in e['parts']]}
                    for e in elements]}


def _component(record, field, new, tag, keys):
    """Patch the known payload only. Leave other fields and components in wire order."""
    old = typed_record(record, field, get(new, 1, 0), strict=True)
    if old is None:
        raise ValueError('该记录缺少可修改的原生组件')
    origin = get(old, tag)
    if origin is None:
        raise ValueError('原生组件没有可修改的内容')
    if tag == 15 and (get(origin, 1, 0), get(origin, 2, 0)) not in ((1, 1), (None, None)):
        raise ValueError('无法无损修改非标准碰撞开关')
    if tag == 32 and get(origin, 6, 0) not in (6700, 6701):
        raise ValueError('无法无损修改未知染色模式')
    changes = {key: (5 if key in (4, 10, 11) else 0, None) for key in keys}
    for key, wire, value, _ in fields(get(new, tag)):
        changes[key] = (wire, struct.unpack('<f', value)[0] if wire == 5 else value)
    updated = patch_fields(old, {tag: (2, patch_fields(origin, changes))})
    return replace_message(record, field, old, updated)


def _collision(record, field, value):
    if type(value) is not bool:
        raise ValueError('碰撞必须是布尔值')
    return _component(record, field, collision(value), 15, (1, 2))


def _part(record, patch, owner):
    if get(record, 3, 0) != 1 or describe_decoration(record)['owner_id'] != owner:
        raise ValueError('零件与元件归属不一致')
    if any(key in patch for key in TRS):
        tr = typed_record(record, 5, 1, strict=True)
        changed = patch_fields(tr, {11: (2, transform_edits(get(tr, 11), patch))})
        record = replace_message(record, 5, tr, changed)
    if 'tint' in patch:
        schema(patch['tint'], ('color', 'opacity', 'blend'))
        new = appearance(colour_record(patch['tint'], '零件'))
        record = _component(record, 5, new, 32, (1, 3, 4, 5, 6))
    if 'surface' in patch:
        record = _finish(record, 5, patch['surface'])
    if 'solid' in patch:
        record = _collision(record, 5, patch['solid'])
    return record


def _anchors(record, items, links):
    from level_authoring import integer, text
    from level_inventory import vals
    from miliastra.native.components import put_record
    from miliastra.native.scene import encode_vector, vector

    if not isinstance(items, list) or not items:
        raise ValueError('挂接点列表无效')
    held = get(typed_record(record, 8, 21, strict=True) or b'', 32, default=b'')
    existing = vals(fields(held), 501)
    names = {get(p, 1, default=b'').decode('utf-8') for p in existing} | {'GI_RootNode'}
    last = max([1000, *(get(p, 501, 0, 0) for p in existing)])
    for point in items:
        schema(point, ('id', 'name', 'position_m'), ('id', 'name', 'position_m'))
        name = point['name']
        if (type(point['id']) is not int or point['id'] not in links or not isinstance(name, str)
                or not name.strip() or name.strip() != name or name in names or '\0' in name or len(name) > 60):
            raise ValueError('挂接点名称重复、无效或零件归属不符')
        offset = vector(point['position_m'], '挂接点')
        names.add(name)
        last += 1
        held += msg(501, text(1, name) + msg(2, encode_vector(offset)) + msg(3) + integer(501, last)
                    + text(502, name) + integer(504, 1))
    return put_record(record, 8, 21, held)


def _verify_anchors(data, ops):
    from level_inventory import vals
    from miliastra.native.scene import read_vector
    section = unique(container(data)[1], 4)
    for op in ops:
        if not op.get('anchors'):
            continue
        owner = select_record(section, 1, op['entity_id'], 'Element')
        payload = get(typed_record(owner, 8, 21, strict=True) or b'', 32, default=b'')
        points = vals(fields(payload), 501)
        for p in op['anchors']:
            hits = [r for r in points if get(r, 1) == p['name'].encode('utf-8')]
            if len(hits) != 1 or read_vector(get(hits[0], 2)) != p['position_m']:
                raise ValueError('挂接点回读不一致')


def _finish(record, field, finish):
    from level_authoring import integer
    from miliastra.native import surface
    new = integer(1, 22) + msg(32, surface.encode(surface.normalize(finish, host=field == 7)))
    return _component(record, field, new, 32, range(7, 15))


def edit_element_parts(data, op):
    """One pass over section 27 for a batch, with both directions of each link checked."""
    schema(op, ('op', 'entity_id', 'parts', 'host_solid', 'host_surface', 'anchors'), ('op', 'entity_id', 'parts'))
    root = container(data)[1]
    section = unique(root, 4)
    ident = op['entity_id']
    owner = select_record(section, 1, ident, 'Element')
    if get(owner, 2, 0) != HOST or not isinstance(op['parts'], list):
        raise ValueError('仅可编辑空模型元件的零件列表')
    links = set(decoration_links(owner, 4)[1])
    edits = {}
    for change in op['parts']:
        schema(change, ('id', *TRS, 'solid', 'tint', 'surface'), ('id',))
        key = change['id']
        if type(key) is not int or key not in links or key in edits or len(change) < 2:
            raise ValueError('零件无效、重复或不属于该元件')
        edits[key] = change
    new = owner
    if 'host_solid' in op:
        new = _collision(new, 7, op['host_solid'])
    if 'host_surface' in op:
        new = _finish(new, 7, op['host_surface'])
    if 'anchors' in op:
        new = _anchors(new, op['anchors'], links)
    if new != owner:
        data = set_section(data, 4, replace_message(section, 1, owner, new))
    if edits:
        rows, found = [], set()
        for field, wire, record, raw in fields(unique(root, 27)):
            key = get(record, 1, 0) if (field, wire) == (1, 2) else None
            if key in edits:
                if key in found:
                    raise ValueError('零件记录重复')
                found.add(key)
                raw = msg(1, _part(record, edits[key], ident))
            rows.append(raw)
        if found != edits.keys():
            raise ValueError('找不到要修改的零件')
        data = set_section(data, 27, b''.join(rows))
    return data, {'template_id': ident, 'parts': list(edits), 'host_changed': new != owner}


def _diff(before, after, bindings, templates):
    if len(before) != len(after):
        raise ValueError('元件数量变化')
    for a, b, ids in zip(before, after, bindings, strict=True):
        if any(a[k] != b[k] for k in ('key', 'name')) or len(a['parts']) != len(b['parts']):
            raise ValueError('不能增删、替换或重排元件与零件')
        op = dict(op='edit_element_parts', entity_id=ids['template'], parts=[])
        if a['host_solid'] != b['host_solid']:
            op['host_solid'] = b['host_solid']
        if a.get('host_surface') != b.get('host_surface'):
            op['host_surface'] = b.get('host_surface')
        for old, new, ident in zip(a['parts'], b['parts'], ids['parts'], strict=True):
            if any(old[k] != new[k] for k in ('name', 'template_id')):
                raise ValueError('不能替换或重排零件')
            delta = {k: new[k] for k in TRS if old[k] != new[k]}
            if delta:
                if ids['template'] not in templates:
                    raise ValueError('无法核实宿主缩放')
                scale = templates[ids['template']]['transform']['scale']
                if min(scale) <= 0:
                    raise ValueError('需要正缩放')
                if scale != [1, 1, 1]:
                    inverse = [1/v for v in scale]
                    local, = apply_host_scale([new], inverse, strict=True)
                    if 'position_m' in delta:
                        delta['position_m'] = local['position_m']
                    if 'rotation_deg' in delta or 'scale' in delta:
                        delta['scale'] = local['scale']
            if old.get('surface') != new.get('surface'):
                delta['surface'] = new.get('surface')
            if old['solid'] != new['solid']:
                delta['solid'] = new['solid']
            if old['colour'] != new['colour']:
                ink = new['colour']
                delta['tint'] = dict(color='#%06X' % ink['rgb'], opacity=ink['opacity'],
                                     blend=ink['blend']) if ink else {}
            if delta:
                op['parts'].append(dict(id=ident, **delta))
        if op['parts'] or 'host_solid' in op or 'host_surface' in op:
            yield op


def _add_anchors(anchors, desired, bindings, ops, templates):
    from miliastra.native.scene import vector
    from model_preview import _rotate
    if not isinstance(anchors, list):
        raise ValueError('挂接点列表无效')
    owners = {ids['template']: (element, ids['parts']) for element, ids in zip(desired, bindings)}
    by_id = {op['entity_id']: op for op in ops}
    for point in anchors:
        keys = ('template', 'decoration', 'name', 'offset')
        schema(point, keys, keys)
        tid, did = point['template'], point['decoration']
        if (type(tid) is not int or type(did) is not int or tid not in templates
                or tid not in owners or did not in owners[tid][1]):
            raise ValueError('挂接点零件归属不符')
        group, ids = owners[tid]
        part = group['parts'][ids.index(did)]
        offset = vector(point['offset'], '挂点偏移')
        delta = _rotate([x*s for x, s in zip(offset, part['scale'])], part['rotation_deg'])
        scale = templates[tid]['transform']['scale']
        if min(scale) <= 0:
            raise ValueError('挂接点需要正缩放')
        apply_host_scale([part], [1/v for v in scale], strict=True)
        pos = vector([(p+d)/s for p, d, s in zip(part['position_m'], delta, scale)], '挂接点')
        if tid not in by_id:
            by_id[tid] = dict(op='edit_element_parts', entity_id=tid, parts=[])
            ops.append(by_id[tid])
        by_id[tid].setdefault('anchors', []).append(dict(id=did, name=point['name'], position_m=pos))


def _matches(actual, expected):
    # Scaling world values to local float32 and back can change the last bit.
    a, b = comparable(actual), comparable(expected)
    for e, f in zip(a, b):
        for p, q in zip(e['parts'], f['parts']):
            for k in ('position_m', 'scale'):
                if not all(math.isclose(x, y, rel_tol=2e-7) for x, y in zip(p.pop(k), q.pop(k))):
                    return False
    return a == b


def save(source, edits, out):
    from miliastra.native.changes import plan, save_reviewed_copy
    from scene_authoring import _gil_elements, editable_spec

    source, edits = Path(source).resolve(), Path(edits).resolve()
    raw, request = source.read_bytes(), edits.read_bytes()
    doc = json.loads(request.decode('utf-8-sig'))
    keys = ('schema', 'base_sha256', 'template_id', 'ids', 'model')
    schema(doc, (*keys, 'anchors'), keys, version=1)
    selected = doc['template_id']
    if source.suffix.lower() != '.gil' or doc['base_sha256'] != sha(raw):
        raise ValueError('请使用打开工作台时的原始 GIL，文件指纹不一致')
    if selected is not None and type(selected) is not int:
        raise ValueError('元件编号无效')
    original = _gil_elements(raw, selected)
    if doc['ids'] != binding(raw, original, selected)['ids']:
        raise ValueError('元件或零件编号与源文件不一致')
    model = doc['model']
    schema(model, ('schema', 'elements'), ('schema', 'elements'), version=1)
    if not isinstance(model['elements'], list):
        raise ValueError('元件列表无效')
    for element, ids in zip(model['elements'], doc['ids'], strict=True):
        if (not isinstance(element, dict) or element.pop('template', None) != ids['template']
                or element.get('separate_coplanar') is not False or not isinstance(element.get('parts'), list)):
            raise ValueError('元件绑定无效')
        for part, ident in zip(element['parts'], ids['parts'], strict=True):
            if not isinstance(part, dict) or part.pop('decoration', None) != ident:
                raise ValueError('零件绑定无效')
    before, desired = normalize(editable_spec(original)), normalize(model)
    templates = read_templates(container(raw)[1])
    ops = list(_diff(before, desired, doc['ids'], templates))
    _add_anchors(doc.get('anchors', []), desired, doc['ids'], ops, templates)
    if not ops:
        raise ValueError('没有需要保存的修改')
    allowed = ([4] if any(set(op) & {'host_solid', 'host_surface', 'anchors'} for op in ops) else []) + ([27] if any(op['parts'] for op in ops) else [])
    patch = dict(schema=2, base_sha256=sha(raw), allowed_top_level_fields=allowed, operations=ops)
    with output_directory(out) as stage:
        reviewed = plan(raw, patch, stage, stage)
        write_json(stage / 'plan.json', reviewed)
        target = stage / 'level.gil'
        save_reviewed_copy(raw, reviewed, stage, target)
        _verify_anchors(target.read_bytes(), ops)
        result = _gil_elements(target.read_bytes(), selected)
        if (binding(raw, result, selected)['ids'] != doc['ids']
                or not _matches(normalize(editable_spec(result)), desired)):
            raise ValueError('保存后的元件与工作台不一致')
        return finish(stage, {str(source): sha(raw), str(edits): sha(request)}, kind='studio-apply',
                      anchors=len(doc.get('anchors', [])), changed_parts=sum(len(op['parts']) for op in ops), templates=len(ops),
                      checks={'readback': 'passed', 'editor': 'not_checked', 'host': 'not_checked'})
