"""Check paths in a saved GIL. Keep geometry, supplied observations and runtime claims separate."""
from collections import Counter, defaultdict
from dataclasses import dataclass
import json
from math import isfinite
from pathlib import Path

from authoring_io import canonical, schema, sha
from level_authoring import editor_record_from_root
from level_inventory import container, fields, vals
from miliastra.play.ground import FOOT
from model_preview import _rotate
from .model_gia import SHAPES
from .scene import GIL_HEADER, spatial_objects, vector
from .scene_bounds import entity_extents
from .scene_settings import CELL_METRES, _is_preset, level_range, terrain_settings
from .spawn import BOX, HEIGHT, RADIUS, SOLE, STEP, solid
from .world import WHITEBOX, read_world, world_parts


def _text(value):
    return isinstance(value, str) and bool(value.strip())


def _loads(rows, entities):
    """Compare like metrics only. The editor's regions do not correspond to our inventory grid."""
    peaks, over = {}, []
    for i, row in enumerate(rows):
        required = ('kind', 'metric', 'unit', 'value', 'limit')
        schema(row, (*required, 'position_m', 'direction', 'time_s', 'entity_ids'), required)
        key = row['kind'], row['metric'], row['unit']
        if key[0] not in ('static', 'client', 'server') or not all(map(_text, key)):
            raise ValueError('负载记录须注明 static、client 或 server、指标及单位')
        for k in ('value', 'limit', 'time_s'):
            n = row.get(k, 0)
            if type(n) not in (float, int) or not 0 <= n <= 1e308:
                raise ValueError('负载数值和时间须为有限非负数')
        if row['limit'] == 0 or not isfinite(ratio := row['value'] / row['limit']):
            raise ValueError('负载上限须为正数，且比值须可计算')
        if 'position_m' in row:
            vector(row['position_m'], 'position_m')
        if 'direction' in row and not any(vector(row['direction'], 'direction')):
            raise ValueError('direction 需要非零的方向向量')
        ids = row.get('entity_ids', [])
        if not isinstance(ids, list) or any(type(k) is not int or k not in entities for k in ids):
            raise ValueError('负载记录的 entity_ids 需要本关卡的实体编号')
        sample = {**row, 'sample': i, 'ratio': ratio}
        if key not in peaks or peaks[key]['ratio'] < ratio:
            peaks[key] = sample
        if row['value'] > row['limit']:
            over.append(sample)
    return {'source': 'caller_report' if rows else 'not_supplied', 'samples': len(rows),
            'peaks': sorted(peaks.values(), key=lambda r: -r['ratio']),
            'over_limit': sorted(over, key=lambda r: -r['ratio'])}


def _models(parts, observations, version):
    from resource_catalogue import catalogue
    switches = defaultdict(Counter)
    for p in parts:
        key = {True: 'on', False: 'off', None: 'unknown'}[p['solid']]
        switches[p['template_id']][key] += 1
    indexed = {k: {'template_id': k, 'instance_switches': dict(switches[k]),
                   'collision_geometry': 'whitebox' if k in WHITEBOX else 'unknown'} for k in sorted(switches)}
    if switches.keys() - WHITEBOX and version in ('7.1', '7.2', '7.3'):
        for model in catalogue(version, include_model_candidates=True)['resources']:
            if model['type'] != 'model' or model['id'] not in indexed or model['id'] in WHITEBOX:
                continue
            entry = indexed[model['id']]
            entry.update(name=model['name'], catalogue_size_m=model['dimensions'])
            if bounds := model.get('bounds'):
                entry['third_party_bounds'] = bounds
                entry['size_conflict'] = any(abs(n) > .001 for n in bounds['delta_from_catalogue_m'] or ())
            if witness := model.get('collision', {}).get('instance_observation'):
                entry['reference_instance'] = witness
    for row in observations:
        schema(row, ('template_id', 'method', 'size_m', 'collision_boxes'), ('template_id', 'method'))
        key = row['template_id']
        if type(key) is not int or key not in indexed or key in WHITEBOX or 'caller_measurement' in indexed[key]:
            raise ValueError('请为本关卡已摆放的非白盒模型提交单条测量记录')
        if not _text(row['method']) or not ('size_m' in row or 'collision_boxes' in row):
            raise ValueError('需要测量方法和尺寸或碰撞盒')
        measured = {'method': row['method']}
        if 'size_m' in row:
            size = measured['size_m'] = vector(row['size_m'], 'size_m', positive=True)
            if listed := indexed[key].get('catalogue_size_m'):
                measured['delta_from_catalogue_m'] = [round(a-b, 6) for a, b in zip(size, listed)]
        if 'collision_boxes' in row:
            if not isinstance(row['collision_boxes'], list) or not row['collision_boxes']:
                raise ValueError('需要至少一个局部碰撞盒')
            boxes = measured['collision_boxes'] = []
            for b in row['collision_boxes']:
                schema(b, ('center_m', 'size_m'), ('center_m', 'size_m'))
                boxes.append({'center_m': vector(b['center_m'], 'center_m'),
                              'size_m': vector(b['size_m'], 'size_m', positive=True)})
            indexed[key]['collision_geometry'] = 'caller_boxes'
        indexed[key]['caller_measurement'] = measured
    return indexed


@dataclass
class Surface:
    """Footprint in XZ, height interval in Y. Unknown shapes only raise review flags."""
    source: dict
    low: float
    high: float
    axes: tuple
    uncertain: str = ''

    def interval(self, start, end, offset=(0., 0.), margin=0.):
        """Clip the entire segment so a narrow seam between two samples is still visible."""
        near, far = 0., 1.
        for a, b, center, half in self.axes:
            d = (start[0]+offset[0])*a + (start[2]+offset[1])*b - center
            v = (end[0]-start[0])*a + (end[2]-start[2])*b
            w = half + margin
            if v == 0:
                if abs(d) > w + 1e-7:
                    return None
                continue
            enter, leave = sorted(((-w-d)/v, (w-d)/v))
            near, far = max(near, enter), min(far, leave)
            if near >= far:
                return None
        return near, far


def _bounds(source, low, high, uncertain=''):
    return Surface(source, low[1], high[1], ((1, 0, (low[0]+high[0])/2, (high[0]-low[0])/2),
                                             (0, 1, (low[2]+high[2])/2, (high[2]-low[2])/2)), uncertain)


def _geometry(part, source, uncertain):
    if part['template_id'] == SHAPES['plane']:
        part = {**part, 'scale': [part['scale'][0], 0., part['scale'][2]]}
    _, shape, pos, axes, scale, lo, hi = solid(part)
    plane = tuple((x, z, x*pos[0]+z*pos[2], s/2) for (x, y, z), s in zip(axes, scale) if abs(y) < 1e-7)
    if len(plane) == 2 and (shape == BOX or shape == SHAPES['plane'] and abs(axes[1][1]) > 1-1e-9):
        return Surface(source, lo[1], hi[1], plane, uncertain)
    return _bounds(source, lo, hi, uncertain or 'unknown_surface')


def _terrain(root):
    half = CELL_METRES/2
    for section in vals(root, 7):
        for record in vals(fields(section), 1):
            grid = terrain_settings(record)
            for cell in grid['cells']:
                if not cell['layers'] and not cell['water_layers']:
                    continue
                x, z = cell['center_xz_m']
                opaque = cell['water_layers'] or cell['slope']
                top = cell['water_top_m'] if cell['water_layers'] else cell['top_m']
                yield _bounds({'terrain_id': grid['terrain_id'], 'index': cell['index']},
                              [x-half, grid['origin_m'][1], z-half], [x+half, top, z+half],
                              'water_or_slope' if opaque else '')


def _surfaces(world, parts, models, moving, risks, unbounded):
    for ident, owner in world.items():
        if owner['empty_host'] and owner['look'].get('solid') and all(not p.get('solid') for p in owner['parts']):
            risks.append({'kind': 'empty_host_collision', 'entity_id': ident,
                          'position_m': owner['transform']['position_m']})
            unbounded.add(ident)
    for p in parts:
        if p['solid'] is False:
            continue
        ident, model = p['entity_id'], p['template_id']
        src = {k: p[k] for k in ('entity_id', 'part_id', 'template_id')}
        if p['solid'] and p.get('colour', {}).get('opacity') == 0:
            src['transparent'] = True
            risks.append({**src, 'kind': 'transparent_solid', 'position_m': p['position_m']})
        if ident in moving:
            if model not in WHITEBOX or 'unknown_motion' in moving[ident]:
                unbounded.add(ident)
            continue
        owner = world[ident]
        if p['part_id'] is not None and len(set(owner['transform']['scale'])) > 1:
            # A turned decoration on a stretched host can be sheared. Never infer a walkable box.
            unbounded.add(ident)
            continue
        uncertain = '' if p['solid'] and (p['part_id'] is None or owner['look'].get('solid')) else 'unknown_switch'
        if model in WHITEBOX:
            yield _geometry(p, src, uncertain)
            continue
        boxes = models[model].get('caller_measurement', {}).get('collision_boxes')
        if not boxes:
            unbounded.add(ident)
            continue
        for box in boxes:
            shift = _rotate([x*s for x, s in zip(box['center_m'], p['scale'])], p['rotation_deg'])
            yield _geometry({**p, 'template_id': BOX,
                             'position_m': [x+d for x, d in zip(p['position_m'], shift)],
                             'scale': [x*s for x, s in zip(box['size_m'], p['scale'])]},
                            {**src, 'source': 'caller_boxes'}, uncertain)
    for ident, edge in moving.items():
        if 'unknown_motion' in edge or not edge['parts']:
            continue
        lo, hi = edge['min_m'], edge['max_m']
        if 'sweep' in edge:
            # Only the rotating legs contribute to sweep. Retain translated endpoints as well.
            lo = list(map(min, lo, edge['sweep'][0]))
            hi = list(map(max, hi, edge['sweep'][1]))
        yield _bounds({'entity_id': ident}, lo, hi, 'moving_sweep')


def _sweep(surfaces, start, end):
    """Track support under each sole probe between every contact transition, including height changes."""
    events = defaultdict(list)
    events[0.], events[1.] = [], []
    rise = end[1] - start[1]
    for i, surface in enumerate(surfaces):
        if surface.high < min(start[1], end[1])-STEP or surface.low > max(start[1], end[1])+HEIGHT+STEP:
            continue
        body = surface.interval(start, end, margin=RADIUS)
        if not body:
            continue
        # The expanded rectangle is conservative at corners. Only the nine exact foot traces carry weight.
        traces = [(j, surface.interval(start, end, p)) for j, p in enumerate(FOOT)]
        for lane, interval in [(-1, body), *traces]:
            if interval:
                events[interval[0]].append((i, lane, True))
                events[interval[1]].append((i, lane, False))
        if rise:
            for y in (surface.high-STEP, surface.high+STEP, surface.low-HEIGHT):
                t = (y-start[1])/rise
                if body[0] < t < body[1]:
                    events.setdefault(t, [])

    contacts = [set() for _ in FOOT] + [set()]
    ticks = sorted(events)
    for t, until in zip(ticks, ticks[1:]):
        for i, lane, enter in events[t]:
            if enter:
                contacts[lane].add(i)
            else:
                contacts[lane].discard(i)
        if until-t < 1e-9:
            continue
        y = start[1] + rise*(t+until)/2
        tops = [max((surfaces[i].high for i in lane if not surfaces[i].uncertain
                     and abs(surfaces[i].high-y) <= STEP+1e-6), default=None) for lane in contacts[:-1]]
        supported = [v for v in tops if v is not None]
        floor = max(supported, default=y)
        for i in sorted(contacts[-1]):
            item = surfaces[i]
            if item.uncertain and item.high >= y-STEP and item.low <= floor+HEIGHT:
                yield t, item.uncertain, item.source
            elif not item.uncertain and item.high > floor+SOLE and item.low < floor+HEIGHT:
                # Use the actual support, not a requested route point floating above the floor.
                if item.high <= floor+STEP+1e-6:
                    continue
                kind = 'overhead' if item.low > floor+SOLE else 'step' if item.high < floor+HEIGHT else 'obstacle'
                yield t, kind, {**item.source, 'top_m': item.high}
        if len(supported) < len(FOOT):
            yield t, 'gap', {'unsupported_probes': len(FOOT)-len(supported)}
        if supported and floor-min(supported) > STEP+1e-6:
            yield t, 'step', {'difference_m': floor-min(supported)}


def _route(row, surfaces, scene, incomplete):
    schema(row, ('name', 'points_m'), ('name', 'points_m'))
    if not _text(row['name']) or not isinstance(row['points_m'], list) or len(row['points_m']) < 2:
        raise ValueError('路线须有名称和至少两个脚底位置')
    points = [vector(p, 'points_m') for p in row['points_m']]
    findings = []
    for n, (start, end) in enumerate(zip(points, points[1:]), 1):
        if start[::2] == end[::2]:
            raise ValueError('步行路线相邻点需要水平位移')
        if scene is not None:
            for point in (start, end):
                limits = (abs(point[0])+RADIUS, max(abs(point[1]), abs(point[1]+HEIGHT)), abs(point[2])+RADIUS)
                if any(d > w/2 for d, w in zip(limits, scene['size_m'])):
                    findings.append({'segment': n, 'kind': 'boundary', 'position_m': point})
                    break
        seen = set()
        for t, kind, info in _sweep(surfaces, start, end):
            key = kind, info.get('entity_id'), info.get('part_id')
            if key not in seen:
                seen.add(key)
                findings.append({'segment': n, 'kind': kind, **info,
                                 'position_m': [round(x+t*(z-x), 6) for x, z in zip(start, end)]})
    return {'name': row['name'], 'status': 'review' if findings else 'partial' if incomplete else 'clear_static',
            'findings': findings}


def diagnose(path, evidence=None):
    """Read only the saved level and an optional, explicitly bound normalized observations file."""
    raw = Path(path).read_bytes()
    header, root = container(raw)
    if header[1:4] != GIL_HEADER:
        raise ValueError('场景诊断需要 GIL 关卡')
    digest, record = sha(raw), editor_record_from_root(root)
    request, source = {}, None
    if evidence is not None:
        blob = canonical(evidence).encode() if isinstance(evidence, dict) else Path(evidence).read_bytes()
        request, source = json.loads(blob.decode('utf-8-sig')), sha(blob)
        schema(request, ('schema', 'input_sha256', 'routes', 'models', 'loads'), ('input_sha256',), version=1)
        if request['input_sha256'] != digest:
            raise ValueError('诊断记录的 input_sha256 与当前关卡不符')
        if any(not isinstance(request.get(k, []), list) for k in ('routes', 'models', 'loads')):
            raise ValueError('routes、models 和 loads 应为列表')

    scene = level_range(raw)
    objects = spatial_objects(header, root)
    extents = entity_extents(root, objects)
    world = read_world(raw, include_models=True)
    parts = world_parts(world)
    models = _models(parts, request.get('models', []), record.get('platform_version'))
    moving = {i: e for i, e in extents.items() if 'motion' in e or 'unknown_motion' in e}
    collidable = {p['entity_id'] for p in parts if p['solid'] is not False}
    risks, unbounded = [], set(extents)-set(world)
    surfaces = list(_surfaces(world, parts, models, {i: e for i, e in moving.items() if i in collidable},
                              risks, unbounded))
    if request.get('routes'):
        surfaces.extend(_terrain(root))
    bounds = scene if scene.get('status') != 'unknown' and _is_preset(scene) else None
    incomplete = bool(unbounded or scene.get('unresolved') or bounds is None)
    routes = [_route(row, surfaces, bounds, incomplete) for row in request.get('routes', [])]
    return {'schema': 1, 'input_sha256': digest, 'evidence_sha256': source, **record, 'scene_range': scene,
            'models': list(models.values()), 'collision_risks': risks, 'unbounded_entity_ids': sorted(unbounded),
            'moving': [{'entity_id': i, **edge} for i, edge in sorted(moving.items())],
            'loads': _loads(request.get('loads', []), {i for kind, i in objects if kind == 'entity'}),
            'routes': routes, 'probes': {'radius_m': RADIUS, 'height_m': HEIGHT, 'step_m': STEP, 'feet': len(FOOT)},
            'checks': {'geometry': 'static', 'routes': 'static' if routes else 'not_supplied',
                       'platform_riding': 'not_checked', 'editor': 'not_checked', 'host': 'not_checked'}}
