"""Bounded section plans for curved solids, arches and hollow profiles."""
from collections import defaultdict
from itertools import groupby
import math
import struct


_PLANES = ((1, 2), (0, 2), (0, 1))
_DIAGONAL = math.sqrt(2)


def _single(values):
    return list(struct.unpack('<3f', struct.pack('<3f', *values)))


def diagonal_cells(center, rotation, scale, budget):
    """Read a rectangular strip rotated around exactly one grid axis."""
    if sorted(map(abs, rotation)) != [0, 0, 45] or min(scale) <= 0:
        raise ValueError('斜向条带需要绕单轴旋转 45 度')
    axis = next(i for i, v in enumerate(rotation) if v)
    a, b = _PLANES[axis]
    sign = (1 if rotation[axis] > 0 else -1) * (-1 if axis == 1 else 1)
    extent = (scale[a] + scale[b]) / (2 * _DIAGONAL)
    ranges = []
    for i, c in enumerate(center):
        d = scale[axis] / 2 if i == axis else extent
        ranges.append(range(math.ceil(c - d - 0.5), math.floor(c + d - 0.5) + 1))
    volume = math.prod(map(len, ranges))
    if not 0 < volume <= budget:
        raise ValueError('斜向条带包围盒无效或超过回读上限')

    def samples():
        for x in ranges[a]:
            dx = x + 0.5 - center[a]
            for y in ranges[b]:
                dy = y + 0.5 - center[b]
                if (abs(dx + sign*dy) * _DIAGONAL <= scale[a]
                        and abs(dy - sign*dx) * _DIAGONAL <= scale[b]):
                    point = [0, 0, 0]
                    point[a], point[b] = x, y
                    for z in ranges[axis]:
                        point[axis] = z
                        yield tuple(point)

    return samples(), volume


def _layer_part(axis, start, depth, color, x, y, w, h, angle=0, shape='cube'):
    a, b = _PLANES[axis]
    center = [0, 0, 0]
    center[a], center[b], center[axis] = x, y, start + depth / 2
    size = [0, 0, 0]
    size[a], size[b], size[axis] = w, h, depth
    rotation = [0, 0, 0]
    if shape == 'cylinder':
        size[1], size[axis] = size[axis], size[1]
        rotation = ((0, 0, -90), (0, 0, 0), (90, 0, 0))[axis]
    else:
        rotation[axis] = -angle if axis == 1 else angle
    return {'shape': shape, 'position_m': _single(center), 'rotation_deg': list(rotation),
            'scale': _single(size), 'color': list(color), 'solid': False}


def _disk(points, width, height, cx, cy):
    # For a sampled sphere the correct diameter of a slice is often fractional.
    # Fit between the furthest included and nearest excluded sample, not on one.
    if min(width, height) < 4 or abs(width - height) > 1 or width * height > 2 * len(points):
        return None
    outer = min(width, height) / 2 + 0.5
    for x in range(math.floor(cx - outer), math.ceil(cx + outer)):
        for y in range(math.floor(cy - outer), math.ceil(cy + outer)):
            if (x, y) not in points:
                outer = min(outer, math.hypot(x + 0.5 - cx, y + 0.5 - cy))
    inner = max(math.hypot(x + 0.5 - cx, y + 0.5 - cy) for x, y in points)
    if inner >= outer - 1e-5:
        return None
    return inner + outer


def _bands(points, diagonal, swap):
    """Group overlapping scanlines with matching endpoints into rectangles.

    In the 45 degree frame only lattice points with equal parity exist.
    Each endpoint can move one half-step over an unsampled position.
    """
    rows = defaultdict(list)
    step = 2 if diagonal else 1
    for x, y in points:
        if diagonal:
            x, y = x + y, y - x
        if swap:
            x, y = y, x
        rows[y].append(x)
    chains = []
    active = {}
    for y in sorted(rows):
        previous, active = active, {}
        for index, (_, group) in enumerate(groupby(enumerate(sorted(rows[y])), lambda p: p[1] - step*p[0])):
            line = [x for _, x in group]
            left, right = line[0], line[-1]
            chain = previous.get(index)
            if not chain or chain[-1][0] != y-1 or chain[-1][2] < left or chain[-1][1] > right:
                chain = []
                chains.append(chain)
            chain.append((y, left, right))
            active[index] = chain
    bands = []
    for chain in chains:
        i = 0
        while i < len(chain):
            top, first, last = chain[i]
            lo, hi = first - step + 1, last + step - 1
            j = i + 1
            while j < len(chain):
                _, left, right = chain[j]
                new_lo, new_hi = max(lo, left-step+1), min(hi, right+step-1)
                if new_lo > min(first, left) or new_hi < max(last, right):
                    break
                first, last = min(first, left), max(last, right)
                lo, hi = new_lo, new_hi
                j += 1
            if j == i+1:
                lo, hi = first - (step-1)/2, last + (step-1)/2
            bands.append((lo, hi, top, chain[j-1][0]))
            i = j
    for lo, hi, top, end in bands:
        u, v = (lo + hi)/2, (top + end)/2
        w, h = hi - lo + 1, end - top + 1
        if swap:
            u, v, w, h = v, u, h, w
        if diagonal:
            yield (u-v)/2 + 0.5, (u+v)/2 + 0.5, w/_DIAGONAL, h/_DIAGONAL, 45
        else:
            yield u + 0.5, v + 0.5, w, h, 0


def _side_contact(points, axis, levels, occupied):
    # The flat cap preserves a stack's layer boundaries, but at a lateral
    # contact a round wall can stop short of (or penetrate) its neighbour.
    a, b = _PLANES[axis]
    cell = [0, 0, 0]
    for x, y in points:
        for u, v in ((x-1, y), (x+1, y), (x, y-1), (x, y+1)):
            if (u, v) in points:
                continue
            cell[a], cell[b] = u, v
            for level in levels:
                cell[axis] = level
                if tuple(cell) in occupied:
                    return True
    return False


def _section(points, axis, levels, occupied):
    xs, ys = zip(*points)
    width, height = max(xs)-min(xs)+1, max(ys)-min(ys)+1
    cx, cy = min(xs) + width/2, min(ys) + height/2
    if width*height == len(points):
        return [(cx, cy, width, height, 0)]
    disk = _disk(points, width, height, cx, cy)
    if disk and not _side_contact(points, axis, levels, occupied):
        return [(cx, cy, disk, disk, 0, 'cylinder')]
    plans = (list(_bands(points, diagonal, swap))
             for diagonal in (False, True) for swap in (False, True))
    return min(plans, key=len)


def section_plans(cells, color, limit, occupied):
    """Try repeated cross-sections along each axis, stopping at the baseline."""
    for axis, (a, b) in enumerate(_PLANES):
        layers = defaultdict(set)
        for p in cells:
            layers[p[axis]].add((p[a], p[b]))
        plan, active = [], {}
        for points, levels in groupby(sorted(layers), layers.get):
            stack = list(levels)
            previous, active = active, {}
            for section in _section(points, axis, stack, occupied):
                if section in previous:
                    index = previous[section]
                    plan[index][1] += len(stack)
                else:
                    index = len(plan)
                    plan.append([stack[0], len(stack), section])
                active[section] = index
            if len(plan) >= limit:
                break
        else:
            yield [_layer_part(axis, start, depth, color, *section) for start, depth, section in plan]
