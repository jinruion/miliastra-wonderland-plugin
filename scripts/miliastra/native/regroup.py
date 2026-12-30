"""Split and merge primitive decorations in a new asset, never rewriting the source."""
import json
from pathlib import Path

from authoring_io import finish, output_directory, schema, sha, write_json
from miliastra.native import surface
from miliastra.native.model_gia import apply_host_scale, comparable, decode, encode, normalize
from miliastra.native.scene import OBJECT_ID_START, OBJECT_ID_END, TRS, read_gia, static_gia, vector


def _placed(raw, ids):
    from miliastra.native.world import read_world, world_parts
    world = read_world(raw, include_models=True, include_surfaces=True)
    if len(set(ids)) != len(ids):
        raise ValueError('摆放编号重复')
    result = []
    for ident in ids:
        owner = world.get(ident)
        if not owner or not owner['empty_host'] or not owner['parts']:
            raise ValueError(f'找不到可核实的空模型摆放及其零件 {ident}')
        scale = owner['transform']['scale']
        apply_host_scale(owner['parts'], scale, strict=True)
        parts = world_parts({ident: owner})
        for part, local in zip(parts, owner['parts'], strict=True):
            part.update(name=local['name'], record_id=local['id'], solid=local.get('solid', True),
                        surface=local.get('surface'))
        result.append(dict(name=owner['name'], record_id=ident, host_solid=owner['look'].get('solid', True),
                           host_surface=owner['look'].get('surface'), parts=parts))
    return result


def _load(path, raw, ids):
    from scene_authoring import _gil_elements
    suffix = path.suffix.lower()
    if ids and suffix != '.gil':
        raise ValueError('--entity-id 只用于关卡 GIL')
    if suffix == '.gil':
        return _placed(raw, ids) if ids else _gil_elements(raw, strict_scale=True)
    if suffix == '.gia':
        return decode(raw, strict_scale=True)
    if suffix == '.json':
        return normalize(json.loads(raw.decode('utf-8-sig')))
    raise ValueError('请提供模型 JSON、元件 GIA 或关卡 GIL')


def _groups(elements, request, mode):
    """Indices follow Studio's 1-based listing. Unselected parts stay on their own hosts."""
    by_index = {(i, j): (e, p) for i, e in enumerate(elements, 1) for j, p in enumerate(e['parts'], 1)}
    pending = dict(by_index)
    groups, mapping = [], []

    def emit(name, refs):
        if not isinstance(refs, list) or not refs:
            raise ValueError('每组至少选择一个零件')
        parts, switches, sources = [], set(), []
        for ref in refs:
            if not isinstance(ref, (list, tuple)) or len(ref) != 2 or any(type(v) is not int for v in ref):
                raise ValueError('请按 [元件序号, 零件序号] 选择零件')
            if tuple(ref) not in pending:
                raise ValueError(f'找不到零件或重复选择 {ref}')
            element, part = pending.pop(tuple(ref))
            switches.add(element['host_solid'])
            parts.append(part)
            sources.append(dict(index=ref, owner=element['record_id'], part=part['record_id']))
        if len(switches) != 1:
            raise ValueError('不能合并宿主碰撞设置不同的元件')
        key = f'group-{len(groups)+1}'
        host = element.get('host_surface')
        if any(by_index[tuple(ref)][0].get('host_surface') != host for ref in refs):
            raise ValueError('宿主材质不同，无法无损合并')
        groups.append(dict(key=key, name=name, host_solid=switches.pop(), host_surface=host, parts=parts))
        mapping.append(dict(key=key, sources=sources))

    if mode == 'merge':
        emit('合并元件', list(pending))
    elif mode == 'separate':
        for ref, (_, part) in by_index.items():
            emit(part['name'] or '零件', [ref])
    else:
        schema(request, ('schema', 'groups'), ('schema', 'groups'), version=1)
        if not isinstance(request['groups'], list) or not request['groups']:
            raise ValueError('分组清单不能为空')
        for group in request['groups']:
            schema(group, ('name', 'parts'), ('name', 'parts'))
            emit(group['name'], group['parts'])
        for i, element in enumerate(elements, 1):
            rest = [(i, j) for j in range(1, len(element['parts'])+1) if (i, j) in pending]
            if rest:
                emit(element['name'], rest)
    return groups, mapping


def _objects(elements):
    from miliastra.native.world import WHITEBOX
    rows, mapping = [], []
    for element in elements:
        for part in element['parts']:
            if part['template_id'] not in WHITEBOX:
                raise ValueError('独立静态物件仅支持已核实的基础形体')
            ident = OBJECT_ID_START + len(rows)
            if ident > OBJECT_ID_END:
                raise ValueError('物件编号不足')
            record = {k: vector(part[k], k, positive=k == 'scale') for k in TRS}
            record.update(record_id=ident, template_id=part['template_id'], name=part['name'] or '零件',
                          static=True, solid=bool(element['host_solid'] and part['solid']))
            if part.get('colour') is not None:
                record['colour'] = part['colour']
            finish = surface.resolved(element.get('host_surface'), part.get('surface'))
            if finish:
                record['surface'] = finish
            rows.append(record)
            mapping.append(dict(owner=element['record_id'], part=part['record_id'], object_id=ident))
    if not rows:
        raise ValueError('没有可以提取的零件')
    return rows, mapping


def run(source, out, *, groups=None, mode=None, ids=None):
    from scene_authoring import editable_spec
    path = Path(source).resolve()
    raw = path.read_bytes()
    inputs = {str(path): sha(raw)}
    elements = _load(path, raw, ids)
    request = None
    if groups:
        selection = Path(groups).resolve()
        data = selection.read_bytes()
        request = json.loads(data.decode('utf-8-sig'))
        inputs[str(selection)] = sha(data)
    with output_directory(out) as stage:
        if mode == 'objects':
            rows, mapping = _objects(elements)
            asset = stage / 'scene.gia'
            asset.write_bytes(static_gia(rows))
            if read_gia(asset.read_bytes(), static_only=True) != rows:
                raise ValueError('独立物件回读不一致')
        else:
            results, mapping = _groups(elements, request, mode)
            spec = editable_spec(results)
            for item, result in zip(spec['elements'], results):
                item['name'] = result['name']
            rows = normalize(spec)
            write_json(stage / 'model.json', spec)
            asset = stage / 'model.gia'
            asset.write_bytes(encode(rows))
            if comparable(decode(asset.read_bytes())) != comparable(rows):
                raise ValueError('重新分组后元件回读不一致')
        write_json(stage / 'mapping.json', mapping)
        return finish(stage, inputs, kind='scene-regroup', space='world' if ids else 'local',
                      records=len(rows), parts=sum(len(e['parts']) for e in elements),
                      checks={'readback': 'passed', 'editor': 'not_checked', 'host': 'not_checked'})
