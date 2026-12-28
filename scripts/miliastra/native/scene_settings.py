"""Read and edit scoped native camera, preset point, terrain and environment records."""
import struct

from authoring_io import DiagnosticError, schema
from level_authoring import flt, integer, msg, set_section, text
from level_inventory import container, fields, unique, vals
from miliastra.native.core import get, replace_message
from miliastra.native.scene import encode_vector, read_vector, singular, spatial_objects, typed_record, vector
from miliastra.native.scene_edits import patch_fields, patch_vectors, select_record

TERRAIN_MATERIALS = {'grass': 0, 'tile': 1, 'sand': 2, 'stone_wall': 4, 'snow': 5}
STRAIGHT_SLOPES = {'flat': 0, '+z': 16, '+x': 17, '-z': 18, '-x': 19}
CELL_METRES = 5
LAYER_METRES = 2.5
SCENE_PRESETS = (100, 500, 1000)


def scene_preset(value):
    if type(value) is not int or value not in SCENE_PRESETS:
        raise ValueError('scene_size_m 须为场景生效范围的边长，支持 100、500 或 1000 米')
    return value


def preset_box(side):
    return {'size_m': [scene_preset(side)] * 3, 'center_m': [0, 0, 0]}


def _is_preset(box):
    return (box is not None and box['center_m'] == [0, 0, 0]
            and any(box['size_m'] == [s] * 3 for s in SCENE_PRESETS))


def scene_box(root):
    """Read the scene bounds, independent of the terrain cells in section 7."""
    level = singular(root, 11, default=b'')
    config = fields(singular(fields(level), 1, default=b''))
    size = singular(config, 1)
    if size is None:
        return None
    axes = read_vector(size, require_axes=True)
    if min(axes) <= 0:
        raise ValueError('场景生效范围的边长无效')
    return {'size_m': axes, 'center_m': read_vector(singular(config, 2, default=b''))}


def set_scene_size(data, side):
    side = scene_preset(side)
    _, root = container(data)
    box = scene_box(root)
    if not _is_preset(box):
        raise ValueError('保留现有关卡的自定义场景范围，请在编辑器中调整')
    level = unique(root, 11)
    config = get(level, 1)
    changed = patch_vectors(config, {1: [side]*3})
    result = set_section(data, 11, replace_message(level, 1, config, changed))
    if scene_box(container(result)[1]) != {**box, 'size_m': [side]*3}:
        raise ValueError('场景生效范围回读不一致')
    return result


def range_report(box, placements, points, *, extents=None, terrain=()):
    """Check world placements and player starts, with optional verified outer bounds."""
    if box is None:
        return {'status': 'unknown'}
    checked = [('entity', ident, name, xyz, (extents or {}).get(ident)) for ident, name, xyz in placements]
    checked.extend(('spawn', p['point_id'], p['name'], p['position_m'], None) for p in points if p['spawn'])
    positions = len(checked)
    checked.extend(('terrain', t['id'], t['name'], t['min_m'], t) for t in terrain)
    outside, uncertain = [], []
    required = 0

    def distances(low, high):
        # Tiny rotation roundoff at an exact boundary must not jump to the next preset.
        result = [max(abs(a-c), abs(b-c)) for a, b, c in zip(low, high, box['center_m'])]
        return [s/2 if abs(d - s/2) < 1e-9 else d for d, s in zip(result, box['size_m'])]

    def excess(distance):
        return [max(d - side / 2, 0) for d, side in zip(distance, box['size_m'])]

    for kind, ident, name, pos, edge in checked:
        distance = distances(edge['min_m'], edge['max_m']) if edge else distances(pos, pos)
        required = max(required, 2 * max(distance))
        where = {'kind': kind, 'id': ident, 'name': name, 'position_m': pos}
        if edge:
            unknown = {k: edge[k] for k in ('unknown_models', 'unknown_motion') if k in edge}
            if 'sweep' in edge and any(excess(distances(*edge['sweep']))):
                unknown['possible_sweep_m'] = edge['sweep']
            if unknown:
                uncertain.append({**where, **unknown})
        if any(over := excess(distance)):
            extent = {k: edge[k] for k in ('min_m', 'max_m', 'motion') if k in edge} if edge else {}
            outside.append({**where, **extent, 'excess_m': over})
    return {**box, 'status': 'outside' if outside else 'partial' if uncertain else 'inside', 'checked': positions,
            **({'checked_parts': sum(e['parts'] for e in extents.values())} if extents is not None else {}),
            **({'terrain': terrain} if terrain else {}), **({'uncertain': uncertain} if uncertain else {}),
            'required_side_m': required, 'recommended_side_m': next((s for s in SCENE_PRESETS if s >= required), None),
            'outside': outside}


def level_range(data):
    from miliastra.native.scene_bounds import entity_extents
    header, root = container(data)
    box = scene_box(root)
    if box is None:
        return {'status': 'unknown'}
    unresolved = []
    objects = spatial_objects(header, root, unresolved, creatures=True)
    placements = ((ident, o['name'], o['transform']['position_m'])
                  for (kind, ident), o in objects.items() if kind == 'entity')
    terrain = []
    for section in vals(root, 7):
        try:
            for record in vals(fields(section), 1):
                grid = terrain_settings(record)
                cells = [c for c in grid['cells'] if c['layers'] or c['water_layers']]
                if not cells:
                    continue
                x, z = zip(*(c['center_xz_m'] for c in cells))
                half = CELL_METRES / 2
                top = max(c['water_top_m'] if c['water_layers'] else c['top_m'] for c in cells)
                terrain.append({'id': grid['terrain_id'], 'name': grid['name'], 'cells': len(cells),
                                'min_m': [min(x) - half, grid['origin_m'][1], min(z) - half],
                                'max_m': [max(x) + half, top, max(z) + half]})
        except ValueError as exc:
            unresolved.append({'section': 7, 'error': str(exc)})
    level = unique(root, 11)
    points = scene_points(level)
    for ident in sorted(spawn_references(level) - {p['point_id'] for p in points}, key=str):
        unresolved.append({'section': 11, 'id': ident, 'error': '出生点引用缺少坐标记录'})
    result = range_report(box, placements, points,
                          extents=entity_extents(root, objects), terrain=terrain)
    missing = [row for row in unresolved if row.get('section') in (5, 7, 11)
               or row.get('section') == 27 and row.get('owner_section') != 4]
    if missing:
        result['unresolved'] = missing
        if not result['outside']:
            result['status'] = 'partial'
    return result


def fit_scene_range(data, *, auto=True, previous=None):
    """Grow a generated preset, never resize terrain, relocate entities or rewrite a custom box."""
    report = level_range(data)
    outside = report.get('outside', [])
    if not outside:
        return data, report
    if previous is not None:
        # Unrelated edits must not rewrite a pre-existing layout or newly reject it.
        before = level_range(previous)
        def geometry(row):
            return row['position_m'], row.get('min_m'), row.get('max_m')

        prior = {(r['kind'], r['id']): geometry(r) for r in before.get('outside', [])}
        if (before.get('size_m') == report['size_m'] and before.get('center_m') == report['center_m']
                and all(prior.get((r['kind'], r['id'])) == geometry(r) for r in outside)):
            return data, report
        if not _is_preset(report):
            # A range the creator set in the editor is theirs; how its box lies is not fully read yet, so it is kept and not judged.
            return data, {**report, 'status': 'custom_kept'}
    target = report['recommended_side_m']
    if auto and target and _is_preset(report):
        data = set_scene_size(data, target)
        verified = level_range(data)
        if verified['outside'] or verified['checked'] != report['checked']:
            raise ValueError('场景范围调整后的布设回读不一致')
        return data, {**verified, 'expanded_from_m': report['size_m']}
    first = max(outside, key=lambda row: max(row['excess_m']))
    hint = (f'可选 {target} 米档' if target else
            f"当前中心至少需要 {report['required_side_m']:g} 米，超过已支持的 1000 米预设，请调整布局或在编辑器中设置自定义范围")
    raise DiagnosticError('scene.out_of_range',
                          f"有 {len(outside)} 处超出场景生效范围，{first['name']}（{first['id']}）位于 {first['position_m']}，{hint}",
                          scene_range=report)


def single_float(data, number):
    raw = get(data, number, 5)
    return None if raw is None else struct.unpack('<f', raw)[0]


def camera_settings(record):
    body = get(record, 2, default=b'')
    return {
        'camera_id': get(record, 1, 0),
        'name': get(body, 1, default=b'').decode('utf-8'),
        'mode': get(body, 12, 0, 0),
        'distance_m': single_float(body, 2),
        'fov_deg': single_float(body, 3),
        'min_distance_m': single_float(body, 5),
        'max_distance_m': single_float(body, 6),
    }


def set_scene_camera(data, op):
    schema(op, ('op', 'camera_id', 'distance_m', 'fov_deg'), ('op', 'camera_id'))
    if not any(name in op for name in ('distance_m', 'fov_deg')):
        raise ValueError('Provide distance_m or fov_deg')
    _, root = container(data)
    section = unique(root, 18, default=b'')
    record = select_record(section, 1, op['camera_id'], 'Camera template')
    before = camera_settings(record)
    if not before['name'] or before['mode'] not in (0, 2) or before['distance_m'] is None or before['fov_deg'] is None:
        raise ValueError('Unsupported existing camera template')
    updates = {}
    if 'distance_m' in op:
        distance = vector([op['distance_m'], 1, 1], 'Camera distance', positive=True)[0]
        old, near, far = (before[k] for k in ('distance_m', 'min_distance_m', 'max_distance_m'))
        if far != old or near is None or old <= 0 or not 0 < near <= far:
            raise ValueError('Uncalibrated camera distance and zoom range')
        if near == far:
            updates[5] = (5, distance)
        elif distance < near:
            raise ValueError('Camera distance cannot be less than its existing zoom minimum')
        updates.update({2: (5, distance), 6: (5, distance)})
    if 'fov_deg' in op:
        fov = vector([op['fov_deg'], 1, 1], 'Camera FOV', positive=True)[0]
        if not 0 < fov < 180:
            raise ValueError('Camera FOV must be between 0 and 180 degrees')
        updates[3] = (5, fov)
    body = patch_fields(get(record, 2), updates)
    changed = patch_fields(record, {2: (2, body)})
    return set_section(data, 18, replace_message(section, 1, record, changed)), {
        'before': before, 'after': camera_settings(changed),
    }


def point_settings(record, spawns):
    ident = get(record, 1, 0)
    return {
        'point_id': ident, 'name': get(record, 501, default=b'').decode('utf-8'),
        'position_m': read_vector(get(record, 2, default=b'')),
        'rotation_deg': read_vector(get(record, 3, default=b'')),
        'spawn': ident in spawns,
    }


def spawn_references(section):
    return {get(entry, 2, 0) for entry in vals(fields(get(section, 3, default=b'')), 2)}


def scene_points(level):
    spawns = spawn_references(level)
    return [point_settings(r, spawns) for r in vals(fields(get(level, 5, default=b'')), 1)]


def add_scene_points(data, op):
    schema(op, ('op', 'points'), ('op', 'points'))
    if not isinstance(op['points'], list) or not op['points']:
        raise ValueError('Provide at least one preset point')
    _, root = container(data)
    section = unique(root, 11)
    if section is None:
        raise ValueError('Calibrated level settings section required')
    points = get(section, 5, default=b'')
    spawns = spawn_references(section)
    existing = [point_settings(p, spawns) for p in vals(fields(points), 1)]
    ids = {p['point_id'] for p in existing}
    if len(ids) != len(existing) or None in ids or not spawns.issubset(ids):
        raise ValueError('Preset point identities or spawn references are inconsistent')
    names = {p['name'] for p in existing}
    records = []
    created = []
    next_id = max({0x40000000, *ids}) + 1
    for point in op['points']:
        schema(point, ('point_id', 'name', 'position_m', 'rotation_deg'), ('name', 'position_m'))
        name = point['name']
        if not isinstance(name, str) or not name.strip() or '\0' in name or name in names:
            raise ValueError('Preset point name must be unique and nonempty')
        while next_id in ids:
            next_id += 1
        ident = point.get('point_id', next_id)
        if type(ident) is not int or not 0x40000001 <= ident < 0x40400000 or ident in ids:
            raise ValueError('Preset point ID is already used or outside the calibrated range')
        ids.add(ident)
        names.add(name)
        position = vector(point['position_m'], 'Preset point position')
        rotation = vector(point.get('rotation_deg', [0, 0, 0]), 'Preset point rotation')
        record = (integer(1, ident) + msg(2, encode_vector(position)) + msg(3, encode_vector(rotation))
                  + text(501, name) + integer(502, 1))
        records.append(msg(1, record))
        created.append(point_settings(record, spawns))
    result = patch_fields(section, {5: (2, points + b''.join(records))})
    return set_section(data, 11, result), {'points': created}


def set_scene_point(data, op):
    schema(op, ('op', 'point_id', 'position_m', 'rotation_deg'), ('op', 'point_id'))
    changes = {number: vector(op[key], key) for key, number in (('position_m', 2), ('rotation_deg', 3)) if key in op}
    if not changes:
        raise ValueError('Provide position_m or rotation_deg for the preset point')
    _, root = container(data)
    section = unique(root, 11, default=b'')
    points = get(section, 5, default=b'')
    target = select_record(points, 1, op['point_id'], 'Preset point')
    spawns = spawn_references(section)
    before = point_settings(target, spawns)
    if not before['name'] or get(target, 502, 0) != 1:
        raise ValueError('Uncalibrated preset point record')
    updated = patch_vectors(target, changes)
    result = patch_fields(section, {5: (2, replace_message(points, 1, target, updated))})
    return set_section(data, 11, result), {'before': before, 'after': point_settings(updated, spawns)}


def terrain_header(record):
    origin = get(get(record, 3, default=b''), 1)
    if origin is None:
        raise ValueError('Terrain origin absent')
    return {
        'terrain_id': get(record, 1, 0),
        'name': get(get(record, 2, default=b''), 1, default=b'').decode('utf-8'),
        'origin_m': read_vector(origin), 'cell_m': CELL_METRES, 'layer_m': LAYER_METRES,
    }


def terrain_cell(raw, origin):
    cell = fields(raw)
    ident = unique(cell, 1, 0)
    if ident is None or not 0 <= ident <= 0xffffffff:
        raise ValueError('Invalid terrain cell index')
    x, z = ident & 0xffff, ident >> 16
    layers, material, water, path, slope = (unique(cell, number, 0, 0) for number in range(2, 7))
    return {
        'index': [x, z], 'center_xz_m': [origin[0] + CELL_METRES*x, origin[2] + CELL_METRES*z],
        'top_m': origin[1] + LAYER_METRES*layers, 'layers': layers, 'material': material,
        'water_layers': water, 'water_top_m': origin[1] + LAYER_METRES*(layers+water) if water else None,
        'path': path == 1, 'slope': slope,
    }


def terrain_settings(record):
    info = terrain_header(record)
    cells = [terrain_cell(raw, info['origin_m']) for raw in vals(fields(record), 4)]
    if len({tuple(cell['index']) for cell in cells}) != len(cells):
        raise ValueError('Ambiguous terrain cell indices')
    return {**info, 'cells': cells}


def set_terrain_cells(data, op):
    schema(op, ('op', 'terrain_id', 'version', 'mode', 'cells'), ('op', 'terrain_id', 'version', 'mode', 'cells'))
    if (op['version'], op['mode']) != ('7.2', 'beyond'):
        raise ValueError('Terrain writes support platform 7.2 in beyond mode')
    if not isinstance(op['cells'], list) or not op['cells']:
        raise ValueError('Provide a nonempty terrain change list')
    _, root = container(data)
    section = unique(root, 7, default=b'')
    record = select_record(section, 1, op['terrain_id'], 'Terrain')
    terrain = terrain_settings(record)
    current = {tuple(cell['index']): cell for cell in terrain['cells']}
    edits = {}
    for box in op['cells']:
        schema(box, ('index', 'to', 'layers', 'material', 'water_layers', 'path', 'slope'), ('index',))
        start, end = box['index'], box.get('to', box['index'])
        if any(not isinstance(pair, list) or len(pair) != 2 or
               any(type(i) is not int or not 0 <= i <= 0xffff for i in pair) for pair in (start, end)):
            raise ValueError('Cell index must be [X, Z] integers')
        (x0, x1), (z0, z1) = (sorted(axis) for axis in zip(start, end))
        if (x1-x0+1) * (z1-z0+1) > len(current):
            raise ValueError('Terrain edit extends past existing cells')
        changes = {}
        for key, number in (('layers', 2), ('water_layers', 4)):
            if key in box:
                if type(box[key]) is not int or not 0 <= box[key] <= 20:
                    raise ValueError('Terrain layer counts must be integers between 0 and 20')
                changes[number] = (0, box[key] or None)
        if 'material' in box:
            material = box['material']
            if not isinstance(material, str) or material not in TERRAIN_MATERIALS:
                raise ValueError('Uncalibrated terrain material')
            changes[3] = (0, TERRAIN_MATERIALS[material] or None)
        if 'path' in box:
            if type(box['path']) is not bool:
                raise ValueError('Terrain path must be boolean')
            changes[5] = (0, 1 if box['path'] else None)
        if 'slope' in box:
            slope = box['slope']
            if not isinstance(slope, str) or slope not in STRAIGHT_SLOPES:
                raise ValueError('Choose flat or a calibrated straight slope axis')
            changes[6] = (0, STRAIGHT_SLOPES[slope] or None)
        if not changes:
            raise ValueError('Specify a terrain cell change')
        for x in range(x0, x1+1):
            for z in range(z0, z1+1):
                key = (x, z)
                cell = current.get(key)
                if cell is None or key in edits:
                    raise ValueError('Terrain cells must exist and be selected once: ' + str(key))
                layer_count = box.get('layers', cell['layers'])
                water = box.get('water_layers', cell['water_layers'])
                slope = changes.get(6, (0, cell['slope']))[1] or 0
                road = box.get('path', cell['path'])
                if (not 1 <= layer_count+water <= 20 or cell['slope'] not in STRAIGHT_SLOPES.values()
                        or water and (road or slope) or slope and (road or layer_count < 2)):
                    raise ValueError('Unsupported combination of terrain layers, water, road and slope')
                edits[key] = changes
    output = []
    changes = []
    for number, wire, raw, encoded in fields(record):
        if number == 4 and wire == 2:
            before = terrain_cell(raw, terrain['origin_m'])
            patch = edits.get(tuple(before['index']))
            if patch is not None:
                changed = patch_fields(raw, patch)
                changes.append({'before': before, 'after': terrain_cell(changed, terrain['origin_m'])})
                encoded = msg(4, changed) if changed != raw else encoded
        output.append(encoded)
    newer = b''.join(output)
    return set_section(data, 7, replace_message(section, 1, record, newer)), {
        'terrain_id': op['terrain_id'], 'cells': changes, 'navigation': 'not_checked',
    }


def environment_settings(record):
    block = typed_record(record, 4, 70)
    body = get(get(block or b'', 75, default=b''), 1, default=b'')
    sky = get(body, 1, default=b'')
    name = get(get(typed_record(record, 4, 1) or b'', 11, default=b''), 1, default=b'')
    curved = any(24 <= n <= 57 and w == 2 for n, w, _, _ in fields(sky))
    lights = [get(raw, 2, 0) for raw in vals(fields(get(body, 2, default=b'')), 1)]
    return {
        'environment_id': get(record, 1, 0), 'name': name.decode('utf-8'),
        'hour': get(sky, 58 if curved else 6, 0, 0),
        'curves': curved, 'light_ids': lights,
    }


def light_payload(record):
    block = typed_record(record, 4, 69)
    wrapper = get(block or b'', 74, default=b'')
    bundle = get(wrapper, 1, default=b'')
    point = get(bundle, 1, default=b'')
    settings = get(point, 51, default=b'')
    if get(record, 2, 0) != 27 or get(settings, 1, 0) != 3 or get(point, 52) is not None:
        return None
    return block, wrapper, bundle, point, settings


def light_settings(record):
    payload = light_payload(record)
    if payload is None:
        return None
    _, _, _, point, settings = payload
    name = get(get(typed_record(record, 4, 1) or b'', 11, default=b''), 1, default=b'')
    return {
        'light_id': get(record, 1, 0), 'name': name.decode('utf-8'),
        'position_m': read_vector(get(point, 3, default=b'')), 'range_m': single_float(point, 2),
        'radius_m': single_float(settings, 2), 'intensity': single_float(settings, 3),
    }


def set_point_light(data, op):
    values = {'range_m': 2, 'radius_m': 2, 'intensity': 3}
    schema(op, ('op', 'light_id', 'position_m', *values), ('op', 'light_id'))
    if not any(key in op for key in ('position_m', *values)):
        raise ValueError('Provide a point light change')
    _, root = container(data)
    section = unique(root, 15, default=b'')
    record = select_record(section, 1, op['light_id'], 'Point light')
    payload = light_payload(record)
    if payload is None:
        raise ValueError('Uncalibrated point light')
    before = light_settings(record)
    block, wrapper, bundle, point, settings = payload
    numbers = {}
    for key in values:
        if key in op:
            number = vector([op[key], 0, 0], key)[0]
            if number < 0 or (key != 'intensity' and number == 0):
                raise ValueError('Point light requires nonnegative intensity and positive distances')
            numbers[key] = number
    settings = patch_fields(settings, {values[key]: (5, number) for key, number in numbers.items() if key != 'range_m'})
    updates = {51: (2, settings)}
    if 'range_m' in numbers:
        updates[2] = (5, numbers['range_m'])
    point = patch_fields(point, updates)
    if 'position_m' in op:
        point = patch_vectors(point, {3: vector(op['position_m'], 'Point light position')})
    bundle = patch_fields(bundle, {1: (2, point)})
    wrapper = patch_fields(wrapper, {1: (2, bundle)})
    newer = replace_message(record, 4, block, patch_fields(block, {74: (2, wrapper)}))
    return set_section(data, 15, replace_message(section, 1, record, newer)), {
        'before': before, 'after': light_settings(newer),
    }


def add_point_light(data, op):
    from miliastra.native.gameplay import config_name,config_payload,config_record,config_records,name_value,next_config_id,number,replace_payload
    from miliastra.native.scene_edits import append_library_entries
    schema(op, ('op','environment_id','name','position_m','radius_m','range_m','intensity'),
           ('op','name','position_m'))
    _, root = container(data)
    section,library = unique(root,15,default=b''),unique(root,6)
    if library is None:raise ValueError('Light creation requires a native resource library')
    skies = [r for r in config_records(section) if get(r,2,0)==26]
    if not skies:raise ValueError('The level has no sky to put a light under')
    sky = config_record(section,op['environment_id'],26) if 'environment_id' in op else skies[0]
    _,_,body = config_payload(sky,70,75)
    listing = get(body,2,default=b'')
    names = {config_name(r) for r in config_records(section) if get(r,2,0)==27}
    name = name_value(op['name'])
    if name in names:raise ValueError('Point light name must be unique')
    position = vector(op['position_m'],'Point light position')
    radius = number(op.get('radius_m',10),'Light radius')
    visibility = number(op.get('range_m',100),'Light range')
    intensity = number(op.get('intensity',3),'Light intensity')
    if radius<=0 or visibility<=0:raise ValueError('Point light range and radius must be positive')
    ident = next_config_id(section,1182793728)
    new_light = integer(1,ident)+integer(2,27)+msg(4,integer(1,1)+msg(11,text(1,name)))
    effect = integer(1,3)+flt(2,radius)+flt(3,intensity)
    point = flt(2,visibility)+msg(3,encode_vector(position))+msg(4)+msg(51,effect)
    new_light += msg(4,integer(1,69)+msg(74,msg(1,msg(1,point)+integer(2,1))))
    slot = max((get(r,1,0,0) for r in vals(fields(listing),1)),default=0)+1
    linked = listing+msg(1,integer(1,slot)+integer(2,ident))
    updated = replace_payload(sky,70,75,patch_fields(body,{2:(2,linked)}))
    section = replace_message(section,1,sky,updated)+msg(1,new_light)
    data = set_section(data,15,section)
    return set_section(data,6,append_library_entries(library,55,5300,[ident],create=True)), {
        'environment_id':get(sky,1,0),'light':light_settings(new_light)}


def inspect_settings(root):
    level = unique(root, 11, default=b'')
    shared = vals(fields(unique(root, 15, default=b'')), 1)
    return {
        'cameras': [camera_settings(r) for r in vals(fields(unique(root, 18, default=b'')), 1)],
        'points': scene_points(level),
        'terrains': [terrain_settings(r) for r in vals(fields(unique(root, 7, default=b'')), 1)],
        'environments': [environment_settings(r) for r in shared if get(r, 2, 0) == 26],
        'point_lights': [report for r in shared if get(r, 2, 0) == 27 and (report := light_settings(r))],
    }


SETTINGS_EDITS = {fn.__name__: fn for fn in (
    set_scene_camera, set_scene_point, add_scene_points, set_terrain_cells, set_point_light,
    add_point_light,
)}
