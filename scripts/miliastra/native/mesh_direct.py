"""Recognize native shapes in static triangle meshes before rasterization.

Work in metres in the game frame. Only replace whole connected components:
an unmatched seam, bevel, aperture or material boundary stays with the sampler.
"""
from collections import Counter, defaultdict
from itertools import combinations
import math

from .mesh_fit import _components


_EPS = 2e-5  # relative round-off in exported vertex positions
_IDENTITY = ((1, 0, 0), (0, 1, 0), (0, 0, 1))


def _sub(a, b):
    return a[0]-b[0], a[1]-b[1], a[2]-b[2]


def _dot(a, b):
    return a[0]*b[0] + a[1]*b[1] + a[2]*b[2]


def _cross(a, b):
    return (a[1]*b[2] - a[2]*b[1], a[2]*b[0] - a[0]*b[2], a[0]*b[1] - a[1]*b[0])


def _unit(a):
    length = math.hypot(*a)
    return tuple(v / length for v in a)


def _world(origin, axes, p):
    return tuple(x + sum(d*v for d, v in zip(row, p)) for x, row in zip(origin, zip(*axes)))


def _part(shape, center, axes, size):
    # Local basis columns are the columns of Ry Rx Rz (Unity).
    x, y, z = axes
    h = math.hypot(z[0], z[2])
    pitch = math.atan2(-z[1], h)
    if h < 1e-10:
        yaw, roll = math.atan2(-x[2], x[0]), 0
    else:
        yaw, roll = math.atan2(z[0], z[2]), math.atan2(x[1], y[1])
    return {'shape': shape, 'position_m': list(center), 'scale': list(size), 'solid': False,
            'rotation_deg': list(map(math.degrees, (pitch, yaw, roll)))}


def _box(points, faces, normals, boundary):
    """Check all six supporting planes or the entire boundary of a tiled rectangle."""
    z = _unit(max(normals, key=lambda v: math.hypot(*v)))
    if boundary:
        a, b = max(boundary, key=lambda e: math.dist(*e))
        x = _sub(b, a)
    else:
        x = max((n for n in normals if abs(_dot(z, n)) < _EPS * math.hypot(*n)),
                key=lambda v: math.hypot(*v), default=None)
        if x is None:
            return None
    if not math.hypot(*_cross(z, x)):
        return None
    y = _unit(_cross(z, x))
    axes = (_cross(y, z), y, z)
    projected = {p: tuple(_dot(p, axis) for axis in axes) for p in points}
    coords = list(zip(*projected.values()))
    lo, hi = tuple(map(min, coords)), tuple(map(max, coords))
    w, h, d = _sub(hi, lo)
    eps = _EPS * (min(w, h) if boundary else min(w, h, d))
    if eps <= 0:
        return None
    area = sum(math.hypot(*n) for n in normals) / 2
    if boundary:
        if d > eps or abs(area - w*h) > _EPS*w*h:
            return None
        length = sum(math.dist(a, b) for a, b in boundary)
        if abs(length - 2*(w+h)) > _EPS*(w+h):
            return None
        sides = boundary
        size = (w, h, min(.01, min(w, h) / 8))
    else:
        target = 2*(w*h + w*d + h*d)
        if abs(area-target) > _EPS*target:
            return None
        sides = faces
        size = (w, h, d)
    for side in sides:
        if not any(all(abs(projected[p][i]-v) <= eps for p in side)
                   for i in range(2 if boundary else 3) for v in (lo[i], hi[i])):
            return None
    center = _world((0, 0, 0), axes, [(a+b)*.5 for a, b in zip(lo, hi)])
    return _part('cube', center, axes, size)


def _solve(matrix, rhs):
    """Partial pivoting for small (at most 9 by 9) normalized systems."""
    rows = [list(row) + [y] for row, y in zip(matrix, rhs)]
    for i in range(len(rows)):
        j = max(range(i, len(rows)), key=lambda k: abs(rows[k][i]))
        if abs(rows[j][i]) < 1e-10:
            return None
        rows[i], rows[j] = rows[j], rows[i]
        pivot = [a / rows[i][i] for a in rows[i]]
        for k, row in enumerate(rows):
            if k != i:
                rows[k] = [x - row[i]*y for x, y in zip(row, pivot)]
        rows[i] = pivot
    return [row[-1] for row in rows]


def _eigen(matrix):
    """Jacobi rotations of a symmetric 2D or 3D quadratic form."""
    n = len(matrix)
    axes = [list(row[:n]) for row in _IDENTITY[:n]]
    for _ in range(20):
        i, j = max(combinations(range(n), 2), key=lambda pair: abs(matrix[pair[0]][pair[1]]))
        if abs(matrix[i][j]) < 1e-12:
            break
        angle = .5 * math.atan2(2*matrix[i][j], matrix[i][i]-matrix[j][j])
        c, s = math.cos(angle), math.sin(angle)
        for row in matrix:
            row[i], row[j] = c*row[i]+s*row[j], c*row[j]-s*row[i]
        for rows in (matrix, axes):
            for k in range(n):
                a, b = rows[i][k], rows[j][k]
                rows[i][k], rows[j][k] = c*a+s*b, c*b-s*a
    return axes, [matrix[i][i] for i in range(n)]


def _ellipsoid(points, n):
    """Fit x'Ax + b'x = 1. The caller checks *every* face against this proposal."""
    if len(points) < (12 if n == 2 else 32):
        return None
    center = [sum(col)/len(points) for col in zip(*points)]
    length = max(math.dist(p, center) for p in points)
    if length <= 0:
        return None
    pairs = list(combinations(range(n), 2))
    m = 2*n + len(pairs)
    matrix, rhs = [[0.] * m for _ in range(m)], [0.] * m
    # Bound proposal cost independently of tessellation density.
    for p in points[::max(1, len(points)//256)]:
        q = [(a-b)/length for a, b in zip(p, center)]
        row = [v*v for v in q] + [2*q[i]*q[j] for i, j in pairs] + q
        for i, x in enumerate(row):
            rhs[i] += x
            for j, y in enumerate(row):
                matrix[i][j] += x*y
    coefficients = _solve(matrix, rhs)
    if not coefficients:
        return None
    a = [[0.] * n for _ in range(n)]
    for i in range(n):
        a[i][i] = coefficients[i]
    for (i, j), v in zip(pairs, coefficients[n:]):
        a[i][j] = a[j][i] = v
    b = coefficients[-n:]
    offset = _solve(a, [-.5*v for v in b])
    if not offset:
        return None
    scale = 1 - .5*sum(x*y for x, y in zip(offset, b))
    axes, values = _eigen(a)
    if min(values) <= 0 or scale <= 0:
        return None
    return ([x+length*y for x, y in zip(center, offset)], axes,
            [length*math.sqrt(scale/d) for d in values])


def _sphere(points, faces, tolerance):
    fit = _ellipsoid(points, 3)
    if not fit:
        return None
    center, axes, radii = fit
    coords = {}
    for p in points:
        v = tuple(_dot(_sub(p, center), axis)/r for r, axis in zip(radii, axes))
        if abs(math.hypot(*v)-1) > _EPS:
            return None
        coords[p] = v
    # On a unit sphere the distance to the triangle plane lower-bounds all
    # radii in that triangle. Reject large flat facets even if the vertices fit.
    for tri in faces:
        a, b, c = map(coords.get, tri)
        normal = _cross(_sub(b, a), _sub(c, a))
        if abs(_dot(a, normal)) < (1-tolerance)*math.hypot(*normal):
            return None
    return _part('sphere', center, axes, [2*r for r in radii])


def _round_body(points, faces, y, tolerance):
    """A cylinder or cone needs a full planar base and short enough side chords."""
    x = _unit(_cross(y, min(_IDENTITY, key=lambda v: abs(_dot(v, y)))))
    z = _cross(x, y)
    elevations = {p: _dot(p, y) for p in points}
    low = min(elevations.values())
    height = max(elevations.values()) - low
    if height <= 0:
        return None
    t = {p: (v-low)/height for p, v in elevations.items()}
    caps = set()
    sides = []
    for tri in faces:
        if max(map(t.get, tri)) <= _EPS:
            caps.add(0)
        elif min(map(t.get, tri)) >= 1-_EPS:
            caps.add(1)
        else:
            sides.append(tri)
    if not caps or not sides:
        return None
    cone = len(caps) == 1
    if 0 not in caps:
        y, z = tuple(-v for v in y), tuple(-v for v in z)
        low = -(low+height)
        t = {p: 1-h for p, h in t.items()}
    rim = dict.fromkeys(p for tri in sides for p in tri if t[p] <= _EPS)
    fit = _ellipsoid([(_dot(x, p), _dot(z, p)) for p in rim], 2)
    if not fit:
        return None
    (u, v), axes, (a, b) = fit
    center = _world((0, 0, 0), (x, y, z), (u, low+height*.5, v))
    x = tuple(axes[0][0]*i + axes[0][1]*j for i, j in zip(x, z))
    z = _cross(x, y)
    directions = {}
    for p in points:
        d = _sub(p, center)
        i, j = _dot(x, d)/a, _dot(z, d)/b
        radius = math.hypot(i, j)
        target = 1-t[p] if cone else 1
        if radius > target+_EPS:
            return None
        if abs(radius-target) <= _EPS:
            directions[p] = (i/radius, j/radius) if radius > _EPS else None
    # A chord spanning angle theta has minimum radius cos(theta/2).
    limit = 2*(1-tolerance)**2 - 1
    for tri in sides:
        if not all(p in directions for p in tri):
            return None
        for p, q in combinations((directions[p] for p in tri if directions[p]), 2):
            if p[0]*q[0]+p[1]*q[1] < limit:
                return None
    return _part('cone' if cone else 'cylinder', center, (x, y, z), [2*a, height, 2*b])


def _cap_axes(normals):
    """Find likely caps without testing every normal against all faces."""
    votes = Counter()
    normal_sum = defaultdict(lambda: [0., 0., 0.])
    for n in normals:
        sign = 1 if max(n, key=abs) > 0 else -1
        key = tuple(round(sign*v, 3) for v in _unit(n))
        votes[key] += 1
        for i, v in enumerate(n):
            normal_sum[key][i] += sign*v
    for key, count in votes.most_common(3):
        if count < 4:
            break
        yield _unit(normal_sum[key])


def _recognize(group, closed, tolerance):
    faces = [tuple(tuple(round(x, 9) for x in p) for p in f[:3]) for f in group]
    points = list(dict.fromkeys(p for tri in faces for p in tri))
    center = tuple(sum(col)/len(points) for col in zip(*points))
    normals = [_cross(_sub(b, a), _sub(c, a)) for a, b, c in faces]
    # Orient faces outwards (or into one hemisphere on a sheet). Each interior
    # edge must then cancel exactly once. Reject folds, non-manifolds and holes.
    edges = {}
    for tri, normal in zip(faces, normals):
        if not math.hypot(*normal):
            return None
        a, b, c = tri
        if _dot(normal, _sub(a, center) if closed else normals[0]) < 0:
            b, c = c, b
        for p, q in ((a, b), (b, c), (c, a)):
            key = (p, q) if p < q else (q, p)
            if key not in edges:
                edges[key] = p
            elif edges[key] == q:
                edges[key] = None
            else:
                return None
    boundary = [edge for edge, start in edges.items() if start is not None]
    if bool(boundary) == closed or len(points)-len(edges)+len(group) != (2 if closed else 1):
        return None
    box = _box(points, faces, normals, boundary)
    if box or not closed or not tolerance:
        return box
    if len(points) < 13:
        return None
    body = None
    for axis in _cap_axes(normals):
        body = _round_body(points, faces, axis, tolerance)
        if body:
            break
    body = body or _sphere(points, faces, tolerance)
    if body:
        # A shallow spherical cap closed with a flat polygon can have every
        # vertex on a sphere. Its faces must also surround the fitted centre.
        for (p, _, _), n in zip(faces, normals):
            if _dot(n, _sub(p, center)) * _dot(n, _sub(p, body['position_m'])) <= 0:
                return None
    return body


def detect(triangles, *, tolerance=.04, only_sheets=False):
    """Return native parts, untouched residual triangles and recognition counts.

    The curve limit is a radial chord error, capped at 4% even if the later
    sampler is more permissive. Split colours only on complete solids or
    planar tiled rectangles. Never peel sheets off a closed volume.
    """
    parts, matched, sheets = [], set(), 0
    for component, closed in _components(triangles):
        if only_sheets and closed:
            continue
        if len(component) < 2 or any(hasattr(f[3], 'sample') for f in component):
            continue
        colors = defaultdict(list)
        for face in component:
            colors[face[3]].append(face)
        groups = [(component, closed)]
        if len(colors) > 1:
            if any(len(faces) < (4 if closed else 2) for faces in colors.values()):
                continue
            # Require both the complete sheet and every colour patch to be
            # rectangles. A fold or a cutout must survive the fallback.
            if not closed and not _recognize(component, False, 0):
                continue
            groups = [pair for faces in colors.values() for pair in _components(faces)]
            if any(flag != closed for _, flag in groups):
                continue
        proposals = []
        for group, flag in groups:
            part = _recognize(group, flag, min(.04, tolerance))
            if part is None:
                break
            part['color'] = list(group[0][3])
            proposals.append(part)
        else:
            matched.update(map(id, component))
            parts.extend(proposals)
            sheets += sum(not flag for _, flag in groups)
    residual = [f for f in triangles if id(f) not in matched]
    stats = {'direct_triangles': len(triangles)-len(residual), 'direct_parts': len(parts),
             'direct_shapes': dict(Counter(p['shape'] for p in parts)), 'direct_sheets': sheets,
             'residual_triangles': len(residual)}
    return parts, residual, stats
