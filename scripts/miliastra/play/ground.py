"""What a character can stand on and what stands in its way, as far as the level file tells.

Static horizontal boxes, planes and flat land carry the character. Other solid whiteboxes can only block.
Native model bounds locate uncertain collisions along a path; they never prove a model walkable.
"""
import math
from dataclasses import dataclass
from functools import lru_cache

from level_inventory import container, fields, unique, vals
from miliastra.native.model_gia import SHAPES
from miliastra.native.scene_settings import CELL_METRES, _is_preset, scene_box, terrain_settings
from miliastra.native.spawn import BOX, HEIGHT, RADIUS, SOLE, STEP, solid
from miliastra.native.world import WHITEBOX, read_world, world_parts

STRIDE = .10                    # metres between two looks at the ground
SPEED = 4.                      # metres a second
EPS = 1e-6
FOOT = [(0, 0)] + [(RADIUS * .8 * math.cos(i * math.pi / 4), RADIUS * .8 * math.sin(i * math.pi / 4)) for i in range(8)]
FOOT_OFFSETS = tuple(sorted({round(dx, 12) for dx, _ in FOOT}))


def outside(scene, point):
    """Check the whole standing body against a known, origin-centred scene preset."""
    x, y, z = point
    a, b, c = scene['size_m']
    return (abs(x) + RADIUS > a/2 + EPS or abs(z) + RADIUS > c/2 + EPS
            or y < -b/2 - EPS or y + HEIGHT > b/2 + EPS)


@dataclass
class Surface:
    """Projected contact intervals shared by static diagnosis and in-frame movement."""
    source: dict
    low: float
    high: float
    axes: tuple
    uncertain: str = ''

    def interval(self, start, end, offset=(0., 0.), margin=0.):
        near, far = 0., 1.
        for a, b, center, half in self.axes:
            d = (start[0]+offset[0])*a + (start[2]+offset[1])*b - center
            v = (end[0]-start[0])*a + (end[2]-start[2])*b
            w = half + margin
            if v == 0:
                if abs(d) > w + 1e-7:
                    return None
                continue
            enter, leave = sorted(((-w-d)/v, (w-d)/v))
            near, far = max(near, enter), min(far, leave)
            if near >= far:
                return None
        return near, far

    def contacts(self, start, end, body):
        yield -1, body
        for lane, offset in enumerate(FOOT):
            span = self.interval(start, end, offset)
            if span:
                yield lane, span


def _terrain(root):
    """Keep uncertainty local to the cells with slopes or water."""
    cells = {}
    for record in vals(fields(unique(root, 7, default=b'')), 1):
        for cell in terrain_settings(record)['cells']:
            cells[tuple(math.floor(v / CELL_METRES) for v in cell['center_xz_m'])] = cell
    return cells


@lru_cache(maxsize=1)
def _sizes():
    from scene_authoring import _listed_sizes

    return _listed_sizes()


def _model_box(part):
    """Prefer the preview's calibrated pivot over a centred catalogue box."""
    from model_preview import MESHES, _rotate

    mesh = MESHES.get(part['template_id'])
    if mesh:
        axes = list(zip(*(point for triangle in mesh for point in triangle)))
        size = {'lo': [min(axis) for axis in axes], 'hi': [max(axis) for axis in axes]}
    else:
        size = _sizes().get(part['template_id'])
        if size:
            # Conflicting measurements widen the review area, never the walkable floor.
            size = size.get('review_bounds', size)
    if not size:
        return None
    spans = list(zip(size['lo'], size['hi'], part['scale']))
    centre = _rotate([(a + b) * k / 2 for a, b, k in spans], part['rotation_deg'])
    return {**part, 'position_m': [p + d for p, d in zip(part['position_m'], centre)],
            'scale': [(b - a) * k for a, b, k in spans]}


class Ground:
    """The ground of one running level, updated as its objects move and switch collision."""

    scene = None

    def __init__(self, world):
        self.world = world
        raw = world.book.raw
        self.shapes = read_world(raw, include_models=True)
        _, root = container(raw)
        box = scene_box(root)
        self.scene = box if _is_preset(box) else None
        self.land = _terrain(root)
        self.near_hosts = set()
        self.frame = self.parts = None

    def _parts(self):
        """Rebuild the collision candidates only when placed objects change."""
        units = self.world.units
        key = tuple((u.id, u.pos, u.rot, getattr(u, 'solid', None), bool(u.movers))
                    for u in units.values() if u.kind == 'object' and u.record is not None)
        if key == self.frame:
            return self.parts
        here, self.hosts, self.unbounded = {}, {}, set()
        for ident, pos, _, switched, _ in key:
            if switched is False:
                continue
            if ident not in self.shapes:
                self.unbounded.add((ident, None))
                continue
            owner = here[ident] = self.shapes[ident]
            if owner['empty_host'] and (switched or owner['look'].get('solid')):
                self.hosts[ident] = pos
        poses = {ident: {'position_m': list(units[ident].pos), 'rotation_deg': list(units[ident].rot)} for ident in here}
        found = []
        for part in world_parts(here, transforms=poses):
            unit = units[part['entity_id']]
            switched = getattr(unit, 'solid', None)
            child = part['part_id'] is not None
            enabled = part['solid'] if child or switched is None else switched
            if enabled is False:
                continue
            owner = here[unit.id]
            uncertain = enabled is None or (child and switched is None and owner['look'].get('solid') is False)
            if part['template_id'] not in WHITEBOX:
                uncertain = True
                box = _model_box(part)
                if box is None:
                    self.unbounded.add((unit.id, part['part_id']))
                    continue
                part = box
            elif part['template_id'] == SHAPES['plane']:
                part = {**part, 'scale': [part['scale'][0], 0., part['scale'][2]]}
            _, shape, pos, axes, scale, low, high = solid(part)
            flat = not unit.movers and (shape == BOX and any(abs(axis[1]) > 1 - 1e-10 for axis in axes)
                                        or shape == SHAPES['plane'] and abs(axes[1][1]) > 1 - 1e-10)
            plane = [(a[0], a[2], length / 2) for a, length in zip(axes, scale) if abs(a[1]) < 1e-5]
            found.append((low, high, pos, plane if flat and len(plane) == 2 else None, unit.id, part['part_id'], uncertain))
        self.frame, self.parts = key, found
        return found

    def samples(self, start, end, parts):
        """Sample every contact interval, even a strip narrower than a walking stride."""
        x, _, z = start
        dx, dz = end[0]-x, end[2]-z
        left, right = min(x, end[0])-RADIUS, max(x, end[0])+RADIUS
        back, front = min(z, end[2])-RADIUS, max(z, end[2])+RADIUS
        cuts = set()
        for lo, hi, pos, axes, _, _, uncertain in parts:
            if hi[0] < left or lo[0] > right or hi[2] < back or lo[2] > front:
                continue
            if axes and not uncertain:
                # There are no contact changes in the interior of a broad, flat floor.
                planes = tuple((a, b, a*pos[0]+b*pos[2], half) for a, b, half in axes)
                if all(max(abs(a*x+b*z-c), abs(a*end[0]+b*end[2]-c)) + RADIUS <= half
                       for a, b, c, half in planes):
                    continue
                surface = Surface({}, lo[1], hi[1], planes)
                body = surface.interval(start, end, margin=RADIUS)
                if body:
                    for _, span in surface.contacts(start, end, body):
                        cuts.update(span)
            else:
                # Unknown and non-bearing solids are tested against their enclosing box.
                for a, d, k in ((x, dx, 0), (z, dz, 2)):
                    if d:
                        for edge in (lo[k]-RADIUS, hi[k]+RADIUS):
                            t = (edge-a)/d
                            if 0 < t < 1:
                                cuts.add(t)
        if self.land:
            for a, d in ((x, dx), (z, dz)):
                if not d:
                    continue
                first = math.floor((min(a, a+d)-RADIUS)/CELL_METRES) + 1
                last = math.floor((max(a, a+d)+RADIUS)/CELL_METRES)
                for k in range(first, last+1):
                    for offset in FOOT_OFFSETS:
                        t = (k*CELL_METRES-a-offset)/d
                        if 0 < t < 1:
                            cuts.add(t)
        # Keep the existing spacing, adding a point only in intervals it would miss.
        n = max(1, math.ceil(math.hypot(dx, dz)/STRIDE))
        checks = [i/n for i in range(1, n)]
        if cuts:
            # Even when both endpoints touch solid edges, the open interval can be empty.
            cuts.update((0., 1.))
            ticks = sorted(cuts)
            for t, until in zip(ticks, ticks[1:]):
                if until-t > 1e-9 and (math.floor((t+1e-9)*n)+1)/n >= until-1e-9:
                    checks.append((t+until)/2)
            checks.sort()
        for t in checks:
            yield x+dx*t, z+dz*t
        yield end[0], end[2]

    def advance(self, start, x, z):
        """Check a short manual or status-driven step without finding a detour."""
        y = start[1]
        for ax, az in self.samples(start, (x, y, z), self._parts()):
            y, reason, owners = self.stand(ax, az, y)
            if y is None:
                break
        return y, reason, owners

    def stand(self, x, z, height, start=False, *, candidates=None):
        """(height, 'clear', what carries) where a character can stand at (x, z), else (None, why, what blocks)."""
        parts = self._parts() if candidates is None else candidates
        low = height - (1.25 if start else STEP)
        # Empty-model pivots are observable, but their collision geometry isn't.
        if candidates is None:
            self.near_hosts.update((ident, None) for ident, (a, b, c) in self.hosts.items()
                                   if low <= b <= height + HEIGHT and math.hypot(x - a, z - c) <= RADIUS)
        if self.scene is None:
            return None, 'unknown', set()
        if outside(self.scene, (x, height, z)):
            return None, 'boundary', set()
        if self.unbounded:
            return None, 'unknown', self.unbounded
        tops, near = [], []
        for lo, hi, pos, axes, owner, part, uncertain in parts:
            if lo[0] > x + RADIUS or hi[0] < x - RADIUS or lo[2] > z + RADIUS or hi[2] < z - RADIUS \
                    or hi[1] < low or lo[1] > height + HEIGHT + STEP:
                continue
            if uncertain:
                return None, 'unknown', {(owner, part)}
            if axes:
                uv = [(a, b, a * (x - pos[0]) + b * (z - pos[2]), length) for a, b, length in axes]
                if sum(max(0., abs(u) - length) ** 2 for a, b, u, length in uv) > RADIUS ** 2:
                    continue
                if hi[1] <= height + STEP + EPS:
                    tops.append((hi[1], owner, uv))
            near.append((lo[1], hi[1], owner, part))
        covers = []
        for dx, dz in FOOT:
            hits = [(y, owner) for y, owner, uv in tops if all(abs(u + dx * a + dz * b) <= limit + EPS for a, b, u, limit in uv)]
            cell = self.land.get((math.floor((x + dx) / CELL_METRES), math.floor((z + dz) / CELL_METRES)))
            if cell:
                water = cell['water_top_m']
                if water is not None or cell['slope']:
                    if (water if water is not None else cell['top_m']) >= low:
                        return None, 'unknown', set()
                elif low <= cell['top_m'] <= height + STEP + EPS:
                    hits.append((cell['top_m'], None))
            if not hits:
                return None, 'gap', set()
            covers.append(max(hits, key=lambda row: row[0]))
        # The edge of the body meets a low step before a foot does: it steps up onto it.
        y = max([row[0] for row in tops] + [row[0] for row in covers])
        if outside(self.scene, (x, y, z)):
            return None, 'boundary', set()
        if y - min(row[0] for row in covers) > STEP + EPS:
            return None, 'step', set()
        blocked = [(owner, part) for lo, hi, owner, part in near if lo < y + HEIGHT and hi > y + SOLE]
        if blocked:
            return None, 'obstacle', set(blocked)
        return y, 'clear', {owner for _, owner in covers if owner is not None}

    def named(self, found):
        """What blocks, by name, for a report."""
        rows = []
        for ident, part in sorted(found, key=lambda row: (row[0], row[1] or 0)):
            shape = self.shapes.get(ident)
            row = {'name': shape['name'] if shape else self.world.units[ident].name, 'entity_id': ident}
            if part is not None:
                row.update(part_id=part, part=next(p['name'] for p in shape['parts'] if p['id'] == part))
            rows.append(row)
        return rows


__all__ = ['Ground', 'SPEED', 'STRIDE']
