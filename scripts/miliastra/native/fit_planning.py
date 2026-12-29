"""Plan bounded, independent fits and account for whitebox display geometry."""
from collections import Counter
import math

from .mesh_fit import _components
from .model_gia import MAX_PARTS


# Non-degenerate triangles in model_web's standard display meshes. These are
# costs of the software representation only, never native draw calls or FPS.
WEB_FACES = {'cube': 12, 'sphere': 728, 'cylinder': 128, 'cone': 64, 'panel': 8}


def kind(part):
    return part.get('shape') or ('panel' if part.get('template_id') == 20001925 else 'native')


def costs(parts):
    counts = Counter(map(kind, parts))
    return {'parts': len(parts), 'elements': math.ceil(len(parts) / MAX_PARTS),
            'solid_parts': sum(p['solid'] for p in parts), 'shapes': dict(counts),
            'panel_parts': counts['panel'], 'native_parts': counts['native'],
            'preview_triangles': None if counts['native'] else
            sum(WEB_FACES[k] * n for k, n in counts.items())}


def check_limits(usage, limits):
    for key, limit in limits.items():
        if limit is None:
            continue
        if usage[key] is None:
            raise ValueError('原生模型无可靠面数，无法核对预览三角面预算')
        if usage[key] > limit:
            raise ValueError(f'拟合需要 {usage[key]}，超过 {key} 预算 {limit}，请调整预算或简化输入')


def trade_curves(parts, triangle_limit, part_limit):
    """Under a display cap, replace costly curves by boxes covering exactly their sampled cells."""
    if triangle_limit is None or len(parts) >= part_limit:
        return parts
    excess = costs(parts)['preview_triangles'] - triangle_limit
    if excess <= 0:
        return parts
    from .fit_geometry import fit_grid, raster_grid
    proposals = []
    for i, part in enumerate(parts):
        if part['shape'] == 'cube':
            continue
        cells = raster_grid([part])
        boxes, _ = fit_grid(cells, max_parts=len(cells))
        saved = WEB_FACES[part['shape']] - 12*len(boxes)
        if saved > 0:
            proposals.append((-saved / max(1, len(boxes)-1), -saved, i, boxes))
    selected = {}
    remaining = part_limit - len(parts)
    for _, delta, i, boxes in sorted(proposals):
        if len(boxes)-1 <= remaining:
            selected[i] = boxes
            remaining -= len(boxes)-1
            excess += delta
            if excess <= 0:
                break
    return [p for i, part in enumerate(parts) for p in selected.get(i, [part])]


def bounds(points):
    lo = [math.inf]*3
    hi = [-math.inf]*3
    for point in points:
        for j, value in enumerate(point):
            lo[j] = min(lo[j], value)
            hi[j] = max(hi[j], value)
    return lo, hi


def _extent(box):
    return max(b-a for a, b in zip(*box))


def sampling_groups(triangles, resolution):
    """Give small isolated details a finer grid. Keep touching parts in one frame."""
    box = bounds(p for t in triangles for p in t[:3])
    pitch = _extent(box) / resolution
    groups = []
    for faces, closed in _components(triangles):
        groups.append((faces, closed, bounds(p for t in faces for p in t[:3])))
        if len(groups) > 48:
            yield triangles, resolution
            return

    def near(a, b):
        return all(l1 <= h2+pitch and l2 <= h1+pitch
                   for l1, h1, l2, h2 in zip(*a, *b))

    shared = []
    for i, (faces, closed, limits) in enumerate(groups):
        if not closed or any(near(limits, q[2]) for j, q in enumerate(groups) if j != i):
            shared.extend(faces)
        else:
            yield faces, min(resolution, max(12, math.ceil(_extent(limits) / max(pitch, 1e-6))))
    if shared:
        yield shared, min(resolution, max(12, math.ceil(_extent(bounds(
            p for face in shared for p in face[:3])) / max(pitch, 1e-6))))


def resolutions(requested):
    # One close alignment and a finer sample. No silent reduction in detail.
    return sorted({requested, min(96, (requested//4+1)*4), min(96, math.ceil(requested*1.25))})


def project_to_reference(grid, pitch, ref_pitch):
    """Sample a finer candidate at the original grid centres, in the same world frame."""
    scale = pitch / ref_pitch
    result = {}
    for key, color in grid.items():
        target = tuple(math.floor((x+.5)*scale) for x in key)
        if all(math.floor((j+.5)/scale) == x for x, j in zip(key, target)):
            result[target] = color
    return result


def same_detail(reference, projected, tolerance):
    matches = sum(projected.get(k) == v for k, v in reference.items())
    size = len(reference) + len(projected) - len(reference.keys() & projected.keys())
    return size > 0 and (size-matches)/size <= tolerance


def native_part(query, label, box):
    """Select a semantically compatible bundled asset and align its measured pivot."""
    import json
    from authoring_io import PLUGIN
    from scene_authoring import _listed_sizes

    query = query.strip().casefold()
    if not query:
        raise ValueError('--native-match 需要模型关键词或 auto')
    automatic = query == 'auto'
    if automatic:
        query = label.casefold()
    path = PLUGIN/'vendor/genshin-miliastra-mcp-models/asset-catalog.json'
    sizes = _listed_sizes()
    target = [hi-lo for lo, hi in zip(*box)]
    if min(target) < 1e-6:
        return None, {'reason': '输入没有完整三维尺寸'}
    matches, skipped = [], []
    for item in json.loads(path.read_text(encoding='utf-8'))['assets']:
        ident, name = item['id'], item['name'].casefold()
        info = sizes.get(ident)
        if not info or not item.get('size') or ident < 20000000 or not name:
            continue
        if (name not in query if automatic else query not in name):
            continue
        if automatic and len(name) < 2:
            continue
        dimensions = [hi-lo for lo, hi in zip(info['lo'], info['hi'])]
        if min(dimensions) <= 0:
            continue
        scale = [x/y for x, y in zip(target, dimensions)]
        distortion = max(scale)/min(scale)
        if distortion > 1.5 or min(scale) < .1 or max(scale) > 10:
            continue
        if automatic and 'review_bounds' in info:
            skipped.append(ident)
            continue
        position = [x-s*y for x, s, y in zip(box[0], scale, info['lo'])]
        item_score = (name != query, distortion, sum(abs(math.log(s)) for s in scale), ident)
        matches.append((item_score, item['name'], scale, position))
    if not matches:
        if skipped:
            return None, {'reason': '候选模型的目录尺寸和包围盒不一致，保留白盒拟合',
                          'skipped_dimension_conflicts': sorted(skipped)}
        return None, {'reason': '名称或长宽高比例没有合适的目录项，保留白盒拟合'}
    (_, distortion, _, ident), name, scale, position = min(matches)
    return {'template_id': ident, 'name': name, 'scale': scale, 'position_m': position,
            'solid': False}, {'template_id': ident, 'name': name, 'matches': len(matches),
                             'size_basis': sizes[ident].get('size_basis', 'catalogue'),
                             'dimension_conflict': 'review_bounds' in sizes[ident],
                             'distortion': round(distortion, 4), 'dimensions_verified': False}
