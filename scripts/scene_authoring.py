"""Select native models and build a standalone static Qianxing scene."""
import argparse
import json
import os
from pathlib import Path

from authoring_io import finish, output_directory, resolve, schema, sha, write_json
from miliastra.native.scene import OBJECT_ID_END, OBJECT_ID_START, read_gia, static_gia, static_objects, vector
from platform_version import DEFAULT_VERSION
from platform_limits import PARTS_PER_ELEMENT, FIT_PARTS
from project_target import DEFAULT_MODE as MODE, scene_settings


def scene_target(version, mode):
    from platform_schema import EDITOR_BUILDS
    if not isinstance(version, str) or version not in EDITOR_BUILDS or mode != MODE:
        raise ValueError(f'场景仅支持 {"、".join(EDITOR_BUILDS)} 超限模式（{MODE}），请核对版本和模式')
    return version


def scene_spec(path, *, allow_whitebox=False, motion_reports=None):
    path = Path(path).resolve()
    raw = path.read_bytes()
    spec = json.loads(raw.decode('utf-8-sig'))
    if isinstance(spec, dict):
        spec.setdefault('version', DEFAULT_VERSION)
    if isinstance(spec, dict) and spec.get('kind') == 'whitebox-pivot':
        if not allow_whitebox:
            raise ValueError('白盒枢轴草案请用 scene_preview。原生枢轴导出需要同版本、同模式的对照样本。')
        schema(spec, ('schema', 'kind', 'version', 'mode', 'groups'),
               ('kind', 'version', 'mode', 'groups'), version=1)
    else:
        schema(spec, ('schema', 'name', 'version', 'mode', 'catalogues', 'offset_m', 'objects', 'models', 'builder',
                      'environment', 'spawn', 'scene_size_m', 'terrain_layout', 'rigs', 'modules', 'arrays', 'regions'),
               ('version', 'mode') + (() if any(k in spec for k in ('builder', 'rigs', 'arrays', 'terrain_layout')) else ('objects',)),
               version=1)
    if 'terrain_layout' in spec:
        from miliastra.native.terrain_layout import terrain_cells
        terrain_cells(spec['terrain_layout'])
        spec.setdefault('objects', [])
    if 'scene_size_m' in spec:
        from miliastra.native.scene_settings import scene_preset
        scene_preset(spec['scene_size_m'])
    if 'environment' in spec:
        from miliastra.native.atmosphere import normalize as environment
        environment(spec['environment'])
    version, mode, _ = scene_settings(spec)
    scene_target(version, mode)
    inputs = {str(path): sha(raw)}
    if 'builder' in spec:
        builder = resolve(path.parent, spec['builder'])
        inputs[str(builder)] = sha(builder.read_bytes())
        spec = {**spec, 'objects': builder_objects(builder) + list(spec.get('objects', []))}
    if 'rigs' in spec:
        from miliastra.native.rig import expand_rigs
        spec = expand_rigs(spec, motion_reports)
    if 'modules' in spec or 'arrays' in spec:
        from miliastra.native.district import expand_arrays
        spec = expand_arrays(spec)
    return spec, inputs


def object_scale(obj, model):
    """Use the same physical dimensions for a static object and a part that carries rules."""
    key = str(obj['key'])
    if 'size_m' not in obj:
        if 'size_basis' in obj:
            raise ValueError('size_basis 须与 size_m 一起使用：' + key)
        return vector(obj.get('scale', [1, 1, 1]), 'Scale for ' + key, positive=True)
    dims = model.get('dimensions')
    usable = model.get('dimensions_verified') or model.get('dimensions_evidence') == 'third_party_catalogue'
    if 'size_basis' in obj:
        from miliastra.native.model_gia import SHAPES

        if model.get('selection') != 'catalogue_listed' or obj['size_basis'] not in ('bounds', 'catalogue'):
            raise ValueError('size_basis 仅支持目录模型的 catalogue 或 bounds：' + key)
        if obj['size_basis'] == 'bounds':
            # Whitebox geometry comes from native shape definitions, not the display-mesh seed.
            dims = model.get('bounds', {}).get('size_m')
            if not dims or model['id'] in SHAPES.values():
                raise ValueError('模型缺少可供 size_basis 使用的布景包围盒：' + key)
            usable = True
    if 'scale' in obj or not dims or not usable or min(dims) <= 0:
        raise ValueError('用 size_m 时模型须有样本里的正尺寸，且不能同时写 scale：' + key)
    size = vector(obj['size_m'], 'Size for ' + key, positive=True)
    return vector([value / basis for value, basis in zip(size, dims)], 'Scale for ' + key, positive=True)


def static_layout(path, spec, inputs, *, draft=False, elements=None, instances=None):
    from resource_catalogue import catalogue

    version, _, catalogues = scene_settings(spec)
    discovered = catalogue(version, [resolve(path.parent, p) for p in catalogues],
                           include_model_candidates=True)
    inputs.update(discovered['inputs'])
    models = {row['id']: row for row in discovered['resources'] if row['type'] == 'model'}
    offset = vector(spec.get('offset_m', [0, 0, 0]), 'Scene offset')
    objects = spec['objects']
    if (not isinstance(objects, list) or (not objects and 'terrain_layout' not in spec)
            or len(objects) > OBJECT_ID_END - OBJECT_ID_START + 1):
        raise ValueError('场景不能为空，物件数量不能超出普通物件 ID 范围')

    layout = {}
    instances = {} if instances is None else instances
    element_keys = set(elements or ())
    if any(isinstance(o, dict) and 'placement' in o for o in objects):
        from miliastra.native.scene_load import static_parts
        objects = static_parts(objects, elements)
    for obj in objects:
        if 'model' in obj:
            schema(obj, ('key', 'name', 'model', 'position_m', 'rotation_deg', 'motion'),
                   ('key', 'name', 'model', 'position_m'))
            key = obj['key']
            if not isinstance(key, str) or not key.strip() or key in layout or key in instances:
                raise ValueError('布局里物件的 key 须是不重复的非空字符串')
            if obj['model'] not in element_keys:
                raise ValueError('物件引用的元件在 models 里不存在：' + repr(obj['model']))
            position = vector([p + d for p, d in zip(vector(obj['position_m'], 'Position for ' + key), offset)],
                              'World position for ' + key)
            instances[key] = {'key': key, 'name': obj['name'], 'model': obj['model'], 'position_m': position,
                              'rotation_deg': vector(obj.get('rotation_deg', [0, 0, 0]), 'Rotation for ' + key)}
            if 'motion' in obj:
                from miliastra.native.motion import mover
                mover(obj['motion'], obj['name'], key + '.motion')
                instances[key]['motion'] = obj['motion']
            continue
        schema(obj, ('key', 'name', 'template_id', 'shape', 'position_m', 'rotation_deg', 'scale', 'size_m', 'size_basis',
                     'color', 'opacity', 'blend', 'solid'),
               ('key', 'name', 'position_m'))
        if 'shape' in obj:
            from miliastra.native.model_gia import model_id
            obj = {**obj, 'template_id': model_id({'shape': obj['shape']}, str(obj['key']))}
        if 'template_id' not in obj:
            raise ValueError('物件需要 template_id 或 shape：' + str(obj['key']))
        key, name, template = obj['key'], obj['name'], obj['template_id']
        if not isinstance(key, str) or not key.strip() or key in layout or key in instances:
            raise ValueError('布局里物件的 key 须是不重复的非空字符串')
        if not isinstance(name, str) or not name.strip() or '\0' in name:
            raise ValueError('物件名不能为空')
        model = models.get(template) if type(template) is int else None
        if model is None:
            raise ValueError('不认识的官方模型编号：' + repr(template))
        listed = model.get('selection') == 'catalogue_listed'
        if not draft and model.get('selection') != 'native_verified' and not listed:
            raise ValueError('这个模型没有原生静态记录样本：' + str(template))
        if model['mode'] not in (MODE, 'both') and not ((draft or listed) and model['mode'] is None):
            raise ValueError('模型的模式和场景目标不一致：' + str(template))
        position = vector(obj['position_m'], 'Position for ' + key)
        position = vector([p + d for p, d in zip(position, offset)], 'World position for ' + key)
        rotation = vector(obj.get('rotation_deg', [0, 0, 0]), 'Rotation for ' + key)
        scale = object_scale(obj, model)
        layout[key] = {
            'name': name, 'template_id': template, 'static': True,
            'position_m': position, 'rotation_deg': rotation, 'scale': scale,
        }
        from miliastra.native.model_gia import colour_record
        colour = colour_record(obj, 'Scene object ' + key)
        if colour is not None:
            layout[key]['colour'] = colour
        if 'solid' in obj:
            if type(obj['solid']) is not bool:
                raise ValueError('solid 须是 true 或 false：' + key)
            layout[key]['solid'] = obj['solid']
    # Reusing a large model in an array can amplify a small layout into millions of parts.
    expanded = len(layout) + sum(len(elements[it['model']]['parts']) for it in instances.values())
    if expanded > 100000:
        raise ValueError('布局展开超过 10 万件，请分区构建或减少阵列数量')
    if 'regions' in spec:
        from miliastra.native.scene_load import validate_members
        validate_members(spec['regions'], instances, elements)
    # A motion is written onto the element itself, so every placement of one element moves the same way.
    motions = {}
    for item in instances.values():
        motions.setdefault(item['model'], set()).add(json.dumps(item.get('motion'), sort_keys=True))
    mixed = sorted(model for model, kinds in motions.items() if len(kinds) > 1)
    if mixed:
        raise ValueError('同一个元件的摆放要么都不动，要么动法相同；要让它们动得不一样，把元件复制一份换个 key：'
                         + '、'.join(mixed))
    # Keep explicitly solid objects fixed when separating visual layers.
    from miliastra.native.coplanar import separate
    # The editor's default ground is a plane at height 0, so floors laid exactly at 0 flicker against it too.
    ground = {'template_id': 10009001, 'solid': True, 'position_m': [0.0, -0.5, 0.0], 'rotation_deg': [0.0, 0.0, 0.0],
              'scale': [100000.0, 1.0, 100000.0]}
    keys = list(layout)
    separated, moved = separate([ground] + [layout[key] for key in keys])
    layout = dict(zip(keys, separated[1:]))
    spec['_coplanar_fixed'] = len(moved)
    ordered = [
        (key, dict(layout[key], record_id=OBJECT_ID_START + index))
        for index, key in enumerate(sorted(layout))
    ]
    selected = {record['template_id']: models[record['template_id']] for _, record in ordered}
    return ordered, selected


def scene_elements(path, spec, inputs, *, draft=False):
    from miliastra.native.model_gia import normalize

    if 'models' not in spec:
        return None
    model_path = resolve(path.parent, spec['models'])
    model_raw = model_path.read_bytes()
    inputs[str(model_path)] = sha(model_raw)
    if draft and model_path.suffix == '.py':
        raise ValueError('草案预览不执行建模脚本。可预览已生成的模型 JSON 或构建结果。')
    model_spec = (builder_spec(model_path) if model_path.suffix == '.py'
                  else json.loads(model_raw.decode('utf-8-sig')))
    return {e['key']: e for e in normalize(model_spec)}


def build(path, out):
    path = Path(path).resolve()
    reports = []
    spec, inputs = scene_spec(path, motion_reports=reports)
    elements, instances = scene_elements(path, spec, inputs), {}
    ordered, models = static_layout(path, spec, inputs, elements=elements, instances=instances)
    coplanar_fixed = spec.pop('_coplanar_fixed', 0) + sum(e.get('coplanar_fixed', 0) for e in (elements or {}).values())
    if not ordered and not instances and 'terrain_layout' not in spec:
        raise ValueError('场景不能为空')
    with output_directory(out) as stage:
        if reports:
            write_json(stage / 'rigs.json', reports)
        expected = [record for _, record in ordered]
        actual = []
        if expected:
            gia = stage / 'scene.gia'
            gia.write_bytes(static_gia(expected))
            actual = read_gia(gia.read_bytes(), static_only=True)
            if actual != expected:
                raise ValueError('静态 GIA 回读和场景布局不一致')
        if elements:
            from miliastra.native.model_gia import comparable, decode, encode
            model_gia = stage / 'model.gia'
            model_gia.write_bytes(encode(list(elements.values())))
            if comparable(decode(model_gia.read_bytes())) != comparable(list(elements.values())):
                raise ValueError('元件 GIA 回读与模型配置不一致')
            write_json(stage / 'model-instances.json', {'schema': 1, 'instances': list(instances.values())})
        write_json(stage / 'scene.json', spec)
        from miliastra.native.scene_load import load_report
        write_json(stage / 'scene-load.json', load_report(ordered, instances, elements, spec.get('regions', [])))
        from model_preview import SCENE_VIEWS, _rotate, compose, render, triangles
        sizes = {ident: model['dimensions'] for ident, model in models.items() if model.get('dimensions')}
        sizes.update({ident: shape for ident, shape in _listed_sizes().items() if isinstance(shape, dict)})
        drawn = list(expected)
        moving = [{'parts': elements[item['model']]['parts'], 'position_m': item['position_m'],
                   'rotation_deg': item['rotation_deg'], 'motion': item['motion']}
                  for item in instances.values() if 'motion' in item and item['motion'].get('active', True)]
        for item in instances.values():
            for part in elements[item['model']]['parts']:
                turned = _rotate(part['position_m'], item['rotation_deg'])
                drawn.append({**part, 'position_m': [a + b for a, b in zip(turned, item['position_m'])],
                              'rotation_deg': compose(item['rotation_deg'], part['rotation_deg'])})
        ground = []
        if 'environment' in spec or 'terrain_layout' in spec:
            from miliastra.native.atmosphere import normalize as environment, preview_parts
            ground = preview_parts(environment(spec.get('environment', {'terrain': []})), spec.get('terrain_layout'))
        render(triangles(drawn + ground, sizes), stage / 'preview.png', views=SCENE_VIEWS)
        from model_web import write_html
        still = list(expected)
        for item in instances.values():
            if 'motion' not in item or not item['motion'].get('active', True):
                for part in elements[item['model']]['parts']:
                    turned = _rotate(part['position_m'], item['rotation_deg'])
                    still.append({**part, 'position_m': [a + b for a, b in zip(turned, item['position_m'])],
                                  'rotation_deg': compose(item['rotation_deg'], part['rotation_deg'])})
        write_html(still, stage / 'preview.html', title=spec.get('name') or '场景', sizes=sizes, moving=moving,
                   ground=ground,
                   meta=[f'{len(expected)} 个物件' + (f'，{len(instances)} 个元件实例' if instances else '')
                         + (f'，{len(moving)} 个在动' if moving else '')])
        write_json(stage / 'scene-resources.json', {
            'schema': 1, 'version': spec['version'], 'mode': spec['mode'],
            'identity_scope': 'output_gia',
            'objects': [dict(record, key=key) for (key, _), record in zip(ordered, actual)],
            'models': [
                {**{k: v for k, v in models[ident].items() if k not in ('source', 'dimensions_source')},
                 'source_sha256': models[ident]['source']['sha256']}
                for ident in sorted(models)
            ],
        })
        (stage / 'IMPORT.md').write_text(
            '# 地形预览\n\n请用 `produce` 将布局写入新建 GIL。地形不随 GIA 导出。\n'
            if not expected and not instances else
            '# 导入 3D 静态场景\n\n'
            f'在 {spec["version"]} 超限模式的千星奇域编辑器中，通过「资产导入导出管理」加载 scene.gia，'
            '转存所选资产。检查模型、摆放、旋转和尺寸，按需要保存。'
            '导入后以实际存档中的对象身份为准。\n\n'
            '可编辑的布局见 scene.json。将它放回原场景配置所在目录，'
            '或按新的目录调整 catalogues 相对路径，再生成到新目录。'
            'scene-resources.json 中的记录编号只用于本 GIA。原生导入与游戏表现待核对。\n',
            encoding='utf-8', newline='\n',
        )
        return finish(
            stage, inputs, kind='native-static-scene', specification=str(path),
            version=spec['version'], mode=spec['mode'], object_count=len(actual),
            native_templates=sorted(models), coordinates='native_world_xyz_y_up',
            model_instances=len(instances), elements=sorted(elements or ()),
            coplanar_faces_separated=coplanar_fixed,
            catalogue_listed_templates=sorted(i for i, m in models.items() if m.get('selection') == 'catalogue_listed'),
            dimension_conflicts=sorted(i for i, m in models.items() if m.get('bounds', {}).get('conflict_axes')),
            checks={'readback': 'passed', 'editor': 'not_checked', 'host': 'not_checked'},
        )


def sampled_catalogue(source, reference_directory, version, mode):
    """Read witnessed template IDs and bind the corresponding native sample."""
    from platform_profiles import profile

    profile(version, mode)
    source = Path(source).resolve()
    blob = source.read_bytes()
    records = {}
    for obj in static_objects(blob, version=version):
        records.setdefault(obj['template_id'], obj)
    if not records:
        raise ValueError('导出里没有带官方模板编号的普通静态物件')
    reference_directory = Path(reference_directory).resolve()
    path = (Path(os.path.relpath(source, reference_directory)).as_posix()
            if source.drive == reference_directory.drive else source.as_posix())
    provenance = {'path': path, 'sha256': sha(blob)}
    result = {
        'schema': 2, 'version': version, 'resources': [
            {'type': 'model', 'id': ident, 'name': obj['name'], 'mode': mode,
             'category': '静态物件', 'dimensions': None, 'dependencies': None,
             'source': provenance, 'selection': 'native_verified'}
            for ident, obj in sorted(records.items())
        ],
    }
    return result, str(source), provenance['sha256']


def capture_catalogue(source, out, version, mode):
    """Register witnessed platform template IDs from ordinary static objects."""
    out = Path(out).resolve()
    result, _, digest = sampled_catalogue(source, out.parent, version, mode)
    with out.open('x', encoding='utf-8', newline='\n') as stream:
        json.dump(result, stream, ensure_ascii=False, indent=2)
        stream.write('\n')
    return {'status': 'passed', 'templates': [row['id'] for row in result['resources']],
            'count': len(result['resources']), 'output': str(out),
            'input_sha256': digest, 'target_metadata': 'caller_declared'}


def capture_catalogue_bundle(source, out, version, mode, *, reference_directory):
    result, source, digest = sampled_catalogue(source, reference_directory, version, mode)
    with output_directory(out) as stage:
        write_json(stage / 'models.json', result)
        return finish(stage, {source: digest}, kind='native-scene-catalogue',
                      templates=[row['id'] for row in result['resources']], count=len(result['resources']),
                      catalogue='models.json', version=version, mode=mode, target_metadata='caller_declared')



def inspect(path, terrain_id=None):
    from level_inventory import container, fields, unique, vals
    from miliastra.native.core import get
    from miliastra.native.scene import ordinary_object, typed_record
    from miliastra.native.scene_edits import describe_decoration
    from miliastra.native.scene_settings import inspect_settings, level_range
    from miliastra.native.world import host_collisions
    from project_index import build_scene

    data = Path(path).read_bytes()
    header, root = container(data)
    result = {'schema': 1, 'input_sha256': sha(data), 'editor': 'not_checked', 'host': 'not_checked'}
    if header[3] == 3:
        if terrain_id is not None:
            raise ValueError('查看地形需要 GIL')
        scene = build_scene(data)
        return {**result, 'format': 'gia', 'objects': read_gia(data),
                'spatial_objects': [row for row in scene['objects'] if row['kind'] == 'gia_resource'],
                'spatial_unresolved': scene['unresolved']}
    if header[1:4] != (1, 806, 2):
        raise ValueError('查看场景需要已校准格式的 GIL 或 GIA')
    records = vals(fields(unique(root, 5, default=b'')), 1)
    objects = [obj for raw in records if (obj := ordinary_object(raw))]
    interactive = []
    for record in records:
        trigger = typed_record(record, 7, 5)
        if trigger is None:
            continue
        trigger_ids = [get(raw, 1, 0) for raw in vals(fields(get(trigger, 15, default=b'')), 1)]
        if trigger_ids:
            name = typed_record(record, 5, 1)
            title = get(get(name or b'', 11, default=b''), 1, default=b'').decode('utf-8')
            interactive.append({'entity_id': get(record, 1, 0), 'name': title, 'trigger_ids': trigger_ids,
                                'has_graph_component': typed_record(record, 6, 3) is not None})
    decorations = []
    for number, wire, raw, _ in fields(unique(root, 27, default=b'')):
        if number not in (1, 2) or wire != 2 or get(raw, 3, 0) != 1:
            continue
        owner = typed_record(raw, 4, 40)
        if owner is not None and get(get(owner, 50, default=b''), 502, 0) is not None:
            decorations.append(dict(describe_decoration(raw), section=4 if number == 1 else 5))
    settings = inspect_settings(root)
    if terrain_id is not None:
        settings['terrains'] = [item for item in settings['terrains'] if item['terrain_id'] == terrain_id]
        if len(settings['terrains']) != 1:
            raise ValueError('地形编号须恰好对应一块地形')
    else:
        for item in settings['terrains']:
            item['cell_count'] = len(item.pop('cells'))
    scene = build_scene(data)
    try:
        bounds = level_range(data)
    except ValueError as exc:
        bounds = {'status': 'unknown', 'reason': str(exc)}
    if bounds['status'] == 'inside' and any(row.get('section') == 5 for row in scene['unresolved']):
        bounds['status'] = 'partial'
    return {**result, 'format': 'gil', 'objects': objects, 'collision_triggers': interactive,
            'scene_range': bounds, 'host_collisions': host_collisions(root, scene),
            'decorations': decorations, 'spatial_objects': [row for row in scene['objects']
            if row['kind'] in ('entity', 'template', 'decoration')], 'spatial_unresolved': scene['unresolved'], **settings}


def export_whitebox(path, template_id, out):
    """Export the shape dependencies of an empty-model GIL template."""
    from level_inventory import container, fields, unique, vals
    from miliastra.native.assets import primitive_group_gia
    from miliastra.native.core import get
    from miliastra.native.scene import GIL_HEADER, read_templates, typed_record
    from miliastra.native.scene_edits import WHITEBOX, decoration_links, describe_decoration, select_record

    source=Path(path).resolve()
    raw=source.read_bytes()
    header,root=container(raw)
    if header[1:4]!=GIL_HEADER:raise ValueError('白盒导出需要已校准格式的 GIL')
    template=select_record(unique(root,4,default=b''),1,template_id,'Whitebox template')
    template_info=read_templates(root).get(template_id)
    if template_info is None or get(template,2,0)!=10005018:
        raise ValueError('请选以空模型为主体的白盒元件')
    transform=template_info['transform']
    if transform['scale']!=[1,1,1] or any(transform['position_m']+transform['rotation_deg']):
        raise ValueError('白盒导出要求空模型主体没有位移、旋转和缩放')
    _,ids=decoration_links(template,4)
    section=unique(root,27,default=b'')
    parts,dependencies=[],[]
    for ident in ids:
        part=select_record(section,1,ident,'Whitebox decoration')
        detail=describe_decoration(part)
        if detail['model_id'] not in WHITEBOX or detail['owner_id']!=template_id:
            raise ValueError('白盒导出要求所有零件都是挂在这个元件上的白盒形状')
        geometry=get(typed_record(part,5,1),11)
        colour=get(typed_record(part,5,22) or b'',32)
        if colour is None or get(colour,3,0) is None or min(detail['scale'])<=0:
            raise ValueError('白盒零件需要颜色和正的缩放')
        parts.append((detail['model_id'],geometry,colour))
        dependencies.append({'resource_id':9+len(parts),**detail})
    if not parts:raise ValueError('请选至少有一个白盒零件的元件')
    name=template_info['name']
    artifact=primitive_group_gia(name,parts)
    _,units=container(artifact)
    group=unique(units,1);related=vals(units,2)
    loc=lambda record:get(record,4,0)
    links=[loc(link) for link in vals(fields(group),2)]
    actual={loc(get(unit,1)):get(get(unit,21),1) for unit in related}
    if links!=list(actual) or len(links)!=len(parts) or get(group,3)!=name.encode('utf-8'):
        raise ValueError('生成的白盒 GIA 依赖不完整')
    for link,(model,pose,colour) in zip(links,parts):
        body=actual[link]
        if (get(body,2,0),get(typed_record(body,5,1),11),get(typed_record(body,5,22),32))!=(model,pose,colour):
            raise ValueError('生成的白盒零件回读不一致')
    with output_directory(out) as stage:
        (stage/'whitebox.gia').write_bytes(artifact)
        write_json(stage/'whitebox-resources.json',{'template_id':template_id,'parts':dependencies})
        return finish(stage,{str(source):sha(raw)},kind='whitebox-geometry-gia',template_id=template_id,
                      part_count=len(parts),editor='not_checked',host='not_checked')


def _listed_sizes():
    """Native model shapes for previews: CrazyWorld measured bounds first, then the bundled catalogue's
    sizes; each with the look measured from its editor thumbnail where there is one."""
    from authoring_io import PLUGIN
    from model_dimensions import measured_bounds
    from model_looks import CENTRED, looks

    sizes = {}
    catalogue = json.loads((PLUGIN / 'vendor/genshin-miliastra-mcp-models/asset-catalog.json').read_text(encoding='utf-8'))
    measured = looks()
    dimensions = {}
    for item in catalogue['assets']:
        size = item.get('size')
        if size and all(v > 0 for v in size):
            x, y, z = size
            dimensions[item['id']] = size
            base = -y / 2 if item['id'] in CENTRED else 0.0
            sizes[item['id']] = {'lo': [-x / 2, base, -z / 2], 'hi': [x / 2, base + y, z / 2]}
    seed = PLUGIN / 'vendor/miliastra-crazyworld/data/measured_bounds_seed.json'
    if seed.exists():
        for key, box in json.loads(seed.read_text(encoding='utf-8')).items():
            ident = int(key)
            bounds = measured_bounds(box, dimensions.get(ident))
            shape = {'lo': bounds['min_m'], 'hi': bounds['max_m'], 'size_basis': 'bounds'}
            if bounds['conflict_axes']:
                # Only widen the uncertainty region. Keep the preview at the measured pivot.
                shape['review_bounds'] = {side: [choose(a, b) for a, b in zip(shape[side], sizes[ident][side])]
                                          for side, choose in (('lo', min), ('hi', max))}
            sizes[ident] = shape
    for ident, shape in sizes.items():
        if ident in measured:
            shape['look'] = measured[ident]
    return sizes


def builder_spec(path):
    """Run a CrazyWorld builder script (no Blender) and turn its parts into a model spec.

    The script defines build() returning a MiliastraSceneBuilder from the bundled
    miliastra-crazyworld-3d-modeling scripts. Its entities already use native
    coordinates (Y up). More than 999 parts are split into several elements that
    share one origin.
    """
    from miliastra.native.model_gia import MAX_PARTS

    builder = _run_builder(path)
    parts = _builder_parts(builder)
    name = str(getattr(builder, 'scene_name', '') or '白盒模型')[:50]
    key = Path(path).stem
    if len(parts) <= MAX_PARTS:
        return {'schema': 1, 'elements': [{'key': key, 'name': name, 'parts': parts}]}
    chunks = [parts[i:i + MAX_PARTS] for i in range(0, len(parts), MAX_PARTS)]
    return {'schema': 1, 'elements': [
        {'key': f'{key}-{n}', 'name': f'{name} {n}/{len(chunks)}', 'parts': chunk}
        for n, chunk in enumerate(chunks, 1)]}


def builder_objects(path):
    """Run a CrazyWorld builder script and return its parts as independent scene objects."""
    objects = []
    for index, part in enumerate(_builder_parts(_run_builder(path)), 1):
        obj = {'key': f'b{index}', **part}
        objects.append(obj)
    return objects


def _run_builder(path):
    import runpy
    import sys
    from authoring_io import PLUGIN

    scripts = str(PLUGIN / 'vendor' / 'miliastra-crazyworld' / 'scripts')
    added = scripts not in sys.path
    if added:
        sys.path.insert(0, scripts)
    try:
        namespace = runpy.run_path(str(path), run_name='qianxing_model')
        if not callable(namespace.get('build')):
            raise ValueError('建模脚本需要定义 build()，返回 MiliastraSceneBuilder')
        builder = namespace['build']()
    finally:
        if added:
            sys.path.remove(scripts)
    return builder


def _builder_parts(builder):
    entities = getattr(builder, 'entities', None)
    if not entities:
        raise ValueError('建模脚本没有生成零件')
    parts = []
    for ent in entities:
        part = {'name': str(ent['name'])[:60] or '零件', 'template_id': int(ent['prefab_id']),
                'position_m': [ent['position'][a] for a in 'xyz'],
                'rotation_deg': [ent['rotation'][a] for a in 'xyz'],
                'scale': [ent['scale'][a] for a in 'xyz'],
                'solid': bool(ent.get('collision', {}).get('is_active', True))}
        look = ent.get('appearance') or {}
        if look.get('custom_color_enabled'):
            part['color'] = '#%06X' % look['color_rgb']
            part['opacity'] = float(look.get('opacity', 100.0))
            part['blend'] = 'multiply' if look.get('blend_mode') == 6701 else 'cover'
        parts.append(part)
    return parts


def _part_spec(part):
    """A decoration read from a file, written the way `scene model` takes it."""
    from miliastra.native.model_gia import SHAPES
    names = {v: k for k, v in SHAPES.items() if k.isascii() and k != 'box'}
    spec = {'name': part['name'] or '零件'}
    if part['template_id'] in names:
        spec['shape'] = names[part['template_id']]
    else:
        spec['template_id'] = part['template_id']
    # JSON can preserve the native floats. Rounding here moves seams and can collapse thin parts.
    spec.update(position_m=part['position_m'], rotation_deg=part['rotation_deg'], scale=part['scale'])
    colour = part.get('colour')
    if colour:
        spec['color'] = '#%06X' % colour['rgb']
        if colour['opacity'] != 100:
            spec['opacity'] = colour['opacity']
        if colour['blend'] != 'cover':
            spec['blend'] = colour['blend']
    if part.get('solid') is False:
        spec['solid'] = False
    return spec


def _gil_elements(raw, template_id=None, *, require_uniform=False):
    """Empty-model elements of a level with their decorations, as normalized element dicts."""
    from level_inventory import container, fields, unique, vals
    from miliastra.native.core import get
    from miliastra.native.model_gia import HOST, apply_host_scale, read_colour, read_host_solid
    from miliastra.native.scene import read_templates, typed_record
    from miliastra.native.scene_edits import decoration_links, describe_decoration

    _, root = container(raw)
    templates = read_templates(root)
    section = unique(root, 27, default=b'')
    records = {}
    for row in vals(fields(section), 1):
        key = get(row, 1, 0)
        if key in records:
            raise ValueError('元件零件编号重复')
        records[key] = row
    found = []
    for record in vals(fields(unique(root, 4, default=b'')), 1):
        ident = get(record, 1, 0)
        if template_id is not None and ident != template_id:
            continue
        if get(record, 2, 0) != HOST:
            continue
        _, links = decoration_links(record, 4)
        if not links:
            continue
        if require_uniform:
            if ident not in templates:
                raise ValueError('无法核实元件的宿主变换')
            scale = templates[ident]['transform']['scale']
            if min(scale) <= 0 or len(set(scale)) != 1:
                raise ValueError('无法无损展开非均匀缩放的元件')
        parts = []
        for link in links:
            if link not in records:
                raise ValueError('缺少元件零件')
            part = records[link]
            detail = describe_decoration(part)
            if detail['owner_id'] != ident:
                raise ValueError('元件零件归属不一致')
            comp = typed_record(part, 5, 22)
            hit = typed_record(part, 5, 5)
            hit_fields = fields(get(hit, 15, default=b'')) if hit is not None else []
            parts.append({'record_id': link, 'name': detail['name'], 'template_id': detail['model_id'],
                          'position_m': detail['position_m'], 'rotation_deg': detail['rotation_deg'],
                          'scale': detail['scale'],
                          'colour': read_colour(fields(get(comp, 32, default=b''))) if comp is not None else None,
                          'solid': unique(hit_fields, 1, 0) == 1 and unique(hit_fields, 2, 0) == 1 if hit else True})
        found.append({'record_id': ident, 'name': (templates.get(ident) or {}).get('name') or f'元件{ident}',
                      'host_solid': read_host_solid(record),
                      'parts': apply_host_scale(parts, templates[ident]['transform']['scale'] if ident in templates
                                                else [1, 1, 1])})
    if template_id is not None and not found:
        raise ValueError(f'关卡里没有编号 {template_id} 的白盒元件（空模型主体加装饰物）')
    if not found:
        raise ValueError('关卡里没有白盒元件（空模型主体加装饰物）')
    return found


def unpack(path, out, template_id=None):
    """Read elements from an element GIA or a level back into an editable model.json, with sketches."""
    from miliastra.native.model_gia import decode

    path = Path(path).resolve()
    raw = path.read_bytes()
    if path.suffix.lower() == '.gil':
        elements = _gil_elements(raw, template_id)
    else:
        if template_id is not None:
            raise ValueError('--template-id 只用于 .gil')
        elements = decode(raw)
    spec = editable_spec(elements)
    with output_directory(out) as stage:
        write_json(stage / 'model.json', spec)
        result = model(stage / 'model.json', stage / 'rebuilt')
        (stage / 'IMPORT.md').write_text(
            '# 读回的元件\n\n'
            'model.json 是从文件里读回的零件清单，可以直接改零件的形状、位置、颜色，或增删零件，'
            '再用 scene model model.json 生成新的元件 GIA。rebuilt/ 是按原样重新生成的结果和草图，'
            '用来核对读回是否完整。\n', encoding='utf-8', newline='\n')
        return finish(stage, {str(path): sha(raw)}, kind='element-unpack', source=str(path),
                      elements=[{'key': e['key'], 'name': e['name'], 'parts': len(e['parts'])} for e in spec['elements']],
                      rebuilt_parts=result['part_count'],
                      checks={'readback': 'passed', 'editor': 'not_checked'})


def editable_spec(elements):
    spec = {'schema': 1, 'elements': []}
    for index, element in enumerate(elements, 1):
        key = element.get('key') or f'element-{index}'
        spec['elements'].append({'key': key, 'name': element['name'][:60] or key,
                                 'host_solid': element['host_solid'], 'separate_coplanar': False,
                                 'parts': [_part_spec(p) for p in element['parts']]})
    return spec


def model(path, out, *, fit_options=None, split=False):
    """Write whitebox models as element GIA, with a software sketch of every element."""
    from miliastra.native.model_gia import comparable, decode, encode, normalize
    from model_preview import render, triangles

    assets = {}
    if fit_options is not None:
        fit_options = dict(fit_options)
        if fit_options.pop('obj_materials', False):
            if Path(path).is_symlink() or Path(path).suffix.lower() != '.obj':
                raise ValueError('--obj-materials 只支持非符号链接的 OBJ 文件')
            fit_options['obj_dir'] = Path(path).absolute().parent
    path = Path(path).resolve()
    if fit_options is not None:
        from miliastra.native.hybrid_fit import fit
        from miliastra.native.mesh_source import MAX_BYTES
        with path.open('rb') as stream:
            raw = stream.read(MAX_BYTES + 1)
        spec, report, verify_fit = fit(raw, path.suffix, label=path.stem, asset_hashes=assets, **fit_options)
    else:
        raw = path.read_bytes()
        spec = builder_spec(path) if path.suffix == '.py' else json.loads(raw.decode('utf-8-sig'))
    elements = normalize(spec)
    with output_directory(out) as stage:
        gia = stage / 'model.gia'
        gia.write_bytes(encode(elements))
        decoded = decode(gia.read_bytes())
        if comparable(decoded) != comparable(elements):
            raise ValueError('元件 GIA 回读与模型配置不一致，未写出结果')
        details = {}
        if split:
            directory = stage / 'prefabs'
            directory.mkdir()
            details['prefabs'] = []
            for index, element in enumerate(elements, 1):
                # A numeric filename also works for duplicate titles and reserved Windows names.
                target = directory / f'{index:04d}.gia'
                target.write_bytes(encode([element]))
                if comparable(decode(target.read_bytes())) != comparable([element]):
                    raise ValueError(f'元件 {index} 单独导出后回读不一致')
                details['prefabs'].append({'key': element['key'], 'name': element['name'],
                                           'file': target.relative_to(stage).as_posix()})
        if fit_options is not None:
            report.update(verify_fit(decoded), gia_bytes=gia.stat().st_size)
            write_json(stage / 'fit.json', report)
            details['fit'] = report
        if path.suffix == '.py' or fit_options is not None:
            write_json(stage / 'model.json', spec)
        parts = [p for e in decoded for p in e['parts']]
        render(triangles(parts, _listed_sizes()), stage / 'preview.png', hero=stage / 'hero.png')
        from model_web import write_html
        write_html(parts, stage / 'preview.html', title='、'.join(e['name'] for e in elements),
                   sizes=_listed_sizes(), meta=[f'{len(parts)} 个零件，{len(elements)} 个元件'])
        (stage / 'IMPORT.md').write_text(
            '# 导入白盒元件\n\n'
            '在千星奇域编辑器的「资产导入导出管理」中加载 model.gia，导入后元件出现在元件库，'
            '可以反复摆放。每个元件以空模型为主体，零件是挂在上面的装饰物。'
            'preview.png 是四个方向的软件草图，hero.png 是大图主视角，preview.html 用浏览器打开可以转动和缩放；'
            '颜色、尺寸和碰撞以编辑器里看到的为准。\n'
            + ('\n拟合详情见 fit.json。多个元件需同原点、同朝向摆放。只有标为 solid 的零件用于碰撞，'
               '请在编辑器中复核通道和承重面。\n' if fit_options is not None else ''),
            encoding='utf-8', newline='\n')
        return finish(stage, {str(path): sha(raw), **assets}, kind='whitebox-element-gia', specification=str(path),
                      elements=[{'name': e['name'], 'parts': len(e['parts'])} for e in elements],
                      part_count=sum(len(e['parts']) for e in elements), **details,
                      coplanar_faces_separated=sum(e.get('coplanar_fixed', 0) for e in elements),
                      checks={'readback': 'passed', 'editor': 'not_checked', 'host': 'not_checked'})


def main(argv=None):
    parser = argparse.ArgumentParser(description='场景：布局、白盒元件建模、像素画和预览')
    commands = parser.add_subparsers(dest='operation', required=True)
    navigation = commands.add_parser('navigation', help='从 GIL 出生点检查地面连通性，输出通行图')
    navigation.add_argument('input')
    navigation.add_argument('--from', dest='start', nargs=3, type=float, metavar=('X', 'Y', 'Z'))
    navigation.add_argument('--to', dest='goals', action='append', nargs=3, type=float, metavar=('X', 'Y', 'Z'))
    navigation.add_argument('--cell', type=float, default=.5)
    navigation.add_argument('--tile', dest='tiles', action='append', nargs=3, type=float, metavar=('X', 'Y', 'Z'))
    navigation.add_argument('--out', required=True)
    build_command = commands.add_parser('build')
    build_command.add_argument('spec')
    build_command.add_argument('--out', required=True)
    catalogue_command = commands.add_parser('catalogue')
    catalogue_command.add_argument('sample')
    catalogue_command.add_argument('--version', required=True)
    catalogue_command.add_argument('--mode', choices=['classic', 'beyond'], required=True)
    catalogue_command.add_argument('--out', required=True)
    preview_command = commands.add_parser('preview')
    preview_command.add_argument('input')
    preview_command.add_argument('--before')
    preview_command.add_argument('--out', required=True)
    diagnostics = commands.add_parser('diagnose', help='检查现有 GIL 的模型、碰撞、路线和负载记录')
    diagnostics.add_argument('input')
    diagnostics.add_argument('--evidence', help='绑定当前关卡摘要的路线、实测模型和负载记录 JSON')
    pixel_command = commands.add_parser('pixel-art')
    pixel_command.add_argument('image')
    pixel_command.add_argument('--out', required=True)
    pixel_command.add_argument('--width', type=int)
    pixel_command.add_argument('--height', type=int)
    pixel_command.add_argument('--scale', type=float, default=0.1)
    pixel_command.add_argument('--plane', choices=['wall', 'floor'], default='wall')
    pixel_command.add_argument('--alpha-threshold', type=int, default=128)
    pixel_command.add_argument('--origin', type=float, nargs=3, default=[0.0, 0.0, 0.0])
    pixel_command.add_argument('--blocks', choices=['palette', 'whitebox'], default='palette')
    pixel_command.add_argument('--colors', type=int)
    unpack_command = commands.add_parser('unpack')
    unpack_command.add_argument('input')
    unpack_command.add_argument('--out', required=True)
    unpack_command.add_argument('--template-id', type=int)
    studio_command = commands.add_parser('studio', help='离线检查和编辑元件零件、颜色与碰撞，另存为模型 JSON 和分层 GLB')
    studio_command.add_argument('input')
    studio_command.add_argument('--out', required=True)
    studio_command.add_argument('--template-id', type=int)
    apply_command = commands.add_parser('studio-apply', help='核对工作台修改并另存关卡副本')
    apply_command.add_argument('input')
    apply_command.add_argument('--edits', required=True)
    apply_command.add_argument('--out', required=True)
    regroup = commands.add_parser('regroup', help='拆分、合并元件或将零件导出为独立静态物件')
    regroup.add_argument('input')
    regroup.add_argument('--out', required=True)
    regroup.add_argument('--entity-id', dest='entities', type=int, action='append', help='按摆放的世界坐标展开，可重复')
    grouping = regroup.add_mutually_exclusive_group(required=True)
    grouping.add_argument('--groups', help='按元件和零件序号选择')
    for option, help_text in [('merge', '合为一个元件'), ('separate', '每个零件一个元件'), ('objects', '输出独立静态物件')]:
        grouping.add_argument('--' + option, action='store_const', const=option, dest='grouping', help=help_text)
    model_command = commands.add_parser('model')
    model_command.add_argument('spec')
    model_command.add_argument('--split', action='store_true', help='在合并文件之外，按元件分别导出并回读每份 GIA')
    model_command.add_argument('--out', required=True)
    fit_command = commands.add_parser('fit', help='将 OBJ、GLB 或彩色体素拟合为白盒元件')
    fit_command.add_argument('input')
    fit_command.add_argument('--out', required=True)
    fit_command.add_argument('--budget', type=int, default=PARTS_PER_ELEMENT, help=f'总零件上限，最多 {FIT_PARTS}')
    fit_command.add_argument('--resolution', type=int, default=48, help='封闭网格长边采样格数，4–96')
    fit_command.add_argument('--tolerance', type=float, default=.04, help='每片外观允许的体素误差，0–0.2，0 只合并方块')
    fit_command.add_argument('--collision', choices=['auto', 'none', 'exact', 'proxy'], default='auto',
                             help='默认只有指定碰撞格，none 全关，exact 全部精确碰撞，proxy 单独合并碰撞盒')
    fit_command.add_argument('--strategy', choices=['auto', 'grid'], default='auto',
                             help='优先识别原始几何并自适应采样，grid 使用固定网格')
    fit_command.add_argument('--max-colliders', type=int, help='实心零件上限')
    fit_command.add_argument('--max-triangles', type=int, help='标准网页预览三角面估算上限')
    fit_command.add_argument('--max-elements', type=int, help='元件总数上限')
    fit_command.add_argument('--native-match', help='按关键词和尺寸匹配整个装饰物，auto 使用输入名称')
    fit_command.add_argument('--surface-colors', action='store_true', help='按表面和 UV 纹理分区保色')
    fit_command.add_argument('--local-curves', action='store_true', help='在相连网格中识别局部曲面')
    lod = commands.add_parser('lod', help='从同原点模型生成远景元件和独立视角误差报告')
    lod.add_argument('input')
    lod.add_argument('--out', required=True)
    lod.add_argument('--budget', type=int, required=True, help='保留的零件总数，实心件必留')
    lod.add_argument('--keep', type=int, nargs='+', default=[], help='额外保护的零件序号，从 1 开始')
    lod.add_argument('--max-loss', type=float, help='允许最差视角丢失的轮廓面积百分比')
    lod.add_argument('--region-m', type=float, nargs=2, metavar=('ENTER', 'LEAVE'),
                     help='额外生成可构建的游戏描述，按进入和离开半径切换近景细节')
    regions = commands.add_parser('regions', help='回放多名玩家经过分区时的远近景切换')
    regions.add_argument('input')
    regions.add_argument('--frames', required=True)
    regions.add_argument('--out', required=True)
    fit_command.add_argument('--obj-materials', action='store_true', help='允许读取 OBJ 同目录 MTL 和贴图')
    prefab_command = commands.add_parser('export-whitebox')
    prefab_command.add_argument('input')
    prefab_command.add_argument('--template-id', required=True,type=int)
    prefab_command.add_argument('--out',required=True)
    args = parser.parse_args(argv)
    if args.operation == 'navigation':
        from miliastra.play.navigation import analyse
        result = analyse(args.input, args.out, args.start, args.goals, args.cell, args.tiles)
    elif args.operation == 'build':
        result = build(args.spec, args.out)
    elif args.operation == 'pixel-art':
        from scene_pixel_art import build as pixel_art
        result = pixel_art(args.image, args.out, width=args.width, height=args.height, scale=args.scale,
                           plane=args.plane, alpha_threshold=args.alpha_threshold, origin=args.origin,
                           blocks_kind=args.blocks, colors=args.colors)
    elif args.operation == 'regroup':
        from miliastra.native.regroup import run as regroup_elements
        result = regroup_elements(args.input, args.out, groups=args.groups, mode=args.grouping, ids=args.entities)
    elif args.operation == 'studio-apply':
        from miliastra.native.studio_gil import save
        result = save(args.input, args.edits, args.out)
    elif args.operation == 'studio':
        from miliastra.native.studio import build as studio
        result = studio(args.input, args.out, args.template_id)
    elif args.operation == 'model':
        result = model(args.spec, args.out, split=args.split)
    elif args.operation == 'fit':
        result = model(args.input, args.out, fit_options={
            'budget': args.budget, 'tolerance': args.tolerance,
            'resolution': args.resolution, 'collision': args.collision, 'strategy': args.strategy,
            'max_colliders': args.max_colliders, 'max_triangles': args.max_triangles,
            'max_elements': args.max_elements, 'native_match': args.native_match,
            'obj_materials': args.obj_materials, 'surface_colors': args.surface_colors,
            'local_curves': args.local_curves})
    elif args.operation == 'lod':
        from miliastra.native.lod import distant_model
        result = distant_model(args.input, args.out, args.budget, args.keep, args.max_loss, args.region_m)
    elif args.operation == 'regions':
        from miliastra.native.scene_load import replay
        result = replay(args.input, args.frames, args.out)
    elif args.operation == 'diagnose':
        from miliastra.native.scene_diagnostics import diagnose
        result = diagnose(args.input, args.evidence)
    elif args.operation == 'unpack':
        result = unpack(args.input, args.out, args.template_id)
    elif args.operation == 'catalogue':
        result = capture_catalogue(args.sample, args.out, args.version, args.mode)
    elif args.operation == 'preview':
        from scene_preview import preview as preview_scene
        result = preview_scene(args.input, args.out, before=args.before)
    else:
        result = export_whitebox(args.input,args.template_id,args.out)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0
