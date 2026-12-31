"""Sample walking surfaces in the final level. Geometry is evidence for offline play only."""
import json
from collections import Counter, defaultdict, deque
from functools import lru_cache
from heapq import heappop, heappush
from math import ceil, floor, hypot, isfinite
from pathlib import Path

from authoring_io import finish, output_directory, sha, write_json
from miliastra.play.ground import CELL_METRES, EPS, HEIGHT, RADIUS, STEP, STRIDE, Ground

# A cell can hold several elevations. Edges are tested in the direction of travel.
DIRECTIONS = ((1, 0), (0, 1), (-1, 0), (0, -1))
COLORS = {'gap': '#192435', 'obstacle': '#af4951', 'low_ceiling': '#cc6d36', 'boundary': '#ae3869',
          'narrow': '#e79b63', 'step': '#e6be54', 'unknown': '#9374cc',
          'isolated': '#697c91', 'reachable': '#42bb98', 'origin': '#ffffff',
          'path': '#6fcfff', 'unexplored': '#35394c'}


def distance(a, b):
    return hypot(a[0] - b[0], a[2] - b[2])


class Navigation:
    """Index a single collision frame. Large surfaces are kept once, not in every bin."""

    def __init__(self, ground):
        self.ground = ground
        self.parts = ground._parts()
        self.bins, self.large = defaultdict(list), []
        for row in self.parts:
            lo, hi = row[:2]
            xs, zs = (range(floor((lo[i] - RADIUS) / 4), floor((hi[i] + RADIUS) / 4) + 1)
                      for i in (0, 2))
            if xs.stop - xs.start > 64 or zs.stop - zs.start > 64 or len(xs) * len(zs) > 64:
                self.large.append(row)
            else:
                for x in xs:
                    for z in zs:
                        self.bins[x, z].append(row)
        # A stationary creature may ask about a sealed room every tick. Never share
        # a result across frames with different collision settings or transforms.
        self._cached_path = lru_cache(maxsize=32)(self._path)

    def candidates(self, x, z):
        local = self.bins.get((floor(x / 4), floor(z / 4)))
        return self.large + local if local else self.large

    def _along(self, start, end):
        """Cover each intersected bin, including both sides of a diagonal crossing."""
        i, j = floor(start[0]/4), floor(start[2]/4)
        a, b = floor(end[0]/4), floor(end[2]/4)
        if i == a and j == b:
            return self.candidates(start[0], start[2])
        nearby = {}
        for u in range(min(i, a), max(i, a)+1):
            for v in range(min(j, b), max(j, b)+1):
                for row in self.bins.get((u, v), ()):
                    nearby[id(row)] = row
        return self.large + list(nearby.values())

    def probe(self, x, z, height, start=False):
        nearby = self.candidates(x, z)
        y, reason, owners = self.ground.stand(x, z, height, start, candidates=nearby)
        if reason == 'obstacle':
            hits = [r for r in nearby if (r[4], r[5]) in owners]
            if hits and all(r[0][1] > height + STEP for r in hits):
                reason = 'low_ceiling'
            elif any(any(r[1][k] <= c for r in hits) and any(r[0][k] >= c for r in hits)
                     for k, c in ((0, x), (2, z))):
                reason = 'narrow'
        return y, reason, owners

    def trace(self, start, end):
        """Carry foot height along the segment, including the exact endpoint."""
        length = distance(start, end)
        if length > 20000 * STRIDE:
            return None, 'budget', set()
        x, y, z = start
        # Keep candidate lookup local on long diagonals, even on a 1000 m map.
        n = max(1, ceil(length/4))
        prev = start
        for k in range(1, n + 1):
            dest = end if k == n else (x + (end[0] - x) * k / n, y, z + (end[2] - z) * k / n)
            for ax, az in self.ground.samples(prev, dest, self._along(prev, dest)):
                y, reason, owners = self.probe(ax, az, y)
                if y is None:
                    return None, reason, owners
            prev = dest
        return (end[0], y, end[2]), 'clear', owners

    def neighbors(self, point, cell):
        x, _, z = point
        for dx, dz in DIRECTIONS:
            dest = (round(x + cell * dx, 8), 0, round(z + cell * dz, 8))
            yield self.trace(point, dest)

    def path(self, start, goal, *, cell=.5, budget=4096):
        """Return a grounded polyline and a reason. Never guess a route through unknown solids."""
        route, reason = self._cached_path(tuple(start), tuple(goal), cell, budget)
        return list(route), reason

    def _path(self, start, goal, cell, budget):
        y, why, _ = self.probe(start[0], start[2], start[1], True)
        if y is None:
            return [], why
        origin = (start[0], y, start[2])
        target, why, _ = self.probe(goal[0], goal[2], goal[1])
        if target is None:
            return [], why
        end = (goal[0], target, goal[2])
        direct, reason, _ = self.trace(origin, end)
        if direct and abs(direct[1] - target) < EPS:
            return [origin, end], 'clear'
        queue = [(distance(origin, end), 0, origin)]
        previous, best = {origin: None}, {origin: 0}
        uncertain = reason == 'unknown'
        while queue:
            _, cost, node = heappop(queue)
            if cost != best[node]:
                continue
            if budget <= 0:
                return [], 'budget'
            budget -= 1
            if distance(node, end) <= cell:
                final, reason, _ = self.trace(node, end)
                uncertain |= reason == 'unknown'
                if final and abs(final[1] - target) < EPS:
                    path = [end] if distance(node, end) > EPS else []
                    while node is not None:
                        path.append(node)
                        node = previous[node]
                    return path[::-1], 'clear'
            for neighbor, reason, _ in self.neighbors(node, cell):
                uncertain |= reason == 'unknown'
                if neighbor is not None and cost + 1 < best.get(neighbor, float('inf')):
                    previous[neighbor], best[neighbor] = node, cost + 1
                    heappush(queue, ((cost + 1) * cell + distance(neighbor, end), cost + 1, neighbor))
        return [], 'unknown' if uncertain else 'disconnected'

    def bounds(self, origin):
        xs, zs = [origin[0]], [origin[2]]
        for lo, hi, *_ in self.parts:
            xs.extend((lo[0], hi[0]))
            zs.extend((lo[2], hi[2]))
        for x, z in self.ground.land:
            xs.extend((x * CELL_METRES, (x + 1) * CELL_METRES))
            zs.extend((z * CELL_METRES, (z + 1) * CELL_METRES))
        return min(xs), min(zs), max(xs), max(zs)

    def survey(self, origin, cell, goals=(), tiles=()):
        """Preserve the requested spacing around points of interest on very large maps."""
        left, bottom, right, top = self.bounds(origin)

        def extent(step):
            ox, oz = ceil((origin[0] - left) / step), ceil((origin[2] - bottom) / step)
            return ox, oz, ox + 1 + ceil((right - origin[0]) / step), oz + 1 + ceil((top - origin[2]) / step)

        ox, oz, width, depth = extent(cell)
        large = width * depth > 180000 or max(width, depth) > 4096
        if not large:
            cells, grid = self._grid(origin, cell, (ox, oz, width, depth))
        else:
            step = cell * ceil(max(width, depth) / 128)
            cells, grid = self._grid(origin, step, extent(step), overview=True)
        grid.update(requested_cell_m=cell, overview=large, tiles=[], omitted_tiles=0)
        centers = [origin, *tiles, *goals] if large else list(tiles)
        codes = {name: i for i, name in enumerate(COLORS)}
        for center in dict.fromkeys(map(tuple, centers)):
            if len(grid['tiles']) >= 12:
                grid['omitted_tiles'] += 1
                continue
            route, why = self.path(origin, center, cell=cell) if center != origin else ([origin], 'start')
            # A detached tile must never seed its own independent reachable area.
            local, info = self._grid(route[-1] if route else center, cell, (12, 12, 25, 25),
                                     partial=True, seed=bool(route))
            info.update(center_m=center, connection=why,
                        cells_zx=[[codes[local[i, j]] for i in range(25)] for j in range(25)])
            grid['tiles'].append(info)
        return cells, grid

    def _grid(self, origin, cell, extent, *, overview=False, partial=False, seed=True):
        ox, oz, width, depth = extent
        x0, z0 = origin[0] - ox * cell, origin[2] - oz * cell
        y, initial, _ = self.probe(origin[0], origin[2], origin[1], True)
        queue = deque([(ox, oz, y)]) if y is not None and seed else deque()
        visited, reached, failures = set(queue), defaultdict(set), {}
        truncated = False
        while queue:
            i, j, h = queue.popleft()
            reached[i, j].add(h)
            if overview:
                continue  # Sample supports only. Coarse connectivity would hide narrow paths.
            for dx, dz in DIRECTIONS:
                a, b = i + dx, j + dz
                if not 0 <= a < width or not 0 <= b < depth or (a, b, h) in visited:
                    continue
                dest, reason, _ = self.trace((x0 + i * cell, h, z0 + j * cell), (x0 + a * cell, 0, z0 + b * cell))
                if dest is None:
                    failures[a, b] = reason
                elif (a, b, dest[1]) not in visited:
                    if len(visited) >= 240000:
                        truncated = True
                        continue
                    node = (a, b, dest[1])
                    visited.add(node)
                    queue.append(node)
        cells, layers = {}, defaultdict(lambda: {'reachable': [], 'other': []})
        other = 'unexplored' if partial or overview or y is None or truncated else 'isolated'
        remaining = 240000
        for j in range(depth):
            for i in range(width):
                x, z = x0 + i * cell, z0 + j * cell
                known = reached.get((i, j), set())
                pos = j * width + i
                for h in known:
                    layers[h]['reachable'].append(pos)
                # Keep the reference-height diagnostics even if a wall has a walkable top.
                ref = y if y is not None else origin[1]
                level, why = (None, 'clear') if known else self.probe(x, z, ref)[:2]
                levels = {p[1][1] for p in self.candidates(x, z) if p[3] and not p[6]
                          and p[0][0] <= x <= p[1][0] and p[0][2] <= z <= p[1][2]}
                land = self.ground.land.get((floor(x / CELL_METRES), floor(z / CELL_METRES)))
                if land:
                    levels.add(land['top_m'])
                found = set() if level is None else {level}
                for h in sorted(levels - known - found):
                    if remaining <= 0:
                        truncated = True
                        break
                    remaining -= 1
                    floor_y, reason, _ = self.probe(x, z, h)
                    if floor_y is not None:
                        found.add(floor_y)
                    elif reason == 'unknown' and why == 'gap':
                        why = reason
                for h in found - known:
                    layers[h]['other'].append(pos)
                if known:
                    cells[i, j] = 'reachable'
                elif level is not None or (why == 'gap' and found):
                    cells[i, j] = other
                else:
                    cells[i, j] = failures.get((i, j), why)
        return cells, dict(width=width, depth=depth, cell_m=cell, min_xz_m=[x0, z0], start=initial,
                           sampled_floors=len(visited), counts=dict(Counter(cells.values())), colors=COLORS,
                           truncated=truncated, other=other,
                           layers=[dict(y_m=h, **layers[h]) for h in sorted(layers)])


def analyse(source, out, start=None, goals=None, cell=.5, tiles=None):
    """Check the initial world state with client scripts disabled, without editing the GIL."""
    from PIL import Image, ImageDraw
    from miliastra.play.world import World

    if not isfinite(cell) or not .1 <= cell <= 5:
        raise ValueError('--cell 取值为 0.1 到 5 米')
    path = Path(source).resolve()
    raw = path.read_bytes()
    world = World(raw, players=1, scripts=False)
    origin = tuple(start or world.players[0].here().pos)
    points = [(str(i), p) for i, p in enumerate(goals, 1)] if goals else [
        (p['name'], p['pos']) for p in world.points.values() if tuple(p['pos']) != origin]
    if not all(len(p) == 3 and all(map(isfinite, p)) for p in [origin, *(pt for _, pt in points)]):
        raise ValueError('导航位置需要三个有限数值')
    if tiles and (len(tiles) > 11 or not all(len(p) == 3 and all(map(isfinite, p)) for p in tiles)):
        raise ValueError('--tile 最多指定 11 组有限的 X Y Z 坐标')
    nav = Navigation(Ground(world))
    cells, grid = nav.survey(origin, cell, [p for _, p in points], tiles or ())
    w, d = grid['width'], grid['depth']
    x0, z0 = grid['min_xz_m']
    scale = max(1, min(12, 1400 // max(w, d)))
    image = Image.new('RGB', (w * scale, d * scale))
    draw = ImageDraw.Draw(image)
    for (i, j), color in cells.items():
        draw.rectangle((i * scale, j * scale, (i + 1) * scale - 1, (j + 1) * scale - 1), COLORS[color])

    def pixel(point):
        return ((point[0] - x0) / grid['cell_m'] + .5) * scale, ((point[2] - z0) / grid['cell_m'] + .5) * scale

    targets = []
    for label, point in points:
        route, reason = nav.path(origin, point, cell=cell)
        if route:
            draw.line([pixel(p) for p in route], COLORS['path'], max(1, scale // 3))
        targets.append(dict(name=label, target_m=point, reason=reason, path_m=route,
                            reachable=None if reason in ('unknown', 'budget') else bool(route)))
    x, z = pixel(origin)
    draw.ellipse((x - 2, z - 2, x + 2, z + 2), COLORS['origin'])
    codes = {name: i for i, name in enumerate(COLORS)}
    hosts = nav.ground.named({(i, None) for i in nav.ground.hosts})
    for host in hosts:
        host['position_m'] = nav.ground.hosts[host['entity_id']]
    report = dict(evidence='offline_geometry', origin_m=origin, grid=grid, targets=targets,
                  cell_codes=codes, cells_zx=[[codes[cells[i, j]] for i in range(w)] for j in range(d)],
                  solid_host_pivots=hosts,
                  unresolved=nav.ground.named(nav.ground.unbounded),
                  agent_m=dict(radius=RADIUS, height=HEIGHT, step=STEP, stride=STRIDE))
    with output_directory(out) as stage:
        image.save(stage / 'navigation.png')
        write_json(stage / 'navigation.json', report)
        template = Path(__file__).with_suffix('.html')
        view = template.read_bytes()
        # Point names come from the file. They must never end the JSON script block.
        data = json.dumps(report, ensure_ascii=False, separators=(',', ':')).replace('<', r'\u003c')
        (stage / 'navigation.html').write_text(view.decode('utf-8').replace('__NAVIGATION_DATA__', data),
                                               encoding='utf-8', newline='\n')
        return finish(stage, {str(path): sha(raw), str(template): sha(view)}, kind='scene-navigation',
                      grid={k: v for k, v in grid.items() if k not in ('tiles', 'layers')},
                      tiles=len(grid['tiles']), layers=len(grid['layers']),
                      targets=[{k: v for k, v in t.items() if k != 'path_m'} for t in targets])
