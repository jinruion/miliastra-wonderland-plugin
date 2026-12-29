"""Expand reusable, pivoted building modules into ordinary scene objects."""
from copy import deepcopy
from graphlib import CycleError, TopologicalSorter
from itertools import product
import math

from model_preview import _euler_yxz, _matrix, _matrix_point, _mul
from .model_gia import PART_KEYS, colour_record, model_id
from .motion import _fields
from .scene import vector


_ZERO = (0, 0, 0)
_LIMIT = 10000
_DEPTH = 12


def _key(value, label):
    if not isinstance(value, str) or not value.strip() or '\0' in value or len(value) > 128:
        raise ValueError(f'{label} 须为 1–128 字的非空字符串')
    return value


def _arrays(rows, modules, path):
    if not isinstance(rows, list):
        raise ValueError(f'{path} 须为数组')
    result = {}
    for i, row in enumerate(rows):
        label = f'{path}[{i}]'
        _fields(row, ('key', 'module', 'count', 'spacing_m', 'position_m', 'rotation_deg'),
                ('key', 'module'), label)
        key = _key(row['key'], label + '.key')
        module = _key(row['module'], label + '.module')
        if key in result:
            raise ValueError(f'{path} 包含重复的 key {key}')
        if module not in modules:
            raise ValueError(f'{label} 找不到模块 {module}')
        count = row.get('count', [1, 1, 1])
        if (not isinstance(count, list) or len(count) != 3
                or any(type(v) is not int or not 1 <= v <= _LIMIT for v in count)):
            raise ValueError(f'{label}.count 需要三个 1–{_LIMIT} 的整数')
        spacing = vector(row.get('spacing_m', _ZERO), label + '.spacing_m')
        if any(n > 1 and not step for n, step in zip(count, spacing)):
            raise ValueError(f'{label} 沿重复轴的 spacing_m 不能为零')
        start = vector(row.get('position_m', _ZERO), label + '.position_m')
        turn = _matrix(vector(row.get('rotation_deg', _ZERO), label + '.rotation_deg'))
        result[key] = module, count, spacing, start, turn
    return result


def _members(objects, path):
    if not isinstance(objects, list):
        raise ValueError(f'{path} 须为数组')
    members = {}
    for i, obj in enumerate(objects):
        label = f'{path}[{i}]'
        instance = isinstance(obj, dict) and 'model' in obj
        common = ('key', 'name', 'position_m')
        allowed = (*common, 'rotation_deg', 'model', 'placement') if instance else ('key', *PART_KEYS, 'size_m', 'size_basis')
        _fields(obj, allowed, common, label)
        key = _key(obj['key'], label + '.key')
        _key(obj['name'], label + '.name')
        if key in members:
            raise ValueError(f'{path} 包含重复的 key {key}')
        if instance:
            _key(obj['model'], label + '.model')
            if 'placement' in obj and obj['placement'] != 'static':
                raise ValueError(f'{label}.placement 只支持 static')
        else:
            if 'shape' in obj:
                _key(obj['shape'], label + '.shape')
            model_id(obj, label)
            if 'blend' in obj:
                _key(obj['blend'], label + '.blend')
            colour_record(obj, label)
            if 'solid' in obj and type(obj['solid']) is not bool:
                raise ValueError(f'{label}.solid 需为布尔值')
            if 'scale' in obj and 'size_m' in obj:
                raise ValueError(f'{label} 不能同时写 scale 和 size_m')
            for name in ('scale', 'size_m'):
                if name in obj:
                    vector(obj[name], label + '.' + name, positive=True)
        pos = vector(obj['position_m'], label + '.position_m')
        rot = _matrix(vector(obj.get('rotation_deg', _ZERO), label + '.rotation_deg'))
        members[key] = obj, pos, rot
    return members


def _count(arrays, sizes):
    return sum(math.prod(count)*sizes[module] for module, count, *_ in arrays.values())


def _point(origin, basis, local):
    return [a+b for a, b in zip(origin, _matrix_point(basis, local))]


def expand_arrays(spec):
    """Check the entire reference graph and sizes before allocating any copies."""
    modules = spec.get('modules')
    if not isinstance(modules, dict) or not modules or len(modules) > _LIMIT:
        raise ValueError(f'modules 需要 1–{_LIMIT} 个具名模块')
    roots = _arrays(spec.get('arrays'), modules, 'arrays')
    if not roots:
        raise ValueError('arrays 需要至少一个阵列')
    graph = TopologicalSorter()
    pivots, members, children = {}, {}, {}
    for key, definition in modules.items():
        path = 'modules.' + _key(key, '模块名')
        _fields(definition, ('pivot_m', 'objects', 'arrays'), (), path)
        pivots[key] = vector(definition.get('pivot_m', _ZERO), path + '.pivot_m')
        members[key] = _members(definition.get('objects', []), path + '.objects')
        children[key] = _arrays(definition.get('arrays', []), modules, path + '.arrays')
        if not members[key] and not children[key]:
            raise ValueError(f'{path} 需要物件或下级阵列')
        graph.add(key, *(row[0] for row in children[key].values()))
    try:
        order = list(graph.static_order())
    except CycleError as exc:
        raise ValueError('模块引用存在环路') from exc
    sizes, depths = {}, {}
    for key in order:
        depths[key] = 1 + max((depths[row[0]] for row in children[key].values()), default=0)
        if depths[key] > _DEPTH:
            raise ValueError(f'模块最多嵌套 {_DEPTH} 层')
        sizes[key] = len(members[key]) + _count(children[key], sizes)
        if sizes[key] > _LIMIT:
            raise ValueError(f'模块 {key} 展开后超过 {_LIMIT} 个物件')
    existing = spec.get('objects', [])
    if not isinstance(existing, list) or len(existing) + _count(roots, sizes) > _LIMIT:
        raise ValueError(f'objects 需为数组，含阵列展开后最多 {_LIMIT} 个物件')
    objects = list(existing)
    seen = set()
    for obj in objects:
        if not isinstance(obj, dict) or not isinstance(obj.get('key'), str) or obj['key'] in seen:
            raise ValueError('objects 需要不重复的字符串 key')
        seen.add(obj['key'])

    def place(arrays, prefix, origin, basis):
        for key, (module, count, spacing, start, turn) in arrays.items():
            anchor, axes = _point(origin, basis, start), _mul(basis, turn)
            for indices in product(*(range(n) for n in count)):
                path = prefix + key + '.' + '.'.join(map(str, indices)) + '.'
                delta = [i*d-p for i, d, p in zip(indices, spacing, pivots[module])]
                base = _point(anchor, axes, delta)
                for member, (obj, pos, rot) in members[module].items():
                    name = path + member
                    if name in seen:
                        raise ValueError('阵列生成了重复的 key ' + name)
                    seen.add(name)
                    position = vector(_point(base, axes, pos), name + '.position_m')
                    rotation = vector(_euler_yxz(_mul(axes, rot)), name + '.rotation_deg')
                    objects.append(dict(deepcopy(obj), key=name, position_m=position, rotation_deg=rotation))
                place(children[module], path, base, axes)

    place(roots, '', _ZERO, _matrix(_ZERO))
    return {**{k: v for k, v in spec.items() if k not in ('arrays', 'modules')}, 'objects': objects}
