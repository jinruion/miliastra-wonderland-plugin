"""Software view of calibrated placed whiteboxes. Read only the final GIL, never the source layout."""
from collections import Counter

from level_inventory import container, fields, vals
from miliastra.native.core import get
from miliastra.native.model_gia import HOST, SHAPES, apply_host_scale
from miliastra.native.scene import spatial_objects, typed_record
from miliastra.native.scene_edits import read_object_look

WHITEBOX = frozenset(SHAPES.values())


def _indexed(root, section, number):
    items = [record for group in vals(root, section) for record in vals(fields(group), number)]
    counts = Counter(get(item, 1, 0) for item in items)
    return {ident: item for item in items if counts[ident := get(item, 1, 0)] == 1}


def _look(record, carrier, *, include_surfaces=False):
    result = read_object_look(record, carrier)
    # An unsupported finish must not make a wall vanish from movement or collision queries.
    if include_surfaces:
        from miliastra.native import surface
        paint = typed_record(record, carrier, 22, strict=True) or b''
        if finish := surface.read(get(paint, 32, default=b''), host=carrier == 6):
            result['surface'] = finish
    hit = typed_record(record, carrier, 5, strict=True)
    if hit is not None:
        switches = get(hit, 15, default=b'')
        result['solid'] = all(get(switches, i, 0) == 1 for i in (1, 2))
    return result


def host_collisions(root, scene):
    """Inspect placed empty roots independently of the template and its decoration switches."""
    roots = _indexed(root, 5, 1)
    parts = _indexed(root, 27, 2)
    result = []
    for row in scene['objects']:
        obj = row.get('spatial')
        if row['kind'] != 'entity' or not obj or obj['model']['id'] != HOST:
            continue
        children = obj.get('decorations', [])
        try:
            enabled = _look(roots[row['id']], 6).get('solid')
            switches = [_look(parts[d['id']], 5).get('solid') for d in children]
        except (ValueError, KeyError, OverflowError):
            continue
        result.append({'entity_id': row['id'], 'name': row['name'], 'position_m': obj['transform']['position_m'],
                       'host_solid': enabled, 'parts': len(children), 'solid_parts': switches.count(True),
                       'unknown_parts': switches.count(None),
                       'host_only': enabled is True and all(v is False for v in switches)})
    return result


def read_world(data, objects=None, *, include_models=False, include_surfaces=False):
    """Return whiteboxes, optionally keeping native model references for bounded walk checks."""
    header, root = container(data)
    incomplete = set()
    if objects is None:
        unresolved = []
        objects = spatial_objects(header, root, unresolved if include_models else None)
        if include_models:
            incomplete = {row['owner_id'] for row in unresolved if row.get('owner_section') == 5}
            incomplete.update(row['id'] for row in unresolved if row.get('section') == 5)
    placements = _indexed(root, 5, 1)
    decorations = _indexed(root, 27, 2)
    result = {}
    for (kind, ident), obj in objects.items():
        if kind != 'entity' or obj['transform']['space'] != 'world' or ident not in placements or ident in incomplete:
            continue
        model = obj['model']['id']
        try:
            host = _look(placements[ident], 6, include_surfaces=include_surfaces)
            parts = []
            for part in obj.get('decorations', ()):
                if (include_models or part['model']['id'] in WHITEBOX) and part['id'] in decorations:
                    parts.append({'id': part['id'], 'template_id': part['model']['id'], 'name': part['name'],
                                  **part['transform'], **_look(decorations[part['id']], 5,
                                                              include_surfaces=include_surfaces)})
        except (ValueError, OverflowError):
            continue
        if model in WHITEBOX or include_models and model != HOST:
            parts.append({'id': None, 'template_id': model, 'name': obj['name'], 'position_m': [0, 0, 0],
                          'rotation_deg': [0, 0, 0], 'scale': [1, 1, 1]})
        if parts or include_models:
            result[ident] = {'transform': obj['transform'], 'name': obj['name'], 'look': host, 'parts': parts}
            if include_models:
                result[ident]['empty_host'] = model == HOST
    return result


def world_parts(world, *, transforms=None, hidden=()):
    """Apply placements to geometry; caller may provide observed visibility and motion for a sampled frame."""
    from model_preview import _rotate, compose

    result = []
    for ident, owner in world.items():
        if ident in hidden:
            continue
        pose = {**owner['transform'], **(transforms or {}).get(ident, {})}
        look = owner['look']
        for part in apply_host_scale(owner['parts'], pose['scale']):
            offset = _rotate(part['position_m'], pose['rotation_deg'])
            item = {'entity_id': ident, 'part_id': part['id'], 'template_id': part['template_id'],
                    'position_m': [p + d for p, d in zip(pose['position_m'], offset)],
                    'rotation_deg': compose(pose['rotation_deg'], part['rotation_deg']), 'scale': part['scale'],
                    'solid': part.get('solid', look.get('solid'))}
            tint = look if 'color' in look else part
            if 'color' in tint:
                item['colour'] = {'rgb': int(tint['color'][1:], 16), 'opacity': tint.get('opacity', 100),
                                  'blend': tint.get('blend', 'cover')}
            result.append(item)
    return result
