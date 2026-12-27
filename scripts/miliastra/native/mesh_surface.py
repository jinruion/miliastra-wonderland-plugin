"""Opt-in solid interiors and UV-coloured, two-sided decoration panels."""
import math

from .mesh_direct import _cross, _dot, _part, _recognize, _sub, _unit
from .mesh_fit import _components, _panels
from .mesh_texture import TextureColor, _LINEAR, srgb


def solid_core(grid):
    """Keep the colour of every face adjacent to air, including interior walls."""
    if not grid or len(set(grid.values())) == 1:
        return grid, 0
    core = (200, 200, 200)
    result = grid.copy()
    changed = 0
    for (x, y, z), color in grid.items():
        if (color != core and (x-1, y, z) in grid and (x+1, y, z) in grid
                and (x, y-1, z) in grid and (x, y+1, z) in grid
                and (x, y, z-1) in grid and (x, y, z+1) in grid):
            result[x, y, z] = core
            changed += 1
    return result, changed


def _breaks(values, size):
    low, high = min(values), max(values)
    # Atlas endpoints stored as float32 (e.g. 1/3) can otherwise produce
    # a sub-micron strip sampled from a neighbouring island.
    eps = min(1e-5, (high-low)*size/4)
    start, end = math.floor(low*size+eps) + 1, math.ceil(high*size-eps)
    if end-start > 65535 or max(abs(low), abs(high)) > 1e6:
        raise ValueError('UV 跨度过大，请缩小贴图或减少重复')
    return [low, *(i/size for i in range(start, end)), high]


def _regions(texture, uv, work):
    """Merge equal horizontal runs vertically. Never span a masked texel."""
    u, v = zip(*uv)
    xs, ys = _breaks(u, texture.width), _breaks(v, texture.height)
    work[0] -= (len(xs)-1)*(len(ys)-1)
    if work[0] < 0:
        raise ValueError('UV 分区工作量过大，请缩小贴图或减少重复')
    active = {}
    for y, top in zip(ys, ys[1:]):
        row = {}
        start, last = xs[0], None
        for x, right in zip(xs, xs[1:]):
            coord = ((x+right)/2, (y+top)/2)
            color = texture.sample(*coord) if texture.visible(*coord) else None
            if color != last:
                if last is not None:
                    key = (start, x, last)
                    row[key] = active.pop(key, y)
                start, last = x, color
        if last is not None:
            key = (start, xs[-1], last)
            row[key] = active.pop(key, y)
        for (a, b, rgb), bottom in active.items():
            yield a, b, bottom, y, rgb
        active = row
    for (a, b, rgb), bottom in active.items():
        yield a, b, bottom, ys[-1], rgb


def _sheet(group):
    """A single affine, orthogonal UV chart on a complete planar rectangle."""
    a, b, c, paint = group[0]
    if (len(group) < 2 or any(not isinstance(f[3], TextureColor)
            or f[3].texture is not paint.texture or any(t != paint.factors[0] for t in f[3].factors)
            for f in group)):
        return None
    (u, v), (i, j), (s, t) = paint.uv
    det = (i-u)*(t-v) - (j-v)*(s-u)
    if abs(det) < 1e-14:
        return None
    edges = list(zip(_sub(b, a), _sub(c, a)))
    du = tuple(((t-v)*x - (j-v)*y)/det for x, y in edges)
    dv = tuple(((i-u)*y - (s-u)*x)/det for x, y in edges)
    w, h = math.hypot(*du), math.hypot(*dv)
    if not w*h or abs(_dot(du, dv)) > 1e-6*w*h:
        return None

    def point(x, y):
        return tuple(p + (x-u)*d + (y-v)*e for p, d, e in zip(a, du, dv))

    rect = _recognize(group, False, 0)
    if not rect:
        return None
    width, height, depth = rect['scale']
    eps = 1e-6*min(width, height)
    vertices = []
    for face in group:
        for p, uv in zip(face[:3], face[3].uv):
            if math.dist(p, point(*uv)) > eps:
                return None
            vertices.append(uv)
    xs, ys = zip(*vertices)
    if abs((max(xs)-min(xs))*(max(ys)-min(ys))*w*h - width*height) > 1e-6*width*height:
        return None
    x, y = _unit(du), _unit(dv)
    return vertices, point, (x, y, _cross(x, y)), w, h, depth


def _clip(poly, index, cut, sign):
    """Clip in UV space while carrying barycentric coordinates, even for collapsed UVs."""
    out = []
    for a, b in zip(poly[-1:] + poly[:-1], poly):
        start, end = (a[index]-cut)*sign, (b[index]-cut)*sign
        if start*end < 0:
            t = start/(start-end)
            out.append(tuple(x+(y-x)*t for x, y in zip(a, b)))
        if end >= 0:
            out.append(b)
    return out


def _paint_face(face, work):
    a, b, c, paint = face
    edges = list(zip(a, _sub(b, a), _sub(c, a)))
    polygon = [(*uv, s, t) for uv, (s, t) in zip(paint.uv, ((0, 0), (1, 0), (0, 1)))]
    for left, right, low, high, _ in _regions(paint.texture, paint.uv, work):
        poly = polygon
        for axis, value, sign in ((0, left, 1), (0, right, -1), (1, low, 1), (1, high, -1)):
            poly = _clip(poly, axis, value, sign)
        if len(poly) < 3:
            continue
        points = [tuple(p+s*x+t*y for p, x, y in edges) for _, _, s, t in poly]
        rgb = paint.sample(*(sum(col)/len(poly) for col in list(zip(*poly))[2:]))
        p = points[0]
        for q, r in zip(points[1:], points[2:]):
            area = math.hypot(*_cross(_sub(q, p), _sub(r, p)))
            if area <= 1e-14:
                continue
            height = area / max(math.dist(p, q), math.dist(p, r), math.dist(q, r))
            yield from _panels(p, q, r, rgb, min(.01, height/8))


def _paint_group(group, work):
    sheet = _sheet(group)
    if sheet:
        uv, point, axes, w, h, depth = sheet
        paint = group[0][3]
        for a, b, c, d, rgb in _regions(paint.texture, uv, work):
            part = _part('cube', point((a+b)/2, (c+d)/2), axes, ((b-a)*w, (d-c)*h, depth))
            part['color'] = [srgb(_LINEAR[v]*f) for v, f in zip(rgb, paint.factors[0])]
            yield part
    else:
        for face in group:
            if isinstance(face[3], TextureColor):
                yield from _paint_face(face, work)
            else:
                yield from _panels(*face, thickness=.01)


def paint_surfaces(faces, budget):
    """Reserve the complete painted surfaces before any adaptive sampling attempts."""
    work, parts, matched = [1000000], [], set()
    for group, closed in _components(faces):
        paints = [f[3] for f in group if isinstance(f[3], TextureColor)]
        if not paints or (closed and all(p.texture.alpha is None for p in paints)):
            continue
        for panel in _paint_group(group, work):
            if len(parts) >= budget:
                raise ValueError('UV 分区超过零件预算，请简化贴图或增加 --budget')
            parts.append(panel)
        matched.update(map(id, group))
    residual = [f for f in faces if id(f) not in matched]
    if not parts and not residual:
        raise ValueError('UV 遮罩后没有可见的表面')
    return parts, residual, {'uv_triangles': len(matched), 'uv_parts': len(parts)}
