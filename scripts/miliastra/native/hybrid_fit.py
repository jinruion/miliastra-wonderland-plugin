"""Opt-in fitting from coloured cells or static mesh data to ordinary model specs."""
from collections import Counter
import json

from .fit_geometry import fit_grid, raster_grid
from .mesh_fit import MAX_CELLS, sample_mesh
from .mesh_source import MAX_BYTES, read_mesh
from .model_gia import MAX_PARTS


def _coordinate(point):
    if (not isinstance(point, list) or len(point) != 3
            or any(type(x) is not int or abs(x) > 1000000 for x in point)):
        raise ValueError('体素位置需要三个绝对值不超过 1000000 的整数')
    return tuple(point)


def _voxels(raw):
    data = json.loads(raw.decode('utf-8-sig'))
    if (not isinstance(data, dict) or type(data.get('schema')) is not int or data['schema'] != 1
            or set(data) - {'schema', 'name', 'voxels', 'cell_m', 'collision_voxels'}):
        raise ValueError('需要 schema 为 1 的体素配置，已有零件清单请使用 scene model')
    step = data.get('cell_m')
    if type(step) not in (int, float) or not 1e-6 <= step <= 1e6:
        raise ValueError('cell_m 需要 0.000001 到 1000000 之间的米数')
    cells, mask = data.get('voxels'), data.get('collision_voxels', [])
    if not isinstance(cells, list) or not 1 <= len(cells) <= MAX_CELLS:
        raise ValueError(f'voxels 需要 1–{MAX_CELLS} 个体素')
    if not isinstance(mask, list) or len(mask) > len(cells):
        raise ValueError('collision_voxels 需要体素位置列表')
    grid = {}
    for row in cells:
        if not isinstance(row, list) or len(row) != 4:
            raise ValueError('体素格式为 [x, y, z, [r, g, b]]')
        point = _coordinate(row[:3])
        if point in grid:
            raise ValueError('体素位置重复')
        rgb = row[3]
        if not isinstance(rgb, list) or len(rgb) != 3 or any(type(v) is not int or not 0 <= v <= 255 for v in rgb):
            raise ValueError('体素颜色需要三个 0–255 整数')
        grid[point] = tuple(rgb)
    selected = {_coordinate(p) for p in mask}
    if len(selected) != len(mask) or not selected <= grid.keys():
        raise ValueError('collision_voxels 只能选择已存在的体素且不得重复')
    return data.get('name', '混合拟合'), grid, selected, step


def _view(grid, axis, sign):
    front = {}
    for p, color in grid.items():
        key = p[(axis+1) % 3], p[(axis+2) % 3]
        depth = sign * p[axis]
        if key not in front or depth > front[key][0]:
            front[key] = depth, color
    return front


def _quality(grid, sampled):
    views = {}
    for axis, name in enumerate('XYZ'):
        for sign in (1, -1):
            a, b = _view(grid, axis, sign), _view(sampled, axis, sign)
            both = a.keys() & b.keys()
            total = len(a) + len(b) - len(both)
            views[('+' if sign > 0 else '-') + name] = {
                'silhouette_iou': round(len(both) / total, 6),
                'front_color_match': round(sum(a[k][1] == b[k][1] for k in both) / total, 6),
            }
    return {'views': views, 'added_cells': len(sampled.keys() - grid.keys()),
            'missing_cells': len(grid.keys() - sampled.keys()),
            'recolored_cells': sum(grid[k] != sampled[k] for k in grid.keys() & sampled.keys())}


def _world(part, origin, step, solid):
    return {**part, 'solid': solid, 'scale': [s*step for s in part['scale']],
            'position_m': [o + x*step for x, o in zip(part['position_m'], origin)]}


def _local(part, origin, step):
    return {**part, 'scale': [s/step for s in part['scale']],
            'position_m': [(x-o)/step for x, o in zip(part['position_m'], origin)]}


def fit(raw, suffix, *, budget=999, tolerance=.04, resolution=48, collision='auto'):
    """Return a model, report and callback to verify the actual GIA in grid space."""
    if type(budget) is not int or not 1 <= budget <= 5000:
        raise ValueError('--budget 需为 1–5000 的总零件数')
    if type(resolution) is not int or not 4 <= resolution <= 96:
        raise ValueError('--resolution 需为 4–96 的长边格数')
    if type(tolerance) not in (int, float) or not 0 <= tolerance <= .2:
        raise ValueError('--tolerance 需在 0–0.2 之间')
    if collision not in ('auto', 'none', 'exact'):
        raise ValueError('未知碰撞选项')
    if len(raw) > MAX_BYTES:
        raise ValueError('输入不能超过 32 MiB')
    origin, panels, warnings, mesh = [0, 0, 0], [], [], None
    if suffix.lower() == '.json':
        name, grid, mask, step = _voxels(raw)
    else:
        name, mask = '网格拟合', set()
        faces, warnings = read_mesh(raw, suffix)
        grid, panels, origin, step, mesh = sample_mesh(faces, resolution, budget)
        warnings.append('指标相对体积采样后的格点计算，不能衡量原网格的采样损失。薄面单独保留。')
        if mesh['overlapping_cells']:
            warnings.append('封闭分量有重叠，各自视为实体，内壳不会挖空，按输入分量顺序覆盖重叠格的颜色。')
    if not isinstance(name, str) or not name.strip() or len(name) > 55:
        raise ValueError('拟合名称需要 1–55 字')
    if collision == 'exact':
        if panels:
            raise ValueError('开放或未采样的薄面无法生成精确碰撞，请改用默认装饰或提供碰撞体素')
        mask = grid.keys()
    elif collision == 'none':
        mask = set()

    solid = {k: grid[k] for k in mask}
    visual = {k: v for k, v in grid.items() if k not in mask}
    boxes = fit_grid(solid, max_parts=MAX_CELLS)[0] if solid else []
    decor = fit_grid(visual, tolerance=tolerance, max_parts=MAX_CELLS, blocked=solid)[0] if visual else []
    total = len(boxes) + len(decor) + len(panels)
    if total > budget:
        raise ValueError(f'拟合需要 {total} 个零件（碰撞 {len(boxes)}、外观 {len(decor)}、薄面 {len(panels)}），'
                         f'超过预算 {budget}，请提高 --budget 或简化输入')
    parts = [_world(p, origin, step, True) for p in boxes]
    parts.extend(_world(p, origin, step, False) for p in decor)
    parts.extend(panels)
    predicted = raster_grid(boxes + decor)
    elements = []
    for i in range(0, total, MAX_PARTS):
        chunk = parts[i:i+MAX_PARTS]
        label = name if total <= MAX_PARTS else f'{name} {len(elements)+1}'
        elements.append({'name': label, 'key': f'fit-{len(elements)+1}', 'parts': chunk,
                         'host_solid': any(p['solid'] for p in chunk), 'separate_coplanar': False})
    report = {'schema': 1, 'input_format': suffix.lower()[1:], 'mesh': mesh, 'cell_m': step,
              'origin_m': origin, 'input_cells': len(grid), 'budget': budget, 'tolerance': tolerance,
              'solid_cells': len(solid), 'solid_parts': len(boxes), 'panel_parts': len(panels),
              'parts': total, 'elements': len(elements), 'warnings': warnings,
              'shapes': dict(Counter(p.get('shape', 'panel') for p in parts))}

    def verify(decoded):
        readback = [p for e in decoded for p in e['parts']]
        contacts = [_local(p, origin, step) for p in readback if p['solid']]
        if raster_grid(contacts) != solid:
            raise ValueError('拟合结果的碰撞体素与输入不符')
        if not grid:
            return {'grid_quality': None}
        fitted = [_local(p, origin, step) for p in readback if p['template_id'] != 20001925]
        sampled = raster_grid(fitted)
        if sampled != predicted:
            raise ValueError('GIA 单精度坐标改变了拟合格点，请移到原点附近或将 --tolerance 设为 0')
        quality = _quality(grid, sampled)
        loss = (quality['added_cells'] + quality['missing_cells']) / (len(grid) + quality['added_cells'])
        if loss > tolerance or quality['recolored_cells']:
            raise ValueError('拟合回读超过误差限制')
        quality['occupancy_iou'] = round(1-loss, 6)
        return {'grid_quality': quality}

    return {'schema': 1, 'elements': elements}, report, verify
