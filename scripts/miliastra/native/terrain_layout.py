"""Rasterize a new level's terrain in world XZ. Do not patch existing terrain grids."""
import math

from authoring_io import schema
from miliastra.native.scene_settings import CELL_METRES, SCENE_PRESETS

from platform_limits import TERRAIN_CELLS as CELL_BUDGET

HALF_SIDE = max(SCENE_PRESETS) / 2


def _xz(point):
    if (not isinstance(point, list) or len(point) != 2 or
            any(type(n) not in (int, float) or not -HALF_SIDE <= n <= HALF_SIDE for n in point)):
        raise ValueError(f'terrain_layout 坐标须为 [X, Z]，当前预设支持 ±{HALF_SIDE:g} 米')
    return point


def _span(lo, hi):
    # Clip roundoff at exact grid lines without erasing a narrow, nonempty interval.
    a, b = (round(v / CELL_METRES) * CELL_METRES for v in (lo, hi))
    if a != b:
        if abs(lo - a) < 1e-10:
            lo = a
        if abs(hi - b) < 1e-10:
            hi = b
    if lo < -HALF_SIDE or hi > HALF_SIDE:
        raise ValueError(f'terrain_layout 含路宽的外缘超出当前预设 ±{HALF_SIDE:g} 米')
    return range(math.floor(lo / CELL_METRES), math.ceil(hi / CELL_METRES))


def terrain_cells(layout):
    """Return sorted (Z, X) cell offsets from the world origin, before GIL encoding."""
    schema(layout, ('areas', 'routes'))
    cells = set()

    def add(z, lo, hi):
        cells.update((z, x) for x in _span(lo, hi))
        if len(cells) > CELL_BUDGET:
            raise ValueError(f'terrain_layout 超过 {CELL_BUDGET} 格预算，请缩窄路线或减小区域')

    areas, routes = layout.get('areas', []), layout.get('routes', [])
    if not isinstance(areas, list) or not isinstance(routes, list):
        raise ValueError('terrain_layout 的 areas 和 routes 须为列表')
    for item in areas:
        keys = ('min_xz_m', 'max_xz_m')
        schema(item, keys, keys)
        (x0, z0), (x1, z1) = (_xz(item[key]) for key in keys)
        if x1 <= x0 or z1 <= z0:
            raise ValueError('terrain_layout 区域的 max_xz_m 两轴均须大于 min_xz_m')
        for z in _span(z0, z1):
            add(z, x0, x1)

    for item in routes:
        keys = ('points_xz_m', 'width_m')
        schema(item, keys, keys)
        points, width = (item[key] for key in keys)
        if not isinstance(points, list) or len(points) < 2:
            raise ValueError('terrain_layout 路线至少需要两个 points_xz_m')
        if type(width) not in (float, int) or not 0 < width <= 2 * HALF_SIDE:
            raise ValueError('terrain_layout 路线需要正数 width_m，且不超过当前最大预设边长')
        r = width / 2
        x0, z0 = _xz(points[0])
        for point in points[1:]:
            x1, z1 = _xz(point)
            if (x0, z0) == (x1, z1):
                raise ValueError('terrain_layout 路线的相邻端点重合')
            # Sweep a square brush. Each grid row clips the centreline to a Z interval,
            # so even a diagonal connecting opposite corners needs only one pass over rows.
            for z in _span(min(z0, z1) - r, max(z0, z1) + r):
                if z0 == z1:
                    a, b = x0, x1
                else:
                    def at(h):
                        # Symmetric weights keep the coverage identical on the return trip.
                        h = min(max(z0, z1), max(min(z0, z1), h))
                        return (x0 * (z1 - h) + x1 * (h - z0)) / (z1 - z0)
                    a, b = at(z * CELL_METRES - r), at((z + 1) * CELL_METRES + r)
                add(z, min(a, b) - r, max(a, b) + r)
            x0, z0 = x1, z1
    if not cells:
        raise ValueError('terrain_layout 至少指定一个区域或一条路线')
    return sorted(cells)


def _crossings(a, b):
    """Visit the interior of each cell in order. Include endpoints even on grid lines."""
    times = {0, 1}
    for start, end in zip(a, b):
        if start != end:
            for i in _span(min(start, end), max(start, end)):
                t = (i * CELL_METRES - start) / (end - start)
                if 0 < t < 1:
                    times.add(t)
    yield 0, a
    ordered = sorted(times)
    for t, u in zip(ordered, ordered[1:]):
        yield t, [x + (y - x) * (t + u) / 2 for x, y in zip(a, b)]
    yield 1, b


def terrain_coverage(data, layout):
    """Check just the final GIL terrain below the route centrelines and spawn points."""
    from level_inventory import container, fields, unique, vals
    from miliastra.native.scene_settings import scene_points, terrain_settings
    from miliastra.native.spawn import STEP

    root = container(data)[1]
    cells = {}
    for grid in vals(fields(unique(root, 7)), 1):
        for cell in terrain_settings(grid)['cells']:
            cells[tuple(math.floor(v / CELL_METRES) for v in cell['center_xz_m'])] = cell

    def ground(xz, height=None):
        cell = cells.get(tuple(math.floor(v / CELL_METRES) for v in xz))
        if cell is None:
            return {'status': 'gap'}
        result = {'status': 'covered', 'top_m': cell['top_m'], 'index': cell['index']}
        if cell['slope'] or cell['water_layers'] or not cell['layers']:
            result['status'] = 'unknown'
        elif height is not None and abs(cell['top_m'] - height) > STEP:
            result.update(status='step', previous_top_m=height)
        return result

    def check(points):
        total = sum(math.dist(a, b) for a, b in zip(points, points[1:]))
        distance, height = 0, None
        for a, b in zip(points, points[1:]):
            length = math.dist(a, b)
            for t, sample in _crossings(a, b):
                state = ground(sample, height)
                if state['status'] != 'covered':
                    at = [x + t * (y - x) for x, y in zip(a, b)]
                    return {**state, 'length_m': total, 'continuous_m': distance + t*length, 'first_xz_m': at}
                height = state['top_m']
            distance += length
        return {'status': 'covered', 'length_m': total, 'continuous_m': total}

    routes = [check(item['points_xz_m']) for item in layout.get('routes', [])]
    starts = [{'point_id': p['point_id'], 'position_m': p['position_m'],
               **ground(p['position_m'][::2], p['position_m'][1])}
              for p in scene_points(unique(root, 11)) if p['spawn']]
    return {'scope': 'terrain_centerline_only', 'cells': len(cells), 'routes': routes, 'spawns': starts,
            'editor': 'not_checked', 'host': 'not_checked'}
