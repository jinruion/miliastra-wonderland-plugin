"""Opt-in fitting from coloured cells or static mesh data to ordinary model specs."""
import json
import math

from .fit_geometry import fit_grid, raster_grid
from .fit_planning import (bounds, check_limits, costs, native_part, project_to_reference,
                           resolutions, same_detail, sampling_groups, trade_curves)
from .mesh_direct import detect
from .mesh_fit import MAX_CELLS, sample_mesh
from .mesh_source import MAX_BYTES, read_mesh
from .mesh_surface import paint_surfaces, solid_core
from .model_gia import MAX_PARTS
from platform_limits import FIT_PARTS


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
    return data.get('name', '混合拟合'), grid, selected if 'collision_voxels' in data else None, step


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


def _boxes(grid):
    return fit_grid(grid, max_parts=MAX_CELLS)[0] if grid else []


def _proxy_boxes(mask, step):
    # A second, uncoloured contact mesh can merge through colour boundaries.
    # Inset it inside exact visible boxes. This does not depend on whether
    # the editor supports invisible materials on an element decoration.
    inset = min(.00025, step * .01)
    boxes = _boxes(dict.fromkeys(mask, (126, 126, 126)))
    return boxes, inset


def _contact_offsets(boxes, mask, inset):
    """Only inset faces with no adjacent cells. Extending two faces can fill an empty corner."""
    from itertools import product

    def offset(spans, axis, high):
        region = list(spans)
        width = spans[axis]
        region[axis] = (width.stop if high else width.start-1,)
        return 0 if any(p in mask for p in product(*region)) else inset

    for part in boxes:
        spans = [range(round(x-s/2), round(x+s/2)) for x, s in zip(part['position_m'], part['scale'])]
        yield tuple([offset(spans, i, high) for i in range(3)] for high in (False, True))


def _inset_proxy(part, low, high):
    """Snap each contact plane once. Compute the size from the rounded centre, not vice versa."""
    from .scene import vector
    left = vector([x-s/2+a for x, s, a in zip(part['position_m'], part['scale'], low)], 'proxy')
    right = vector([x+s/2-b for x, s, b in zip(part['position_m'], part['scale'], high)], 'proxy')
    center = vector([(x+y)/2 for x, y in zip(left, right)], 'proxy')
    part['position_m'] = center
    part['scale'] = [2*(c-x) if a == 0 else 2*(y-c) if b == 0 else y-x
                     for x, c, y, a, b in zip(left, center, right, low, high)]
    return left, right


class _Batch:
    """A grid with one sampling frame, its thin panels, and an optional contact layer."""

    def __init__(self, grid, panels, origin, step, mask, collision, tolerance, limits):
        self.grid, self.origin, self.step = grid, origin, step
        self.inset = 0
        if collision in ('exact', 'proxy') and panels:
            raise ValueError('开放或未采样的薄面无法生成精确碰撞，请改用默认装饰或提供碰撞体素')
        if collision == 'exact' or (collision == 'proxy' and mask is None):
            mask = grid.keys()
        if collision == 'none' or mask is None:
            mask = set()
        if collision == 'proxy' and not mask:
            raise ValueError('碰撞代理需要非空的碰撞格')
        self.mask = set(mask)
        fixed = _boxes({k: grid[k] for k in mask})
        visual = {k: v for k, v in grid.items() if k not in mask}
        decor = fit_grid(visual, tolerance=tolerance, max_parts=MAX_CELLS, blocked=mask)[0] if visual else []
        proxies = []
        if collision == 'proxy':
            proxies, self.inset = _proxy_boxes(mask, step)
        if limits['preview_triangles'] is not None:
            reserved = costs(fixed + proxies + panels)
            decor = trade_curves(decor, limits['preview_triangles'] - reserved['preview_triangles'],
                                limits['parts'] - reserved['parts'])
        self.parts = [_world(p, origin, step, not proxies) for p in fixed]
        self.parts.extend(_world(p, origin, step, False) for p in decor)
        self.visible_count = len(self.parts)
        self.expected = raster_grid(fixed + decor)
        self.proxy_count = len(proxies)
        self.offsets = list(_contact_offsets(proxies, self.mask, self.inset))
        self.planes = []
        for source, (low, high) in zip(proxies, self.offsets):
            p = _world(source, origin, step, True)
            self.planes.append(_inset_proxy(p, low, high))
            p['name'] = '碰撞代理'
            self.parts.append(p)
        self.parts.extend(panels)

    def verify(self, decoded, tolerance):
        visible = [_local(p, self.origin, self.step) for p in decoded[:self.visible_count]]
        contacts = [p for p in visible if p['solid']]
        proxies = decoded[self.visible_count:self.visible_count+self.proxy_count]
        for p, (low, high), (left, right) in zip(proxies, self.offsets, self.planes, strict=True):
            if not p['solid']:
                raise ValueError('碰撞代理的碰撞开关丢失')
            for c, s, a, b, x, y in zip(p['position_m'], p['scale'], low, high, left, right):
                if (not a and abs(c-s/2-x) > 5e-7) or (not b and abs(c+s/2-y) > 5e-7):
                    raise ValueError('碰撞代理接缝超出单精度误差，请将模型移近原点后再布设')
            recovered = dict(p, scale=[s+a+b for s, a, b in zip(p['scale'], low, high)],
                             position_m=[v-(a-b)/2 for v, a, b in zip(p['position_m'], low, high)])
            contacts.append(_local(recovered, self.origin, self.step))
        if raster_grid(contacts).keys() != self.mask:
            raise ValueError('拟合结果的碰撞体素与输入不符')
        if not self.grid:
            return None
        sampled = raster_grid(visible)
        if sampled != self.expected:
            raise ValueError('GIA 单精度坐标改变了拟合格点，请移到原点附近或将 --tolerance 设为 0')
        quality = _quality(self.grid, sampled)
        loss = (quality['added_cells'] + quality['missing_cells']) / (len(self.grid) + quality['added_cells'])
        if loss > tolerance or quality['recolored_cells']:
            raise ValueError('拟合回读超过误差限制')
        quality['occupancy_iou'] = round(1-loss, 6)
        return quality


def _sample_group(faces, resolution, budget, tolerance, collision, adaptive, work, limits,
                  surface_colors=False):
    """Test alignments at equal or finer pitch and compare on a common grid."""
    candidates = resolutions(resolution) if adaptive and not surface_colors else [resolution]
    attempts = []
    best = reference = reason = None
    for r in candidates:
        try:
            grid, panels, origin, step, counts = sample_mesh(faces, r, budget, work=work)
            if len(grid) > MAX_CELLS:
                raise ValueError('采样超过体素上限')
            # Hold coloured grids at the requested pitch and occupancy. Never
            # expose a recoloured interior by fitting an approximate primitive.
            locked = surface_colors and len(set(grid.values())) > 1
            batch = _Batch(grid, panels, origin, step, None, collision, 0 if locked else tolerance, limits)
            if locked:
                core, changed = solid_core(grid)
                if changed:
                    packed = _Batch(core, panels, origin, step, None, collision, 0, limits)
                    if packed.expected == core and len(packed.parts) < len(batch.parts):
                        counts['interior_recolored_cells'] = changed
                        batch = packed
            usage = costs(batch.parts)
            if reference and reference.grid:
                projected = project_to_reference(batch.expected, step, reference.step)
                if not same_detail(reference.grid, projected, tolerance):
                    raise ValueError('同位置格点对比超过误差上限')
            # Even an over-budget reference defines the requested detail.
            if reference is None:
                reference = batch
            check_limits(usage, limits)
            # Prefer lower combined cost. A single highly subdivided surface
            # should not displace a handful of simple boxes just to save a part.
            score = (usage['parts'] + usage['preview_triangles']/256, r)
            attempts.append({'resolution': r, 'parts': usage['parts'],
                             'preview_triangles': usage['preview_triangles']})
            if best is None or score < best[0]:
                best = score, batch, counts, r
        except ValueError as exc:
            attempts.append({'resolution': r, 'reason': str(exc)})
            reason = reason or exc
        if work[0] <= 0:
            break
    if best is None:
        raise reason
    _, batch, counts, r = best
    return batch, counts, {'resolution': r, 'candidates': attempts}


def _mesh_plans(faces, resolution, budget, tolerance, collision, adaptive, limits,
                surface_colors=False, local_curves=False):
    # Try analytic shapes first. If a hard budget rules them out, keep
    # merged sheets but sample the solids, then try a single grid.
    modes = ['direct', 'sheets', 'grid'] if adaptive else ['grid']
    skipped = []
    reason = None
    work = [12000000 if adaptive else 4000000]
    original = len(faces)
    painted, surface = [], {}
    if surface_colors:
        painted, faces, surface = paint_surfaces(faces, budget)
        surface['interior_recolored_cells'] = 0
    for mode in modes:
        residual, direct = faces, []
        mesh = {'triangles': original, 'volumes': 0, 'panel_faces': 0, 'overlapping_cells': 0,
                'mode': mode, 'rejected': skipped, **surface}
        if mode != 'grid':
            direct, residual, stats = detect(faces, tolerance=tolerance, only_sheets=mode == 'sheets')
            mesh.update(stats)
            if mode == 'sheets' and not direct:
                continue
        if mode == 'direct' and local_curves:
            from .mesh_patches import detect_patches
            patches, residual, stats = detect_patches(residual, tolerance)
            direct.extend(patches)
            mesh.update(stats)
        direct.extend(painted)
        try:
            check_limits(costs(direct), limits)
            batches, trials = [], []
            if residual:
                local = mode == 'direct'
                groups = sampling_groups(residual, resolution) if local else [(residual, resolution)]
                total_cells = 0
                for group, r in groups:
                    used = costs(direct + [p for b in batches for p in b.parts])
                    available = {k: v-used[k] if v is not None else None for k, v in limits.items()}
                    # Elements are shared by adjacent batches, so only enforce the
                    # element count on the final, packed model.
                    available['elements'] = None
                    batch, counts, trial = _sample_group(group, r, available['parts'], tolerance,
                                                         collision, local, work, available, surface_colors)
                    if surface_colors:
                        mesh['interior_recolored_cells'] += counts.get('interior_recolored_cells', 0)
                    total_cells += len(batch.grid)
                    if total_cells > MAX_CELLS:
                        raise ValueError('采样超过体素上限，请降低 --resolution')
                    batches.append(batch)
                    trials.append(trial)
                    for k in ('volumes', 'panel_faces', 'overlapping_cells'):
                        mesh[k] += counts[k]
            check_limits(costs(direct + [p for b in batches for p in b.parts]), limits)
            return direct, batches, trials, mesh
        except ValueError as exc:
            skipped.append({'mode': mode, 'reason': str(exc)})
            reason = reason or exc
            if work[0] <= 0:
                break
    raise reason


def _elements(name, parts):
    elements = []
    for i in range(0, len(parts), MAX_PARTS):
        chunk = parts[i:i+MAX_PARTS]
        label = name if len(parts) <= MAX_PARTS else f'{name} {len(elements)+1}'
        elements.append({'name': label, 'key': f'fit-{len(elements)+1}', 'parts': chunk,
                         'host_solid': any(p['solid'] for p in chunk), 'separate_coplanar': False})
    return {'schema': 1, 'elements': elements}


def fit(raw, suffix, *, budget=MAX_PARTS, tolerance=.04, resolution=48, collision='auto',
        strategy='auto', max_colliders=None, max_triangles=None, max_elements=None,
        native_match=None, label=None, obj_dir=None, asset_hashes=None,
        surface_colors=False, local_curves=False):
    """Return a model, report and callback to verify the actual GIA in grid space."""
    if type(budget) is not int or not 1 <= budget <= FIT_PARTS:
        raise ValueError(f'--budget 需为 1–{FIT_PARTS} 的总零件数')
    if type(resolution) is not int or not 4 <= resolution <= 96:
        raise ValueError('--resolution 需为 4–96 的长边格数')
    if type(tolerance) not in (int, float) or not 0 <= tolerance <= .2:
        raise ValueError('--tolerance 需在 0–0.2 之间')
    if collision not in ('auto', 'none', 'exact', 'proxy') or strategy not in ('auto', 'grid'):
        raise ValueError('未知碰撞或采样选项')
    limits = {'parts': budget, 'solid_parts': max_colliders, 'preview_triangles': max_triangles,
              'elements': max_elements}
    if any(v is not None and (type(v) is not int or v < 0) for v in limits.values()):
        raise ValueError('性能预算必须为非负整数')
    if len(raw) > MAX_BYTES:
        raise ValueError('输入不能超过 32 MiB')
    if obj_dir is not None and suffix.lower() != '.obj':
        raise ValueError('--obj-materials 只适用于 OBJ')
    mesh = match = None
    warnings, batches, direct, trials = [], [], [], []
    adaptive = strategy == 'auto' and tolerance > 0
    voxels = suffix.lower() == '.json'
    if surface_colors or local_curves:
        if voxels or collision in ('exact', 'proxy') or native_match is not None:
            raise ValueError('表层保色和局部曲面仅适用于无碰撞的 OBJ/GLB 装饰，不能与原生模型匹配并用')
        if local_curves and not adaptive:
            raise ValueError('局部曲面需要 --strategy auto 且 --tolerance 大于 0')
    if voxels:
        name, grid, mask, step = _voxels(raw)
        box = bounds(grid)
        box = [[(v+i)*step for v in axis] for i, axis in enumerate(box)]
    else:
        name, mask = '网格拟合', None
        faces, warnings = read_mesh(raw, suffix, obj_dir=obj_dir, asset_hashes=asset_hashes,
                                    surface_colors=surface_colors)
        box = bounds(p for face in faces for p in face[:3])
        mesh = {'triangles': len(faces), 'volumes': 0, 'panel_faces': 0, 'overlapping_cells': 0}
    if not isinstance(name, str) or not name.strip() or len(name) > 55:
        raise ValueError('拟合名称需要 1–55 字')
    if native_match is not None:
        if not isinstance(native_match, str) or collision in ('exact', 'proxy') or (mask and collision != 'none'):
            raise ValueError('原生模型匹配只适用于无碰撞的装饰')
        native, match = native_part(native_match, name if voxels else label or '', box)
        if native:
            direct.append(native)
            if match['dimension_conflict']:
                warnings.append('模型的目录尺寸和包围盒不一致，本次按包围盒拟合。')
            warnings.append('原生模型预览为替身，导入后请核对外形、大小和枢轴。')
        else:
            warnings.append(match['reason'])
    if not direct and voxels:
        batches.append(_Batch(grid, [], [0, 0, 0], step, mask, collision, tolerance, limits))
    elif not direct:
        adaptive = adaptive and collision not in ('exact', 'proxy')
        direct, batches, trials, mesh = _mesh_plans(
            faces, resolution, budget, tolerance, collision, adaptive, limits, surface_colors, local_curves)
        if mesh.get('interior_recolored_cells'):
            warnings.append('表层保色已统一部分隐藏格的颜色，体素指标按统一后的网格计算。')
        if batches:
            warnings.append('体素指标仅用于采样区域，不含直接识别的几何体、薄面及网格采样误差。')
            if mesh['overlapping_cells']:
                warnings.append('封闭分量有重叠，各自视为实体，内壳不会挖空，按输入分量顺序覆盖重叠格的颜色。')
    parts = direct + [part for batch in batches for part in batch.parts]
    usage = costs(parts)
    check_limits(usage, limits)
    single = batches[0] if len(batches) == 1 else None
    report = {'schema': 1, 'input_format': suffix.lower()[1:], 'mesh': mesh,
              'strategy': strategy, 'native_match': match, 'sampling': trials,
              'cell_m': single.step if single else None, 'origin_m': single.origin if single else None,
              'input_cells': sum(len(b.grid) for b in batches), 'budget': budget, 'limits': limits,
              'tolerance': tolerance, 'solid_cells': sum(len(b.mask) for b in batches),
              'proxy_parts': sum(b.proxy_count for b in batches), 'collision': collision,
              'proxy_inset_m': max((b.inset for b in batches), default=0), 'warnings': warnings, **usage}

    def verify(decoded):
        readback = [p for e in decoded for p in e['parts']]
        start = len(direct)
        results = []
        for batch in batches:
            end = start + len(batch.parts)
            metrics = batch.verify(readback[start:end], tolerance)
            results.append({'origin_m': batch.origin, 'cell_m': batch.step, 'quality': metrics})
            start = end
        if len(readback) != start:
            raise ValueError('拟合回读零件数量不符')
        # Direct shapes and panels have no sampled grid. Quantization can
        # collapse distinct thin sheets far from the origin onto one plane.
        for i, (original, actual) in enumerate(zip(parts, readback)):
            if original.get('template_id') == 20001925:
                size = [a*b for a, b in zip(original['scale'], (.1, 1.3, 2.7))]
            elif i < len(direct) and 'shape' in original:
                size = original['scale']
            else:
                continue
            if math.dist(original['position_m'], actual['position_m']) > .01*min(size):
                raise ValueError('GIA 单精度坐标偏移超过零件短边的 1%，请移到原点附近')
        return {'grid_quality': results[0]['quality'] if single else None, 'grids': results}

    return _elements(name, parts), report, verify
