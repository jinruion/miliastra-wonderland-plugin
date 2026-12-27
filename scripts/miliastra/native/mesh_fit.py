"""Sample closed surfaces by scanline. Keep open and sub-cell pieces as thin panels."""
from collections import defaultdict
from itertools import zip_longest
import math

MAX_CELLS = 150000


def _groups(count, connections):
    """Connected sets in input order, including isolated faces."""
    roots = list(range(count))

    def root(i):
        while i != roots[i]:
            roots[i] = roots[roots[i]]
            i = roots[i]
        return i

    for i, j in connections:
        roots[root(i)] = root(j)
    groups = defaultdict(list)
    for i in range(count):
        groups[root(i)].append(i)
    return groups.values()


def _connections(edges, split):
    for adjacent in edges.values():
        if not split or len(adjacent) == 2:
            for i in adjacent[1:]:
                yield adjacent[0], i


def _components(triangles):
    """Keep each closed shell's ray crossings separate, including at shared walls."""
    edges = defaultdict(list)
    keys = []
    for i, face in enumerate(triangles):
        # Weld numerical noise (e.g. sin(pi) at a sphere's pole) for topology
        # only. Actual intersections still use the original metre coordinates.
        a, b, c = (tuple(round(x, 9) for x in p) for p in face[:3])
        keys.append(tuple((p, q) if p < q else (q, p) for p, q in ((a, b), (b, c), (c, a))))
        for key in keys[-1]:
            edges[key].append(i)
    for group in _groups(len(triangles), _connections(edges, False)):
        if any(len(edges[k]) > 2 for i in group for k in keys[i]):
            yield from _split_shells(triangles, group, keys)
        else:
            closed = all(len(edges[k]) == 2 for i in group for k in keys[i])
            yield [triangles[i] for i in group], closed


def _pair_layers(left, right, color):
    """Prefer same-material continuations where multiple caps share one rim."""
    by_color = defaultdict(list)
    for item in reversed(right):
        by_color[color(item)].append(item)
    pending = []
    for item in left:
        choices = by_color.get(color(item))
        if choices:
            yield item, choices.pop()
        else:
            pending.append(item)
    remaining = (v for values in by_color.values() for v in reversed(values))
    yield from zip_longest(pending, remaining)


def _split_shells(triangles, group, keys):
    """Split contacts before a parity scan can cancel overlapping interiors.

    Mesh writers often keep the triangles of each object together. In this
    case every shell closes independently, even when the next one reuses a
    wall. Validate each boundary instead of relying on source ordering alone.
    """
    paired, pending, start = [], {}, 0
    for end, i in enumerate(group, 1):
        for edge in keys[i]:
            pending[edge] = pending.get(edge, 0) + 1
        if any(pending[k] > 2 for k in keys[i]):
            break
        if 2*len(pending) == 3*(end-start) and end-start >= 4:
            paired.append(group[start:end])
            pending.clear()
            start = end
    if start == len(group):
        for shell in paired:
            # An interleaved prefix can contain several disconnected bodies.
            # Every edge now has degree two, so this pass cannot split again.
            yield from _components([triangles[i] for i in shell])
        return

    # For interleaved triangles, cut non-manifold edges. Identical copies of a
    # shared wall can still be stitched along its internal diagonals by layer.
    edges = defaultdict(list)
    for j, i in enumerate(group):
        for edge in keys[i]:
            edges[edge].append(j)

    def connections():
        yield from _connections(edges, True)
        for adjacent in edges.values():
            if len(adjacent) <= 2:
                continue
            copies = defaultdict(list)
            for j in adjacent:
                copies[tuple(sorted(keys[group[j]]))].append(j)
            if len(copies) == 2:
                for i, j in _pair_layers(*copies.values(), lambda k: triangles[group[k]][3]):
                    if i is not None and j is not None:
                        yield i, j

    patches = defaultdict(list)
    output = []
    for patch in _groups(len(group), connections()):
        faces = [group[j] for j in patch]
        counts = defaultdict(int)
        for i in faces:
            for edge in keys[i]:
                counts[edge] += 1
        if max(counts.values()) > 2:
            output.append((faces, False))
            continue
        rim = frozenset(k for k, n in counts.items() if n == 1)
        if rim:
            patches[rim].append(faces)
        else:
            output.append((faces, True))
    for patches_at_rim in patches.values():
        # Only cap an opening with a planar patch matching its entire rim.
        # Leave an ambiguous junction as panels, never guess its interior.
        caps, shells = [], []
        for patch in patches_at_rim:
            a, b, c = triangles[patch[0]][:3]
            u, v = _subtract(b, a), _subtract(c, a)
            normal = tuple(u[i]*v[j] - u[j]*v[i] for i, j in ((1, 2), (2, 0), (0, 1)))
            eps = math.hypot(*normal)*1e-8
            flat = all(abs(sum(x*y for x, y in zip(_subtract(p, a), normal))) <= eps
                       for i in patch for p in triangles[i][:3])
            (caps if flat else shells).append(patch)
        for shell, cap in _pair_layers(shells, caps, lambda patch: triangles[patch[0]][3]):
            if shell and cap:
                output.append((sorted(shell + cap), True))
            else:
                output.append((shell or cap, False))
    for faces, closed in sorted(output, key=lambda item: item[0][0]):
        yield [triangles[i] for i in faces], closed


def _subtract(a, b):
    return tuple(x - y for x, y in zip(a, b))


def _unit(v):
    length = math.hypot(*v)
    if not length:
        raise ValueError('三角面过于狭长，无法稳定拆分，请先清理退化三角面')
    return tuple(x / length for x in v)


def _panels(a, b, c, rgb, thickness):
    """Split along the altitude to the longest edge. 20001925 has legs +Y and -Z."""
    a, b, c = max(((a, b, c), (b, c, a), (c, a, b)), key=lambda t: math.dist(t[0], t[1]))
    for p, q, tip in ((a, b, c), (b, c, a), (c, a, b)):
        if abs(sum(i*j for i, j in zip(_unit(_subtract(q, p)), _unit(_subtract(tip, p))))) < 1e-8:
            yield _panel(p, q, tip, rgb, thickness)
            return
    direction = _unit(_subtract(b, a))
    distance = sum(i*j for i, j in zip(_subtract(c, a), direction))
    pivot = tuple(i + distance*j for i, j in zip(a, direction))
    for end in (a, b):
        yield _panel(pivot, end, c, rgb, thickness)


def _panel(p, q, tip, rgb, thickness):
    y, z = _unit(_subtract(q, p)), _unit(_subtract(p, tip))
    x = tuple(y[i]*z[j] - y[j]*z[i] for i, j in ((1, 2), (2, 0), (0, 1)))
    # Invert Ry Rx Rz. At the pole, choose zero roll.
    pitch = math.atan2(-z[1], math.hypot(z[0], z[2]))
    if math.hypot(z[0], z[2]) < 1e-10:
        yaw, roll = math.atan2(-x[2], x[0]), 0
    else:
        yaw, roll = math.atan2(z[0], z[2]), math.atan2(x[1], y[1])
    return {'template_id': 20001925, 'position_m': list(p), 'solid': False, 'color': list(rgb),
            'rotation_deg': list(map(math.degrees, (pitch, yaw, roll))),
            'scale': [thickness / .1, math.dist(p, q) / 1.3, math.dist(p, tip) / 2.7]}


def _scan(faces, origin, step, work, axis):
    # Nudge rays off shared edges in the projection.
    hits = defaultdict(list)
    order = (axis, (axis+1) % 3, (axis+2) % 3)
    for a, b, c, rgb in faces:
        (x, y, z), (i, j, k), (u, v, w) = [
            tuple((point[t]-origin[t])/step for t in order) for point in (a, b, c)]
        dy, dz, ey, ez = j-y, k-z, v-y, w-z
        det = dy*ez - dz*ey
        if abs(det) < 1e-14:
            continue
        rows = range(math.floor(min(y, j, v)), math.ceil(max(y, j, v)))
        columns = range(math.floor(min(z, k, w)), math.ceil(max(z, k, w)))
        work[0] -= len(rows)*len(columns)
        if work[0] < 0:
            raise ValueError('网格投影过于密集，请降低 --resolution 或简化网格')
        for row in rows:
            for column in columns:
                h, t = row + .500000031 - y, column + .500000073 - z
                s, r = (h*ez-t*ey)/det, (t*dy-h*dz)/det
                if min(s, r, 1-s-r) >= 0:
                    tint = rgb.sample(s, r) if hasattr(rgb, 'sample') else rgb
                    hits[row, column].append((x + s*(i-x) + r*(u-x), tint))
    return hits


def _volume(faces, origin, step, work):
    # Occupancy comes from one parity pass. For multicolour surfaces also
    # check the other axes so a differently painted roof or facade survives.
    grid, nearest = {}, {}
    axes = range(3) if any(hasattr(f[3], 'sample') or f[3] != faces[0][3] for f in faces) else range(1)
    for axis in axes:
        hits = _scan(faces, origin, step, work, axis)
        if not _fill(grid, nearest, hits, axis, work):
            return {}
    return grid


def _fill(grid, nearest, hits, axis, work):
    for (y, z), line in hits.items():
        if len(line) % 2:
            return False  # Ambiguous parity, use panels for the entire component.
        line.sort()
        for (lo, left), (hi, right) in zip(line[::2], line[1::2]):
            span = range(math.ceil(lo-.5), math.ceil(hi-.5))
            work[0] -= len(span)
            if work[0] < 0:
                raise ValueError('采样工作量过大，请降低 --resolution 或简化网格')
            for x in span:
                cell = (x, y, z) if axis == 0 else (z, x, y) if axis == 1 else (y, z, x)
                distance = min(x+.5-lo, hi-x-.5)
                if axis and (cell not in grid or distance >= nearest[cell]):
                    continue
                grid[cell] = left if 2*x + 1 < lo + hi else right
                nearest[cell] = distance
                if len(grid) > MAX_CELLS:
                    raise ValueError('采样超过体素上限，请降低 --resolution')
    return True


def sample_mesh(triangles, resolution, budget, *, work=None):
    points = [p for face in triangles for p in face[:3]]
    origin = [min(p[i] for p in points) for i in range(3)]
    step = max(max(p[i] for p in points) - origin[i] for i in range(3)) / resolution
    if step < 1e-6:
        raise ValueError('网格尺寸过小，请按米检查输入比例')
    grid, panels = {}, []
    counts = {'triangles': len(triangles), 'volumes': 0, 'panel_faces': 0, 'overlapping_cells': 0}
    if work is None:
        work = [4000000]
    for faces, closed in _components(triangles):
        volume = _volume(faces, origin, step, work) if closed else {}
        if volume:
            counts['volumes'] += 1
            counts['overlapping_cells'] += len(grid.keys() & volume.keys())
            grid.update(volume)
            if len(grid) > MAX_CELLS:
                raise ValueError('采样超过体素上限，请降低 --resolution')
        else:
            counts['panel_faces'] += len(faces)
            for face in faces:
                panels.extend(_panels(*face, thickness=min(.01, step / 8)))
                if len(panels) > budget:
                    raise ValueError('开放或未能体积采样的表面单独就已超过零件预算，请简化或封闭网格')
    return grid, panels, origin, step, counts
