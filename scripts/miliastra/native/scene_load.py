"""Expand opt-in scenery and account for actual placed parts, independent of template reuse."""
from collections import Counter, defaultdict
import json
from math import floor
from pathlib import Path

from authoring_io import finish, output_directory, read_json, schema, sha, write_json
from model_preview import _rotate, compose
from .scene import vector


def static_parts(objects, elements):
    """Materialize only explicitly chosen, non-interactive decorations. No parent scale."""
    from scene_authoring import _part_spec
    result, keys = [], set()
    for obj in objects:
        if not isinstance(obj, dict) or 'placement' not in obj:
            result.append(obj)
            continue
        schema(obj, ('key', 'name', 'model', 'placement', 'position_m', 'rotation_deg'),
               ('key', 'name', 'model', 'placement', 'position_m'))
        if obj['placement'] != 'static' or not all(isinstance(obj[k], str) and obj[k].strip()
                                                    for k in ('key', 'name', 'model')):
            raise ValueError('静态拆分须指定模型和 placement 为 static')
        key = obj['key']
        if key in keys or obj['model'] not in (elements or {}):
            raise ValueError('重复的静态实例或未知元件：' + key)
        keys.add(key)
        element = elements[obj['model']]
        if element['host_solid'] or any(p['solid'] for p in element['parts']):
            raise ValueError('静态拆分仅限无碰撞的纯布景：' + key)
        pos = vector(obj['position_m'], key)
        rot = vector(obj.get('rotation_deg', [0]*3), key)
        for i, part in enumerate(element['parts'], 1):
            offset = _rotate(part['position_m'], rot)
            result.append(dict(_part_spec(part), key=f'{key}.{i}', name=f"{obj['name']} {i}",
                               rotation_deg=compose(rot, part['rotation_deg']),
                               position_m=[a+b for a, b in zip(pos, offset)]))
            if len(result) > 3000:
                raise ValueError('静态拆分后场景超过 3000 个物件，请保留部分元件实例')
    if keys and (len(result) > 3000 or any(row['key'] in keys for row in result)):
        raise ValueError('静态拆分后场景过大或有重名物件')
    return result


def validate_members(regions, instances, elements):
    from .region_switch import validate_regions
    for region in validate_regions(regions):
        for key in region['near'] + region['far']:
            item = instances.get(key)
            if not item or 'motion' in item:
                raise ValueError('分区只能切换没有运动的元件实例：' + key)
            element = elements[item['model']]
            if element['host_solid'] or any(p['solid'] for p in element['parts']):
                raise ValueError('分区不能切换有碰撞的物件：' + key)


def load_report(layout, instances, elements, regions):
    """Inventory, not a prediction of native runtime load. Count centers exactly once."""
    costs, cells, models = {}, defaultdict(Counter), Counter()

    def account(key, kind, parts, parent=None):
        row = Counter({kind: 1, 'parts': len(parts)})
        for p in parts:
            center = p['position_m']
            if parent:
                rotated = _rotate(center, parent['rotation_deg'])
                center = [v+x for v, x in zip(parent['position_m'], rotated)]
            cell = cells[(floor(center[0]/50), floor(center[2]/50))]
            cell['parts'] += 1
            if p.get('solid') is not False:
                label = 'solid' if 'solid' in p else 'default_collision'
                row[label] += 1
                cell[label] += 1
        costs[key] = row

    for key, obj in layout:
        account(key, 'static', [obj])
    for key, obj in instances.items():
        models[obj['model']] += 1
        account(key, 'moving' if 'motion' in obj else 'instances', elements[obj['model']]['parts'], obj)

    def total(keys):
        result = Counter()
        for key in keys:
            result.update(costs[key])
        return dict(result)

    switchable = {k for r in regions for k in r['near'] + r['far']}
    return {'schema': 1, 'placed': total(costs), 'persistent': total(sorted(costs.keys() - switchable)),
            'templates': [{'key': key, 'copies': copies, 'expanded_parts': copies*len(elements[key]['parts'])}
                          for key, copies in sorted(models.items())],
            'regions': [{'key': r['key'], 'near': total(r['near']), 'far': total(r['far'])} for r in regions],
            'cell_size_m': 50,
            'cells': [{'min_xz_m': [x*50, z*50], **row} for (x, z), row in
                      sorted(cells.items(), key=lambda item: (-item[1]['parts'], item[0]))]}


def replay(path, frames, out):
    from scene_authoring import scene_elements, scene_spec, static_layout
    from .region_switch import switch_plan
    path = Path(path).resolve()
    if 'builder' in read_json(path):
        raise ValueError('区域回放请使用展开后的 JSON 布局')
    spec, inputs = scene_spec(path)
    elements, instances = scene_elements(path, spec, inputs, draft=True), {}
    static_layout(path, spec, inputs, draft=True, elements=elements, instances=instances)
    if not spec.get('regions'):
        raise ValueError('布局没有 regions')
    frames = Path(frames).resolve()
    raw = frames.read_bytes()
    inputs[str(frames)] = sha(raw)
    plan = switch_plan(spec['regions'], json.loads(raw.decode('utf-8-sig')))
    with output_directory(out) as stage:
        write_json(stage / 'switches.json', plan)
        return finish(stage, inputs, kind='scene-regions', frames=len(plan['frames']),
                      checks={'editor': 'not_checked', 'host': 'not_checked'})
