"""World extents from placed GIL records. Never treat a guessed mesh or swept sphere as a hit."""
import math

from level_inventory import fields, vals
from miliastra.native.core import get
from miliastra.native.model_gia import HOST, SHAPES
from miliastra.native.scene import typed_record
from model_preview import MESHES, _rotate

ZERO = (0, 0, 0)
AXES = ((1, 0, 0), (0, 1, 0), (0, 0, 1))
WHITEBOX = frozenset(SHAPES.values())
VERTICES = {n: sorted({p for tri in mesh for p in tri}) for n, mesh in MESHES.items()
            if n in WHITEBOX and n not in (10009002, 10009008, 10009009)}


def _project(model, x, y, z):
    """Minimum and maximum of the transformed shape along a chosen world axis."""
    if model == 10009002:
        r = math.hypot(x, y, z) / 2
        return -r, r
    if model == 10009008:
        r = (math.hypot(x, z) + abs(y)) / 2
        return -r, r
    if model == 10009009:
        r = math.hypot(x, z) / 2
        return min(y/2, -y/2 - r), max(y/2, -y/2 + r)
    projected = [x*a + y*b + z*c for a, b, c in VERTICES[model]]
    return min(projected), max(projected)


def _parts(obj):
    host = obj['transform']['scale']
    if obj['model']['id'] != HOST:
        yield obj['model']['id'], ZERO, [tuple(s * x for x in axis) for axis, s in zip(AXES, host)]
    for child in obj.get('decorations', ()):
        transform = child['transform']
        # Keep the full linear transform, including shear from an unevenly scaled owner.
        offset = tuple(v * k for v, k in zip(transform['position_m'], host))
        columns = [tuple(v * k * s for v, k in zip(_rotate(axis, transform['rotation_deg']), host))
                   for axis, s in zip(AXES, transform['scale'])]
        yield child['model']['id'], offset, columns


def _pose(parts, pos, rotation):
    low, high = list(pos), list(pos)
    for model, offset, columns in parts:
        center = _rotate(offset, rotation)
        axes = zip(*(_rotate(col, rotation) for col in columns))
        for i, axis in enumerate(axes):
            a, b = _project(model, *axis)
            low[i] = min(low[i], pos[i] + center[i] + a)
            high[i] = max(high[i], pos[i] + center[i] + b)
    return low, high


def _motions(obj, ident, records):
    own = records[5].get(ident, b'')
    parent = records[4].get(obj['template']['id'], b'') if obj['template']['scope'] == 'project' else b''
    if typed_record(own, 7, 9, strict=True) or typed_record(parent, 8, 9, strict=True):
        raise ValueError('跟随目标位置未知')
    block = typed_record(own, 7, 4, strict=True)
    if block is None:
        block = typed_record(parent, 8, 4, strict=True)
    if block is None or not get(block, 2, 0):
        return []
    from miliastra.native.component_views import Movers
    raw = get(block, 14, default=b'')
    rows = Movers().read(raw, None)
    if not rows and vals(fields(raw), 1):
        raise ValueError('运动器格式未知')
    return rows


def _steps(mover, rotation):
    if mover['kind'] == 'straight' and mover.get('seconds', 0) > 0 and 'velocity' in mover:
        yield [v * mover['seconds'] for v in mover['velocity']], ZERO
    elif mover['kind'] == 'path' and mover.get('points'):
        for p in mover['points']:
            if p.get('curved') or p.get('seconds', 0) <= 0:
                raise ValueError('无法确定路径插值')
            yield _rotate(p.get('position_m', ZERO), rotation), p.get('rotation_deg', ZERO)
    else:
        raise ValueError('无法确定运动范围')


def _extent(obj, ident, records):
    pose = obj['transform']
    pos, rot = pose['position_m'], pose['rotation_deg']
    missing, parts = set(), []
    for model, offset, columns in _parts(obj):
        if model in WHITEBOX:
            parts.append((model, offset, columns))
        else:
            missing.add(model)
    low, high = _pose(parts, pos, rot)
    result = {'min_m': low, 'max_m': high, 'parts': len(parts)}
    if missing:
        result['unknown_models'] = sorted(missing)
    try:
        motions = _motions(obj, ident, records)
        radius = None
        if len(motions) > 1:
            raise ValueError('多个运动器的触发顺序未知')
        for mover in motions:
            result['motion'] = mover['name']
            prev, turn = pos, ZERO
            for shift, angles in _steps(mover, rot):
                current = [p + d for p, d in zip(pos, shift)]
                if not all(math.isfinite(v) for v in (*current, *angles)):
                    raise ValueError('路径数据无效')
                rotating = tuple(angles) != tuple(turn)
                # Endpoints suffice for a translation. For a rotating leg also test the midpoint.
                # A sphere encloses all intermediate poses; its overhang is only a warning.
                if rotating and parts:
                    if radius is None:
                        radius = max(math.hypot(*(offset[i] + sum(x * axis[i] for x, axis in zip(corner, columns))
                                                 for i in range(3))) for _, offset, columns in parts
                                     for corner in VERTICES[10009001])
                    sweep = result.setdefault('sweep', [list(pos), list(pos)])
                    for i in range(3):
                        sweep[0][i] = min(sweep[0][i], min(prev[i], current[i]) - radius)
                        sweep[1][i] = max(sweep[1][i], max(prev[i], current[i]) + radius)
                for t in ((0.5, 1) if rotating else (1,)):
                    at = [a + t*(b-a) for a, b in zip(prev, current)]
                    spin = [r + a + t*(b-a) for r, a, b in zip(rot, turn, angles)]
                    lo, hi = _pose(parts, at, spin)
                    for i in range(3):
                        low[i], high[i] = min(low[i], lo[i]), max(high[i], hi[i])
                prev, turn = current, angles
    except (ValueError, KeyError, OverflowError) as exc:
        result['unknown_motion'] = str(exc)
    return result


def entity_extents(root, objects):
    records = {n: {get(row, 1, 0): row for section in vals(root, n) for row in vals(fields(section), 1)}
               for n in (4, 5)}
    return {ident: _extent(obj, ident, records) for (kind, ident), obj in objects.items() if kind == 'entity'}
