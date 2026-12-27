"""Extract a capped round attachment welded to a planar face of a closed solid."""
import math

from .mesh_direct import _EPS, _cap_axes, _cross, _dot, _recognize, _sub, detect
from .mesh_fit import _components


def _edges(face):
    a, b, c = face[:3]
    return ((a, b), (b, c), (c, a))


def _normal(face):
    a, b, c = face[:3]
    return _cross(_sub(b, a), _sub(c, a))


def _rim(group):
    edges = {edge for f in group for edge in _edges(f)}
    return sorted((a, b) for a, b in edges if (b, a) not in edges)


def _candidate(side, planes, axis, orientation, tolerance):
    """The base adjoins an *outside* plane and the far end must be a full cap or tip."""
    color = side[0][3]
    if len(side) < 12 or any(f[3] != color for f in side):
        return None
    levels = {p: _dot(p, axis) for f in side for p in f[:3]}
    low, high = min(levels.values()), max(levels.values())
    eps = _EPS*(high-low)
    if not eps:
        return None
    base, lid = [], []
    cap = None
    for a, b in _rim(side):
        plane, adjacent, boundary = planes[b, a]
        # A planar disk whose entire boundary meets this side may form
        # the lid. A collar at the base must continue away from the axis.
        if boundary > 0:
            if cap is not None and cap is not plane:
                return None
            cap = plane
            lid.append((a, b))
        else:
            base.append((a, b, adjacent))
    if len(base) < 12 or (cap and len(lid) != planes[lid[0][1], lid[0][0]][2]):
        return None
    here = levels[base[0][0]]
    if min(abs(here-low), abs(here-high)) > eps:
        return None
    far, sign = (high, 1) if here-low < eps else (low, -1)
    if any(abs(levels[p]-far) > eps for edge in lid for p in edge):
        return None
    center = tuple(math.fsum(col)/len(base) for col in zip(*(a for a, _, _ in base)))
    material = base[0][2][3]
    patch = []
    for a, b, adjacent in base:
        if abs(levels[a]-here) > eps or abs(levels[b]-here) > eps or adjacent[3] != material:
            return None
        n = _normal(adjacent)
        # A blind bore has the opposite orientation. Do not turn it into a peg.
        if orientation*sign*_dot(n, axis) <= 0 or _dot(n, _cross(_sub(b, a), _sub(center, a))) <= 0:
            return None
        patch.append((a, b, center, material))
    group = side + (cap or [])
    if any(f[3] != color for f in group):
        return None
    part = _recognize(group + patch, True, min(.04, tolerance))
    if not part or part['shape'] not in ('cylinder', 'cone'):
        return None
    part['color'] = list(color)
    return part, group, patch


def _extract(faces, tolerance):
    # Consistent oriented two-manifold edges and genus zero are mandatory.
    shell = [(*(tuple(round(x, 9) for x in p) for p in f[:3]), f[3]) for f in faces]
    edges = {edge for f in shell for edge in _edges(f)}
    if (len(edges) != 3*len(shell) or any((b, a) not in edges for a, b in edges)
            or len({a for a, b in edges})-len(edges)//2+len(shell) != 2):
        return None
    normals = list(map(_normal, shell))
    if any(not math.hypot(*n) for n in normals):
        return None
    origin = shell[0][0]
    volume = math.fsum(_dot(_sub(f[0], origin), n) for f, n in zip(shell, normals))
    if not volume:
        return None
    for axis in _cap_axes(normals):
        flat, curved = [], []
        for f, n in zip(shell, normals):
            parallel = math.hypot(*_cross(n, axis)) <= _EPS*math.hypot(*n)
            (flat if parallel else curved).append(f)
        # Match a disk only if its boundary touches just one side patch.
        # A plane around an attachment necessarily also has an outer edge.
        sides = [group for group, _ in _components(curved)]
        owners = {edge: i for i, group in enumerate(sides) for edge in _rim(group)}
        planes = {}
        for plane, _ in _components(flat):
            rim = _rim(plane)
            size = len(rim) if len({owners[b, a] for a, b in rim}) == 1 else -1
            for f in plane:
                for edge in _edges(f):
                    planes[edge] = plane, f, size
        parts, removed, added = [], set(), []
        for side in sides:
            candidate = _candidate(side, planes, axis, volume, tolerance)
            if candidate:
                part, group, patch = candidate
                parts.append(part)
                removed.update(map(id, group))
                added.extend(patch)
        if parts:
            residual = [f for f in shell if id(f) not in removed] + added
            groups = list(_components(residual))
            if len(groups) == 1 and groups[0][1]:
                return parts, residual, len(removed), len(added)
    return None


def detect_patches(faces, tolerance):
    """Reclose the parent and budget the resulting solids and residual together."""
    parts, residual = [], []
    stats = {'local_curves': 0, 'local_triangles': 0, 'restored_triangles': 0}
    for group, closed in _components(faces):
        if not closed or len(group) < 24 or any(hasattr(f[3], 'sample') for f in group):
            residual.extend(group)
            continue
        result = _extract(group, tolerance)
        if not result:
            residual.extend(group)
            continue
        curves, parent, removed, added = result
        stats['local_curves'] += len(curves)
        stats['local_triangles'] += removed
        stats['restored_triangles'] += added
        parts.extend(curves)
        bodies, leftover, _ = detect(parent, tolerance=tolerance)
        parts.extend(bodies)
        residual.extend(leftover)
    stats['residual_triangles'] = len(residual)
    return parts, residual, stats
