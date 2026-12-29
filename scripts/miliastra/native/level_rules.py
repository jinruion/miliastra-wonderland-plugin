"""Rules of the whole level: clock, aggro, how the round is settled, and the teams players start in."""
from level_authoring import editor_record, integer, msg, set_section, stream, text, vi
from level_inventory import container, fields, unique, vals
from miliastra.native.components import Problem, flag, keys, listed, one_of, real, whole, words
from miliastra.native.core import get, replace_message
from miliastra.native.scene_edits import patch_fields

# Players, objects and creatures of a new level start in these three factions; the first team keeps the players'.
PLAYER_FACTION, NEXT_FACTION = 1, 4
SLOTS = 16
POINTS = ('spawns', 'respawns', 'shared_spawns')


def _members(level):
    return {slot for group in vals(fields(get(level, 6, default=b'')), 1)
            for slot in stream(get(group, 4, default=b''))}


def check_spawn_capacity(level, count=None):
    """A non-shared layout needs one distinct point per eligible participant."""
    layout = get(level, 3)
    if layout is None or get(layout, 1, 0):
        return
    points = {get(row, 2, 0) for row in vals(fields(layout), 2)}
    if len(points - {None}) < (len(_members(level)) if count is None else count):
        raise Problem('关闭共享出生点时，每个参赛席位至少需要一个独立出生点')


def _player_points(data, op):
    """Attach named preset points to the single player template of a fresh 7.3 level."""
    from miliastra.native.gameplay import add_respawn_points
    from miliastra.native.instances import follow_templates
    from miliastra.native.scene_edits import one
    from miliastra.native.scene_settings import add_scene_points

    if editor_record(data).get('platform_version') != '7.3':
        raise Problem('多点出生、复苏生成需要 7.3')
    _, root = container(data)
    player = one((r for r in vals(fields(unique(root, 4)), 1) if get(r, 2, 0) == 1000000), 'Player template')
    template_id = get(player, 1, 0)
    level = unique(root, 11)
    old = get(level, 3, default=b'')
    starts = vals(fields(old), 2)
    shared = flag(op.get('shared_spawns', bool(get(old, 1, 0))), 'players.shared_spawns')
    if 'spawns' in op and (len(starts) != 1 or get(starts[0], 502) != vi(template_id)
                           or get(starts[0], 1, 0) != 1 or get(starts[0], 2, 0) != 0x40000001
                           or any(n not in (1, 2) for n, _, _, _ in fields(old))
                           or any(n not in (1, 2, 501, 502) for n, _, _, _ in fields(starts[0]))):
        raise Problem('只能在原始单出生点布局上配置 players.spawns')
    if 'respawns' in op and get(level, 4):
        raise Problem('已有复苏点，请用 add_respawn_points 追加')
    points, revive = [], []
    for key in ('spawns', 'respawns'):
        if key not in op:
            continue
        rows = listed(op[key], f'players.{key}', 30)
        if key == 'spawns':
            starts = []
        for row in rows:
            keys(row, ('name', 'position_m', 'rotation_deg') + (('priority', 'initially_active') if key == 'respawns' else ()),
                 ('name', 'position_m'), f'players.{key}')
            name = words(row['name'], f'players.{key}.name')
            points.append({'name': ('出生·' if key == 'spawns' else '复苏·') + name,
                           'position_m': row['position_m'], 'rotation_deg': row.get('rotation_deg', [0, 0, 0])})
            if key == 'respawns':
                revive.append({k: row[k] for k in ('name', 'priority', 'initially_active') if k in row})
    if points:
        data, made = add_scene_points(data, {'op': 'add_scene_points', 'points': points})
        ids = iter(p['point_id'] for p in made['points'])
        for n, item in enumerate(op.get('spawns', []), 1):
            starts.append(integer(1, n) + integer(2, next(ids)) + text(501, item['name']) + msg(502, vi(template_id)))
        for row in revive:
            row['point_id'] = next(ids)
    if 'spawns' in op or 'shared_spawns' in op:
        if 'spawns' in op:
            new = (integer(1, 1) if shared else b'') + b''.join(msg(2, r) for r in starts)
        else:
            new = patch_fields(old, {1: (0, 1 if shared else None)})
        level = unique(container(data)[1], 11)
        level = patch_fields(level, {3: (2, new)})
        check_spawn_capacity(level)
        data = set_section(data, 11, level)
    if revive:
        updated, _ = add_respawn_points(data, {'player_template_id': template_id, 'points': revive})
        data = follow_templates(data, updated)
    return data


def set_level_settings(data, op):
    """关卡设置: 基础 and 结算."""
    keys(op, ('op', 'start_hour', 'minutes_per_second', 'aggro', 'settle_by', 'ranking', *POINTS), (), 'set_level_settings')
    if any(k in op for k in POINTS):
        data = _player_points(data, op)
    _, root = container(data)
    level = unique(root, 11, default=b'')
    basics, settle = get(level, 1), get(level, 8, default=b'')
    if basics is None:
        raise Problem('关卡里没有基础设置')
    changes, ending = {}, {}
    if 'start_hour' in op:
        changes[17] = (0, whole(op['start_hour'], 'start_hour', 0, 23) or None)
    if 'minutes_per_second' in op:
        changes[18] = (5, real(op['minutes_per_second'], 'minutes_per_second', 0, 60) or None)
    if 'aggro' in op:
        changes[13] = (0, one_of(op['aggro'], {'default': None, 'custom': 1}, 'aggro'))
    if 'settle_by' in op:
        ending.update({1: (0, 1), 2: (0, one_of(op['settle_by'], {'player': None, 'team': 1}, 'settle_by'))})
    if 'ranking' in op:
        order = one_of(op['ranking'], {'none': None, 'high_first': 1, 'low_first': 0}, 'ranking')
        ending.update({1: (0, 1), 3: (0, None if order is None else 1), 4: (0, order if order is None else order or None)})
    if not changes and not ending and not any(k in op for k in POINTS):
        raise Problem('set_level_settings 至少要写一项')
    ordered = lambda raw, updates: b''.join(row[3] for row in sorted(fields(patch_fields(raw, updates)), key=lambda row: row[0]))
    updates = {}
    if changes:
        updates[1] = (2, ordered(basics, changes))
    if ending:
        updates[8] = (2, ordered(settle, ending))
    return set_section(data, 11, patch_fields(level, updates)), {key: op[key] for key in op if key != 'op'}


def set_native_teams(data, op):
    """Add hostile factions without resetting the original factions' relationships."""
    keys(op, ('op', 'teams', 'factions'), (), 'set_native_teams')
    rows = listed(op['teams'], 'teams', 16) if 'teams' in op else []
    factions = listed(op['factions'], 'level.factions', 27) if 'factions' in op else []
    if not rows and not factions:
        raise Problem('请提供 teams 或 factions')
    if factions and editor_record(data).get('platform_version') != '7.3':
        raise Problem('额外阵营需要 7.3')
    if 3 + max(0, len(rows) - 1) + len(factions) > 30:
        raise Problem('包括三个内置阵营在内，阵营总数不能超过 30')
    _, root = container(data)
    level = unique(root, 11, default=b'')
    held = get(level, 2, default=b'')
    records = {get(raw, 2, 0): raw for raw in vals(fields(held), 1)}
    if (set(records) != {1, 2, 3} or len(vals(fields(held), 1)) != len(records)
            or 0 not in get(records[PLAYER_FACTION], 11, default=b'')
            or (rows and any(get(records[i], 4) for i in (2, 3)))):
        raise Problem('队伍要写在还没有改过阵营的关卡里')
    taken, teams = set(), []
    participants = _members(level)
    for n, row in enumerate(rows, 1):
        where = f'teams[{n}]'
        keys(row, ('name', 'players'), ('name', 'players'), where)
        slots = [whole(slot, where + '.players', 1, SLOTS) for slot in listed(row['players'], where + '.players', SLOTS)]
        if not set(slots) <= participants:
            raise Problem(f'{where}：玩家编号超出参赛席位，请先调整 players.count.max')
        if taken & set(slots) or len(set(slots)) != len(slots):
            raise Problem(f'{where}：同一个玩家编号只能在一队')
        taken |= set(slots)
        teams.append({'name': words(row['name'], where + '.name', 20), 'players': slots,
                      'faction_id': PLAYER_FACTION if n == 1 else NEXT_FACTION + n - 2})
    extra = [{'name': words(name, 'level.factions', 20), 'players': [], 'faction_id': i}
             for i, name in enumerate(factions, NEXT_FACTION + max(0, len(teams) - 1))]
    by_id = {team['faction_id']: team for team in teams + extra}
    names = [team['name'] for team in by_id.values()] + [
        get(raw, 1, default=b'').decode('utf-8') for i, raw in records.items() if i not in by_id]
    if len(set(names)) != len(names):
        raise Problem('队伍名和阵营名不能重复')
    everyone = sorted(set(records) | set(by_id))
    listing = held
    added = b''.join(vi(i) for i in everyone if i not in records)
    for ident in everyone:
        team = by_id.get(ident)
        if ident in records:
            raw = records[ident]
            changes = {13: (2, get(raw, 13, default=b'') + added)} if added else {}
            if team:
                changes.update({1: (2, team['name'].encode('utf-8')), 4: (2, bytes(team['players']))})
            listing = replace_message(listing, 1, raw, patch_fields(raw, changes))
            continue
        foes = msg(13, b''.join(vi(other) for other in everyone if other != ident))
        members = msg(4, bytes(team['players'])) if team['players'] else b''
        listing += msg(1, text(1, team['name']) + integer(2, ident) + text(3, f'UI_MarkPlayer_Faction_{(ident - 1) % 15}')
                       + members + foes)
    return set_section(data, 11, patch_fields(level, {2: (2, listing)})), {'teams': teams, 'factions': extra}


LEVEL_EDITS = {f.__name__: f for f in (set_level_settings, set_native_teams)}
