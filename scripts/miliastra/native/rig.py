"""Bake local pivots and parent motion into independent native object paths."""

import math
from graphlib import CycleError, TopologicalSorter

from model_preview import _euler_yxz, _matrix, _matrix_point as _rotate, _mul
from miliastra.native.motion import _fields
from miliastra.native.motion_bake import (
    MAX_SAMPLES, OPTIONS, ZERO, frames, options, reduce_tracks, sample, timeline,
)
from miliastra.native.scene import FLOAT32_MAX, vector


def _euler(matrix, previous=ZERO[:3]):
    """Choose the equivalent YXZ Euler branch closest to the previous sample."""
    x, y, z = _euler_yxz(matrix, previous[2])
    results = []
    for angles in ((x, y, z), (180 - x, y + 180, z + 180)):
        results.append(tuple(p + math.remainder(q - p, 360) for p, q in zip(previous, angles)))
    return min(results, key=lambda r: math.dist(r, previous))


def _parse(parts, label):
    if not isinstance(parts, list) or not parts:
        raise ValueError(label + '.parts 需要至少一个部件')
    nodes, tracks, drivers = {}, {}, {}
    for i, item in enumerate(parts):
        path = f'{label}.parts[{i}]'
        required = ('key', 'name', 'model', 'position_m')
        _fields(item, (*required, 'parent', 'rotation_deg', 'pivot_m', 'frames', 'drive'), required, path)
        for field in ('key', 'name', 'model', 'parent'):
            if field in item and (not isinstance(item[field], str) or not item[field].strip()):
                raise ValueError(f'{path}.{field} 须为非空字符串')
        key = item['key']
        if key in nodes:
            raise ValueError(f'{label} 中的部件 key 重复：{key}')
        node = dict(item)
        for field in ('position_m', 'rotation_deg', 'pivot_m'):
            node[field] = vector(item.get(field, ZERO[:3]), path + '.' + field)
        node['base'] = _matrix(node['rotation_deg'])
        nodes[key] = node
        if 'frames' in item:
            tracks[key] = frames(item['frames'], path + '.frames')
            if len(parts) * len(tracks[key][0]) > MAX_SAMPLES:
                raise ValueError(label + ' 部件与帧数超过采样预算')
        if 'drive' in item:
            drive = item['drive']
            _fields(drive, ('source', 'ratio'), ('source', 'ratio'), path + '.drive')
            if key in tracks:
                raise ValueError(path + ' 不能同时写 frames 和 drive')
            ratio = drive['ratio']
            if (not isinstance(drive['source'], str) or type(ratio) not in (int, float)
                    or not 0 < abs(ratio) <= FLOAT32_MAX):
                raise ValueError(path + '.drive 需写来源 key 和非零有限传动比')
            drivers[key] = drive

    graph = TopologicalSorter()
    for key, node in nodes.items():
        if 'parent' in node and node['parent'] not in nodes:
            raise ValueError(f'{label} 中的 {key} 找不到父部件 {node["parent"]}')
        graph.add(key, *([node['parent']] if 'parent' in node else []))
    try:
        order = list(graph.static_order())
    except CycleError as exc:
        raise ValueError(label + ' 的父子关系存在环路') from exc

    for key, drive in drivers.items():
        source = drive['source']
        if source not in tracks or source in drivers:
            raise ValueError(f'{label} 中的 {key} 传动来源须为带 frames 的部件')
        times, poses = tracks[source]
        tracks[key] = (times, [ZERO[:3] + tuple(v * drive['ratio'] for v in p[3:]) for p in poses])
    if not tracks:
        raise ValueError(label + ' 需要至少一个带 frames 的部件')
    return nodes, order, tracks


def _world(node, local, parent):
    # In the parent's coordinates the hinge stays at rest_position + base * pivot
    # (plus commanded translation). Rotating the model must preserve that hinge.
    pivot = node['pivot_m']
    turn = _mul(node['base'], _matrix(local[3:]))
    pos = tuple(x + d + (p - q) for x, d, p, q in zip(
        node['position_m'], local, _rotate(node['base'], pivot), _rotate(turn, pivot)))
    if parent is None:
        return pos, turn
    origin, basis = parent
    return tuple(a + b for a, b in zip(origin, _rotate(basis, pos))), _mul(basis, turn)


def bake_rig(rig, label='rig'):
    """Return ordinary layout objects and per-part error measurements."""
    _fields(rig, ('parts', 'active', *OPTIONS), ('parts',), label)
    if type(rig.get('active', True)) is not bool:
        raise ValueError(label + '.active 须为 true 或 false')
    loop, limits = options(rig, label)
    nodes, order, tracks = _parse(rig['parts'], label)
    times = timeline(tracks, rig=True)
    if len(nodes) * len(times) > MAX_SAMPLES:
        raise ValueError(label + ' 部件与帧数超过采样预算')
    objects, inverse, poses = {}, {}, {key: [] for key in nodes}
    for time in times:
        world = {}
        for key in order:
            node = nodes[key]
            local = sample(tracks[key], time) if key in tracks else ZERO
            pos, rot = world[key] = _world(node, local, world.get(node.get('parent')))
            if time == 0:
                objects[key] = {'key': key, 'name': node['name'], 'model': node['model'],
                                'position_m': list(pos), 'rotation_deg': list(_euler(rot))}
                inverse[key] = tuple(zip(*rot))
                poses[key].append(ZERO)
            else:
                offset = tuple(a - b for a, b in zip(pos, objects[key]['position_m']))
                delta = _euler(_mul(inverse[key], rot), poses[key][-1][3:])
                poses[key].append(offset + delta)

    moving = {key: values for key, values in poses.items()
              if any(abs(v) > 1e-10 for pose in values for v in pose)}
    if not moving:
        raise ValueError(label + ' 的部件都没有运动，请检查支点和传动关系')
    paths, reports = reduce_tracks(times, moving, loop, limits, label)
    for key, path in paths.items():
        objects[key]['motion'] = {'path': path, 'active': rig.get('active', True)}
    return [objects[key] for key in nodes], reports


def expand_rigs(spec, reports=None):
    """Flatten each authoring rig once. Keep all normal layout checks and template rules."""
    result = dict(spec)
    rigs = result.pop('rigs')
    if not isinstance(rigs, list) or not rigs or not isinstance(spec.get('objects', []), list):
        raise ValueError('rigs 须为非空数组，objects 须为数组')
    result['objects'] = list(spec.get('objects', []))
    for i, rig in enumerate(rigs):
        objects, errors = bake_rig(rig, f'rigs[{i}]')
        result['objects'].extend(objects)
        if reports is not None:
            reports.append({'index': i, 'parts': errors})
    return result
