"""Fit whitebox primitives and sample them back at voxel centres.

Coordinates are in grid units. A cell at (x, y, z) starts at that corner.
Only the caller converts to metres and decides which parts have collision.
"""
from bisect import bisect_left
from collections import Counter
from itertools import permutations, product
import math
import struct

from .fit_curves import diagonal_cells, section_plans


# A cone points along local +Y. Swapping its Y scale with the target axis
# keeps the cross-section dimensions in world coordinates after rotation.
_ROTATION = {
    (1, 1): (0, 0, 0), (1, -1): (180, 0, 0),
    (0, 1): (0, 0, -90), (0, -1): (0, 0, 90),
    (2, 1): (90, 0, 0), (2, -1): (-90, 0, 0),
}
_ORIENTATION = {v: k for k, v in _ROTATION.items()}
_RADIAL = ((1, 2), (0, 2), (0, 1))
_SHAPES = {10009001: 'cube', 10009002: 'sphere', 10009008: 'cylinder', 10009009: 'cone'}


def _rgb(value):
    if (not isinstance(value, (list, tuple)) or len(value) != 3
            or any(type(v) is not int or not 0 <= v <= 255 for v in value)):
        raise ValueError('体素颜色需要三个 0–255 整数')
    return tuple(value)


def _part(shape, lo, size, color, axis=1, sign=1):
    scale = list(size)
    scale[1], scale[axis] = scale[axis], scale[1]
    return {
        'shape': shape, 'scale': scale, 'rotation_deg': list(_ROTATION[axis, sign]),
        'position_m': [p + d / 2 for p, d in zip(lo, size)],
        'color': list(color), 'solid': False,
    }


def _cells(shape, lo, size, axis=1, sign=1):
    ranges = [range(p, p + d) for p, d in zip(lo, size)]
    if shape == 'cube':
        yield from product(*ranges)
        return
    a, b = _RADIAL[axis]
    # Precompute the squared distances in the radial plane once per part.
    def distances(i):
        return [((2 * k + 1 - size[i]) / size[i]) ** 2 for k in range(size[i])]

    da, db = distances(a), distances(b)
    for k, h in enumerate(ranges[axis]):
        t = (2 * k + 1 - size[axis]) / size[axis]
        if shape == 'sphere':
            radius2 = 1 - t * t
        elif shape == 'cone':
            radius2 = ((1 - sign * t) / 2) ** 2
        else:
            radius2 = 1
        radius2 += 1e-12
        for i, u in zip(ranges[a], da):
            if u > radius2:
                continue
            for j, v in zip(ranges[b], db):
                if u + v <= radius2:
                    yield (h, i, j) if axis == 0 else (i, h, j) if axis == 1 else (i, j, h)


def _vector(part, key):
    values = part.get(key)
    if (not isinstance(values, (list, tuple)) or len(values) != 3
            or any(type(v) not in (int, float) or not -2**52 <= v <= 2**52 for v in values)):
        raise ValueError(f'拟合零件 {key} 需要三个有限数值')
    return values


def _integer(value):
    # Allow float32 metre conversion noise, never half-cell shifts.
    if abs(value - round(value)) > min(0.01, 0.001 + abs(value) * 1e-7):
        raise ValueError('回读需要换算到体素网格单位并对齐网格边界，请尝试把模型移到原点附近')
    return round(value)


def _project(cell, center, axis):
    """Axial coordinate and perpendicular distance to an arbitrary unit axis."""
    x = cell[0] + 0.5 - center[0]
    y = cell[1] + 0.5 - center[1]
    z = cell[2] + 0.5 - center[2]
    t = x*axis[0] + y*axis[1] + z*axis[2]
    return t, math.sqrt(max(0, x*x + y*y + z*z - t*t))


def _bounds(center, axis, half, radius):
    # Project the end disks onto each world axis. Bounds are on cell centres.
    ranges = []
    for c, u in zip(center, axis):
        extent = half*abs(u) + radius*math.sqrt(max(0, 1-u*u))
        ranges.append(range(math.ceil(c - extent - 0.5), math.floor(c + extent - 0.5) + 1))
    return ranges


def _tilted_cells(center, rotation, scale, budget):
    if scale[0] != scale[2] or min(scale) <= 0:
        raise ValueError('倾斜圆柱需要正圆截面和正数尺寸')
    # Rotate local +Y in the same Z, X, Y order as the model preview.
    pitch, yaw, roll = map(math.radians, rotation)
    x, z = -math.sin(roll), math.cos(roll)*math.sin(pitch)
    axis = (x*math.cos(yaw) + z*math.sin(yaw), math.cos(roll)*math.cos(pitch),
            -x*math.sin(yaw) + z*math.cos(yaw))
    radius, half = scale[0] / 2, scale[1] / 2
    ranges = _bounds(center, axis, half, radius)
    volume = math.prod(map(len, ranges))
    if not 0 < volume <= budget:
        raise ValueError('倾斜圆柱包围盒无效或超过回读上限')

    def samples():
        # Avoid materialising the ranges of very long, sparse cylinders.
        for x in ranges[0]:
            for y in ranges[1]:
                for z in ranges[2]:
                    cell = x, y, z
                    t, r = _project(cell, center, axis)
                    if abs(t) <= half and r <= radius:
                        yield cell

    return samples(), volume


def raster_grid(parts, *, max_cells=1000000):
    """Read fitted or decoded GIA parts in grid units, rejecting ambiguous overlaps."""
    if type(max_cells) is not int or max_cells <= 0:
        raise ValueError('max_cells 需要正整数')
    result = {}
    remaining = 8 * max_cells  # Bound scans even for repeated/overlapping parts.
    tilted_budget = 40 * max_cells
    for part in parts:
        if not isinstance(part, dict):
            raise ValueError('拟合零件需要对象')
        shape = part.get('shape')
        if shape is None and type(part.get('template_id')) is int:
            shape = _SHAPES.get(part['template_id'])
        rotation = tuple(_vector(part, 'rotation_deg'))
        center = _vector(part, 'position_m')
        scale = _vector(part, 'scale')
        if shape == 'cube' and rotation not in _ORIENTATION:
            samples, cost = diagonal_cells(center, rotation, scale, tilted_budget)
            tilted_budget -= cost
        elif shape == 'cylinder' and (rotation not in _ORIENTATION
                                      or (scale[0] == scale[2] and abs(scale[0] - round(scale[0])) > 1e-5)):
            samples, cost = _tilted_cells(center, rotation, scale, tilted_budget)
            tilted_budget -= cost
        else:
            if shape not in _SHAPES.values() or rotation not in _ORIENTATION:
                raise ValueError('无法回读非拟合形状或旋转')
            axis, sign = _ORIENTATION[rotation]
            size = [_integer(v) for v in scale]
            size[1], size[axis] = size[axis], size[1]
            lo = [_integer(p - d / 2) for p, d in zip(center, size)]
            remaining -= math.prod(size)
            if min(size) <= 0 or remaining < 0:
                raise ValueError('拟合零件体积无效或超过回读上限')
            samples = _cells(shape, lo, size, axis, sign)
        color = part.get('color')
        if color is None and isinstance(part.get('colour'), dict):
            rgb = part['colour'].get('rgb')
            if type(rgb) is int and 0 <= rgb <= 0xFFFFFF:
                color = (rgb >> 16, (rgb >> 8) & 255, rgb & 255)
        color = _rgb(color)
        for cell in samples:
            if result.setdefault(cell, color) != color:
                raise ValueError('拟合零件出现异色体素重叠')
            if len(result) > max_cells:
                raise ValueError('回读体素超过 max_cells')
    return result


def _components(grid):
    unseen = {}
    for point, color in grid.items():
        if (not isinstance(point, tuple) or len(point) != 3
                or any(type(v) is not int or not -2**52 <= v < 2**52 for v in point)):
            raise ValueError('体素坐标需要三个整数')
        unseen[point] = _rgb(color)
    for seed in sorted(unseen):
        color = unseen.pop(seed, None)
        if color is None:
            continue
        cells = {seed}
        stack = [seed]
        while stack:
            x, y, z = stack.pop()
            for adjacent in ((x-1, y, z), (x+1, y, z), (x, y-1, z),
                             (x, y+1, z), (x, y, z-1), (x, y, z+1)):
                if unseen.get(adjacent) == color:
                    del unseen[adjacent]
                    cells.add(adjacent)
                    stack.append(adjacent)
        yield cells, color


def _slabs(cells):
    """Grow disjoint runs into rectangles and slabs, visiting seeds in stable order."""
    remaining = set(cells)
    for x, y, z in sorted(remaining):
        if (x, y, z) not in remaining:
            continue
        end_x = x + 1
        while (end_x, y, z) in remaining:
            end_x += 1
        xs = range(x, end_x)
        end_y = y + 1
        while all((i, end_y, z) in remaining for i in xs):
            end_y += 1
        ys = range(y, end_y)
        end_z = z + 1
        while all((i, j, end_z) in remaining for i in xs for j in ys):
            end_z += 1
        remaining.difference_update(product(xs, ys, range(z, end_z)))
        yield (x, y, z), (len(xs), len(ys), end_z - z)


def _boxes(cells, color, budget):
    # Try XYZ first, so equally compact plans retain their existing layout.
    # Discard losing plans early and materialize only the winning parts.
    best = None
    limit = budget + 1
    for order in permutations(range(3)):
        a, b, c = order
        plan = []
        for box in _slabs((p[a], p[b], p[c]) for p in cells):
            plan.append(box)
            if len(plan) >= limit:
                break
        else:
            best = plan
            inverse = [order.index(i) for i in range(3)]
            limit = len(plan)
            if limit == 2:  # A single cuboid was already ruled out.
                break
    if best is None:
        raise ValueError('拟合零件超过 max_parts')
    for lo, size in best:
        yield _part('cube', [lo[i] for i in inverse], [size[i] for i in inverse], color)


def _closes_gap(cells, added):
    # If two source cells bracket a new cell on any axis, keep the opening,
    # including thin through-holes that the volume error alone would ignore.
    for axis, (a, b) in enumerate(_RADIAL):
        lines = {(p[a], p[b]): [] for p in added}
        for p in cells:
            line = lines.get((p[a], p[b]))
            if line is not None:
                line.append(p[axis])
        if any(line and max(line) - min(line) + 1 > len(line) for line in lines.values()):
            return True
    return False


def _candidates(lo, size):
    if min(size) >= 3:
        yield 'sphere', lo, size, 1, 1
    for axis, (a, b) in enumerate(_RADIAL):
        if min(size[a], size[b]) < 3:
            continue
        yield 'cylinder', lo, size, axis, 1
        if size[axis] < 3:
            continue
        # An even-width cone's tip can have no voxel centre in the last
        # layers. Recover possible heights from the closest radial sample.
        nearest = math.hypot(*(1 / d if d % 2 == 0 else 0 for d in (size[a], size[b])))
        start = math.ceil((size[axis] - 0.5) / (1 - nearest) - 1e-12)
        stop = math.ceil((size[axis] + 0.5) / (1 - nearest) - 1e-12)
        for height in range(start, stop):
            dims = list(size)
            dims[axis] = height
            yield 'cone', lo, dims, axis, 1
            shifted = list(lo)
            shifted[axis] -= height - size[axis]
            yield 'cone', shifted, dims, axis, -1


def _curve(cells, color, lo, size, grid, taken, tolerance):
    best = None
    limit = tolerance
    for candidate in _candidates(lo, size):
        if math.prod(candidate[2]) > 8 * len(cells):
            continue
        added = set()
        hits = 0
        max_extra = math.ceil(limit * len(cells) / (1 - limit))
        for p in _cells(*candidate):
            if p in cells:
                hits += 1
            elif p in grid or p in taken or len(added) + 1 > max_extra:
                break
            else:
                added.add(p)
        else:
            missing = len(cells) - hits
            error = (missing + len(added)) / (len(cells) + len(added))
            if error > limit or (added and _closes_gap(cells, added)):
                continue
            # Do not bridge a narrow gap to a different component or a
            # protected collision surface, even when the colours match.
            if any(q not in cells and (q in grid or q in taken)
                   for x, y, z in added
                   for q in ((x-1, y, z), (x+1, y, z), (x, y-1, z),
                             (x, y+1, z), (x, y, z-1), (x, y, z+1))):
                continue
            shape, origin, dims, axis, sign = candidate
            best = _part(shape, origin, dims, color, axis, sign), added, missing
            if not error:
                break
            limit = error
    return best


def _cylinder_axis(cells):
    # Integer moments make this independent of traversal order. Removing the
    # mean variance makes the unique axis dominant for both rods and disks.
    n = len(cells)
    sums = [sum(p[i] for p in cells) for i in range(3)]
    matrix = [[n*sum(p[i]*p[j] for p in cells) - sums[i]*sums[j]
               for j in range(3)] for i in range(3)]
    trace = sum(matrix[i][i] for i in range(3))
    matrix = [[3*x - (trace if i == j else 0) for j, x in enumerate(row)]
              for i, row in enumerate(matrix)]
    axis = max(matrix, key=lambda row: math.hypot(*row))
    for _ in range(24):
        vec = [sum(a*b for a, b in zip(row, axis)) for row in matrix]
        length = math.hypot(*vec)
        if not length:
            return None
        axis = [v / length for v in vec]
    # Near a grid axis, the two sampled end layers can underestimate a short
    # cylinder's full height by almost a cell. Keep the grid-aligned plan.
    if max(map(abs, axis)) >= math.cos(math.radians(3)):
        return None
    return [x / n + 0.5 for x in sums], axis


def _axis_candidates(cells, grid):
    frame = _cylinder_axis(cells)
    if frame:
        yield frame
    # A short barrel can have nearly equal variance in every direction.
    # Its cap touching a different colour still gives a well-defined normal.
    contacts = {}
    for x, y, z in cells:
        for q in ((x-1, y, z), (x+1, y, z), (x, y-1, z),
                  (x, y+1, z), (x, y, z-1), (x, y, z+1)):
            if q in grid and q not in cells:
                face = ((x+q[0])/2, (y+q[1])/2, (z+q[2])/2)
                contacts.setdefault(tuple(grid[q]), []).append(face)
    for color in sorted(contacts, key=lambda k: (-len(contacts[k]), k))[:2]:
        points = contacts[color]
        if len(points) >= 12:
            cap = _cylinder_axis(points)
            if cap:
                yield [sum(p[i] for p in cells)/len(cells)+.5 for i in range(3)], cap[1]


def _tilted_cylinder(cells, color, tolerance, center, axis):
    points = [_project(p, center, axis) for p in cells]
    offset = (min(points)[0] + max(points)[0]) / 2
    center = [c + offset*u for c, u in zip(center, axis)]
    samples = sorted((abs(t - offset), r) for t, r in points)
    n = len(samples)
    # For a few possible cap heights, find the first empty radial sample.
    # Any larger radius would introduce a cell. Keep a small float32 margin
    # on both boundaries and verify the rounded part again below.
    guard = 1e-5 + 1e-7*max(map(abs, center))
    heights = sorted({samples[n-1-int(n*tolerance*i/8)][0] + guard for i in range(9)})
    radius = max(r for t, r in samples) + guard
    ranges = _bounds(center, axis, heights[-1] + guard, radius + guard)
    if math.prod(map(len, ranges)) > 32*n:
        return None
    limits = [radius] * len(heights)
    for cell in product(*ranges):
        if cell in cells:
            continue
        t, r = _project(cell, center, axis)
        i = bisect_left(heights, abs(t) - guard)
        if i < len(heights):
            limits[i] = min(limits[i], r - guard)
    best = None
    hits = 0
    for half, limit in zip(heights, limits):
        radius = min(radius, limit)
        if radius <= guard:
            break
        kept = [r for t, r in samples if t <= half and r <= radius - guard]
        if len(kept) > hits:
            best = half, max(kept) + guard
            hits = len(kept)
    if not best or (n - hits) / n > tolerance:
        return None
    half, radius = best
    pitch = math.atan2(math.hypot(axis[0], axis[2]), axis[1])
    yaw = math.atan2(axis[0], axis[2])

    def rounded(values):
        return list(struct.unpack('<3f', struct.pack('<3f', *values)))

    rotation = rounded([math.degrees(pitch), math.degrees(yaw), 0])
    scale = rounded([2*radius, 2*half, 2*radius])
    center = rounded(center)
    if tuple(rotation) in _ORIENTATION:
        return None
    recovered, _ = _tilted_cells(center, rotation, scale, 40*n)
    missing = n
    for cell in recovered:
        if cell not in cells:
            return None
        missing -= 1
    if missing / n > tolerance:
        return None
    part = {'shape': 'cylinder', 'position_m': center, 'rotation_deg': rotation,
            'scale': scale, 'color': list(color), 'solid': False}
    return part, set(), missing


def fit_grid(grid, *, tolerance=0.0, max_parts=100000, blocked=()):
    """Compress coloured voxels subject to a per-component 1-IoU limit.

    Zero tolerance uses only exact cuboids. Otherwise a non-box component
    may become one primitive or a smaller exact set of section strips.
    No candidate may overwrite another component, a previous approximation
    or a cell reserved by the caller in blocked.
    """
    if not isinstance(grid, dict) or not grid:
        raise ValueError('体素网格需要非空字典')
    if type(tolerance) not in (int, float) or not 0 <= tolerance < 1:
        raise ValueError('tolerance 需要大于等于 0 且小于 1')
    if type(max_parts) is not int or max_parts <= 0:
        raise ValueError('max_parts 需要正整数')
    parts = []
    taken = set()
    occupied = grid.keys() | set(blocked) if blocked else grid
    missing = count = 0
    for cells, color in _components(grid):
        if len(parts) == max_parts:
            raise ValueError('拟合零件超过 max_parts')
        count += 1
        if len(cells) == 1:
            parts.append(_part('cube', next(iter(cells)), (1, 1, 1), color))
            continue
        lo = [min(p[i] for p in cells) for i in range(3)]
        size = [max(p[i] for p in cells) + 1 - lo[i] for i in range(3)]
        volume = math.prod(size)
        if volume == len(cells):
            parts.append(_part('cube', lo, size, color))
            continue
        curve = None
        if tolerance and volume <= 8 * len(cells):
            curve = _curve(cells, color, lo, size, occupied, taken, tolerance)
        if tolerance and min(size) > 1 and len(cells) >= 24 and volume <= 32 * len(cells):
            limit = tolerance
            if curve:
                _, added, lost = curve
                limit = (len(added) + lost) / (len(cells) + len(added))
            if limit:
                for center, axis in _axis_candidates(cells, grid):
                    candidate = _tilted_cylinder(cells, color, limit, center, axis)
                    if candidate and (not curve or candidate[2] / len(cells) < limit):
                        curve, limit = candidate, candidate[2] / len(cells)
                        if not limit:
                            break
        if curve:
            part, added, lost = curve
            parts.append(part)
            taken.update(added)
            missing += lost
        elif tolerance and len(cells) >= 8:
            best = list(_boxes(cells, color, len(cells)))
            for candidate in section_plans(cells, color, len(best), occupied):
                if len(candidate) >= len(best):
                    continue
                try:
                    sampled = raster_grid(candidate, max_cells=len(cells))
                except ValueError:
                    continue
                if sampled.keys() == cells:
                    best = candidate
            if len(parts) + len(best) > max_parts:
                raise ValueError('拟合零件超过 max_parts')
            parts.extend(best)
        else:
            parts.extend(_boxes(cells, color, max_parts - len(parts)))
    return parts, {
        'components': count, 'added_cells': len(taken), 'missing_cells': missing,
        'shape_counts': dict(Counter(p['shape'] for p in parts)),
    }
