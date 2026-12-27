"""Shared scenery selection for all players, and its server Graph Code equivalent."""

import ast
import json
import math

from authoring_io import schema
from miliastra.native.scene import FLOAT32_MAX, vector


def _keys(values, label):
    if (not isinstance(values, (list, tuple, set, frozenset))
            or any(not isinstance(v, str) or not v.strip() or '\0' in v for v in values)
            or len(set(values)) != len(values)):
        raise ValueError(f'{label} 须为不重复的非空物件 key 列表')
    return set(values)


def validate_regions(regions, *, persistent=()):
    """Each switch owns its decorations exclusively. World coordinates are final."""
    if not isinstance(regions, list) or not regions:
        raise ValueError('regions 须为非空数组')
    protected = _keys(persistent, 'persistent')
    names, claimed = set(), set()
    fields = ('key', 'center_m', 'enter_m', 'leave_m', 'near', 'far')
    for i, row in enumerate(regions):
        label = f'regions[{i}]'
        schema(row, fields, fields, label)
        key = row['key']
        if not isinstance(key, str) or not key.strip() or key in names:
            raise ValueError(label + '.key 须为不重复的非空字符串')
        names.add(key)
        vector(row['center_m'], label + '.center_m')
        radii = [row['enter_m'], row['leave_m']]
        if any(type(r) not in (int, float) or not 0 < r <= FLOAT32_MAX for r in radii):
            raise ValueError(f'{label} 的 enter_m 和 leave_m 须为有限正数')
        enter, leave, _ = vector([*radii, 0], label)
        if not 0 < enter < leave:
            raise ValueError(f'{label} 须满足 0 < enter_m < leave_m，单精度下也应可区分')
        for field in ('near', 'far'):
            if not isinstance(row[field], list) or (field == 'near' and not row[field]):
                raise ValueError(f'{label}.{field} 需为数组，near 至少一个物件')
            keys = _keys(row[field], label + '.' + field)
            if keys & protected:
                raise ValueError(f'{label} 不能切换常驻或有行为的物件：' + '、'.join(sorted(keys & protected)))
            if keys & claimed:
                raise ValueError(f'{label} 不能重复分配切换物件：' + '、'.join(sorted(keys & claimed)))
            claimed.update(keys)
    return regions


def protect_graph_references(regions, sources):
    """An explicitly named graph target must not vanish while the graph runs."""
    targets = {'entity:' + key for row in regions for key in row['near'] + row['far']}
    for source in sources:
        text = source.read_text(encoding='utf-8-sig')
        if 'native_id' not in text:
            continue
        try:
            tree = ast.parse(text)
        except SyntaxError:
            continue  # The graph validator reports malformed source.
        for call in ast.walk(tree):
            if (isinstance(call, ast.Call) and isinstance(call.func, ast.Name)
                    and call.func.id == 'native_id' and len(call.args) == 1
                    and isinstance(call.args[0], ast.Constant) and call.args[0].value in targets):
                raise ValueError(f'分区不能切换其他节点图引用的物件：{call.args[0].value}')


def switch_plan(regions, frames, *, persistent=()):
    """One near/far state per region. Only the first frame instructs both sides."""
    validate_regions(regions, persistent=persistent)
    if not isinstance(frames, list) or not frames:
        raise ValueError('frames 须为非空数组，每帧给出全部玩家坐标')
    managed = {key for row in regions for key in row['near'] + row['far']}
    bounds = {row['key']: (vector(row['center_m'], 'center_m'),
                           vector([row['enter_m'], row['leave_m'], 0], 'radii')) for row in regions}
    near, previous, result = set(), set(), []
    for i, frame in enumerate(frames):
        if not isinstance(frame, list):
            raise ValueError(f'frames[{i}] 须为玩家坐标列表')
        players = [vector(p, f'frames[{i}][{j}]') for j, p in enumerate(frame)]
        active = set()
        for row in regions:
            key = row['key']
            center, radii = bounds[key]
            limit = radii[1] if key in near else radii[0]
            if any(math.dist(center, p) <= limit for p in players):
                near.add(key)
                active.update(row['near'])
            else:
                near.discard(key)
                active.update(row['far'])
        result.append({'index': i, 'near_regions': sorted(near),
                       'active': sorted(active.union(persistent)), 'activate': sorted(active - previous),
                       'deactivate': sorted((previous if i else managed) - active)})
        previous = active
    return {'schema': 1, 'frames': result}


def _commands(keys, activate):
    for key in keys:
        guid = f'native_id({json.dumps("entity:" + key, ensure_ascii=False)})'
        if activate:
            yield f'创建实体(self.game, 目标GUID={guid})'
        else:
            yield f'移除实体(self.game, 目标实体=以GUID查询实体(self.game, GUID={guid}))'


def region_sheet(regions, *, persistent=(), interval_s=0.5, name='场景分区'):
    """Emit ordinary server nodes. Never fabricate a native deployment group."""
    from game_rules import CREATED, TIMER, Sheet, vector as graph_vector

    validate_regions(regions, persistent=persistent)
    if type(interval_s) not in (int, float) or not 0.1 <= interval_s <= 600:
        raise ValueError('分区刷新间隔须为 0.1 到 600 秒')
    sheet = Sheet(name, 'level')
    timer = '"分区距离检查"'
    opening = ['在场玩家: "实体列表" = 获取在场玩家实体列表(self.game)']
    start, update = [], []
    for i, row in enumerate(regions):
        state = f'"近景{i}"'
        sheet.graph_variables.append((f'近景{i}', '布尔值'))
        center = graph_vector(row['center_m'])

        def count(radius):
            nearby = (f'获取指定范围的实体列表(self.game, 目标实体列表=在场玩家, '
                      f'中心点={center}, 半径={float(radius)!r})')
            return f'获取列表长度(self.game, 列表={nearby})'

        def transition(near, *, initial=False):
            # Both alternatives are already in the freshly loaded level.
            add, remove = ('near', 'far') if near else ('far', 'near')
            commands = [] if initial else list(_commands(row[add], True))
            commands.extend(_commands(row[remove], False))
            commands.append(f'设置节点图变量(self.game, 变量名={state}, 变量值={near}, 是否触发事件=False)')
            indent = '    ' if initial else '        '
            return [indent + cmd for cmd in commands]

        enter, leave = count(row['enter_m']), count(row['leave_m'])
        start += [f'if {enter} > 0:', *transition(True, initial=True),
                  'else:', *transition(False, initial=True)]
        update += [f'区域{i}: "布尔值" = 获取节点图变量(self.game, 变量名={state})',
                   f'if 区域{i}:', f'    if {leave} == 0:', *transition(False),
                   'else:', f'    if {enter} > 0:', *transition(True)]
    start.append(f'启动定时器(self.game, 目标实体=self.owner_entity, 定时器名称={timer}, '
                 f'是否循环=True, 定时器序列=[{float(interval_s)!r}])')
    sheet.on(*CREATED, opening, None, start)
    sheet.on(*TIMER, opening, f'定时器名称 == {timer}', update)
    return sheet


def region_graph(regions, *, persistent=(), interval_s=0.5):
    return region_sheet(regions, persistent=persistent, interval_s=interval_s).code('game_regions')
