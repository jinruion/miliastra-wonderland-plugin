"""Recheck the 7.3 GIL evidence against a local miliastra-search checkout (no downloads)."""
import argparse
import hashlib
from pathlib import Path

from level_authoring import check_editor_version, check_root_registry, initial_level, stream
from level_inventory import calibrated_container, fields, unique, vals
from miliastra.native.core import get
from miliastra.native.readback import Level
from miliastra.native.scene import object_paint, ordinary_object, static_objects, typed_record
from miliastra.native.scene_settings import inspect_settings
from resource_catalogue import supplementary_index

REPOSITORY = 'https://github.com/klee-windtrace/miliastra-search'
REVISION = '21abb15f16f5462bb52e3eb7528efb7bbe00d94c'
SAMPLES = {
    'engine73/classic_normal.gil': '021cdc4102057aa3b1374808b05ff36879879284949ff8eabf09099798ddfbfa',
    'engine73/save_mirror.gil': 'a10b215c01952e3e1f5383d7177ac341cb983da7f39d53804ca99776126cef62',
    'engine73/sharedmode_before.gil': '0952897ab1c4ea98b38cdcbb37de26b9b0c8c67aa89b4b515a33d1962873f5d6',
    'engine73/sharedmode_after.gil': '5d419696a6ef81926c6443102968767a31144b7d1cf5e34ee9021bc1e3996030',
    'shared73/stage_a/1073741919.gil': 'f62a6b4705b0957433f2defb32354dab606d24b830faaae3a8a999ba7d6b9172',
    'shared73/stage_b/1074331650.gil': '21fa65b040e157930449cc69b683055e34bffe66902953e64667c11f5003eaf6',
}
STATIC_OBJECTS = {(20001028, 1077936135), (20002270, 1077936136), (20001942, 1077936137)}


def player_fields(root):
    """Compare reserved seats. Match size and active factions vary across the six games."""
    level = unique(root, 11)
    basics = get(level, 1)
    seats = unique(root, 14)
    ids = [get(r, 2, 0) for r in vals(fields(seats), 1)]
    placed = {get(r, 1, 0): r for r in vals(fields(unique(root, 5)), 1) if get(r, 8, 0) == 1000000}
    bodies = {b''.join(raw for n, _, _, raw in fields(placed[i]) if n != 1) for i in ids}
    if len(bodies) != 1:
        raise ValueError('16 个席位的玩家组件不一致')
    templates = {get(get(placed[i], 2), 1, 0) for i in ids}
    owner, = templates
    template, = [r for r in vals(fields(unique(root, 4)), 1) if get(r, 1, 0) == owner]
    config = typed_record(template, 6, 3, strict=True)
    active = sorted(n for group in vals(fields(get(level, 6)), 1) for n in stream(get(group, 4)))
    if list(stream(get(get(config, 12), 4))) != [n - 1 for n in active] or typed_record(placed[ids[0]], 5, 3) != config:
        raise ValueError('模板玩家编号应比分组席位编号小一，且组件同步到实例')
    return {
        'slot_limits': (get(basics, 7, 0), get(basics, 9, 0)), 'seat_map': seats, 'template': owner,
        'score_members': get(get(get(unique(root, 25), 2), 501), 501),
        'chat_members': get(vals(fields(unique(root, 36)), 1)[0], 17),
    }


def resource_folders(root):
    """Check 7.3 categories against their own records, ignoring localized names."""
    folders = vals(fields(unique(root, 6)), 1)
    keys = [get(folder, 1, 0) for folder in folders]
    start = keys.index(31) + 1
    if keys[start:start + 3] != [70, 71, 72]:
        raise ValueError('镜像存档和通知目录顺序不符')
    layout = {}
    for key, section, group, kind in ((70, 54, 1, 8000), (71, 54, 2, 8100), (72, 55, 1, 8200)):
        folder, = [f for f in folders if get(f, 1, 0) == key]
        tab = get(folder, 3)
        links = [(get(r, 1, 0), get(r, 2, 0)) for r in vals(fields(tab), 5)]
        records = vals(fields(unique(root, section)), group)
        if links != [(kind, get(r, 1, 0)) for r in records]:
            raise ValueError(f'目录 {key} 与 {section}.{group} 不匹配')
        layout[key] = get(folder, 2), get(tab, 3, 0)
    return layout


def scene_fields(root):
    """Compare only the first terrain, camera and spawn. Other records are project-specific."""
    grid = fields(vals(fields(unique(root, 7)), 1)[0])
    settings = inspect_settings(root)
    return {
        **player_fields(root),
        'resource_folders': resource_folders(root), 'script_folder': unique(root, 50),
        'editor': unique(root, 29), 'version': unique(root, 43), 'flags': unique(root, 38),
        'terrain_origin': unique(grid, 3), 'cells': sorted(vals(grid, 4)),
        'camera': {k: v for k, v in settings['cameras'][0].items() if k != 'name'},
        'spawn': {k: v for k, v in settings['points'][0].items() if k != 'name'},
    }


def check_icons(data, name, digest):
    index = supplementary_index('icon', {})
    if index['source']['samples_sha256'].get(name) != digest:
        raise ValueError(f'{name}: 图标来源与样本不一致')
    level = Level(data)
    keys = {(kind, ident): key for (kind, key), ident in level.records.items()}
    for row in index['rows']:
        kind = row['kind']
        for ident in row['record_ids']:
            obj = level.read(kind, keys[kind, ident])
            if kind == 'equipment_slots':
                values = {f'groups[{i}][{j}].icon_id': slot.get('icon_id')
                          for i, group in enumerate(obj['groups']) for j, slot in enumerate(group)}
            else:
                values = obj
            if values.get(row['field']) != row['id']:
                raise ValueError(f'{name}: {kind} {ident} 图标字段变化')


def check(checkout):
    _, generated = calibrated_container(initial_level('probe', platform_version='7.3'))
    expected = scene_fields(generated)
    for name, digest in SAMPLES.items():
        data = (checkout / 'test/cases' / name).read_bytes()
        if hashlib.sha256(data).hexdigest() != digest:
            raise ValueError(f'{name}: 样本摘要不同，请检查 {REPOSITORY} 版本 {REVISION}')
        _, root = calibrated_container(data)
        check_editor_version(data)
        check_root_registry(unique(root, 9))
        actual = scene_fields(root)
        differences = [k for k in expected if actual[k] != expected[k]]
        if differences:
            raise ValueError(f'{name}: 生成字段与样本不符 {differences}')
        level = unique(root, 11)
        spawns = vals(fields(get(level, 3)), 2)
        respawns = vals(fields(get(level, 4)), 1)
        shared = name.startswith(('engine73/sharedmode_', 'shared73/stage_a/'))
        if shared:
            check_icons(data, name, digest)
        if ([get(s, 1, 0) for s in spawns] != ([1, 2] if shared else [1]) or
                any(list(stream(get(s, 502))) != [actual['template']] for s in spawns) or
                [(get(s, 1, 0), get(s, 3, 0, 0)) for s in respawns] != ([(1, 1), (2, 0)] if shared else []) or
                any(get(s, 2, 0) != actual['spawn']['point_id'] for s in spawns + respawns)):
            raise ValueError(f'{name}: 出生点或复苏点关联变化')
        objects = {(o['template_id'], o['record_id']) for o in static_objects(data) if o['static']}
        if objects != (STATIC_OBJECTS if shared else set()):
            raise ValueError(f'{name}: 静态物件模板或实例编号变化')
        for raw in vals(fields(unique(root, 5, default=b'')), 1):
            obj = ordinary_object(raw)
            if obj and obj['static'] and object_paint(raw).get('solid') is not True:
                raise ValueError(f'{name}: 静态实例 {obj["record_id"]} 的碰撞开关未确认开启')
        print(f'{name}: 7.3.0, {len(actual["cells"])} cells, {len(objects)} static objects')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('checkout', type=Path, help=f'{REPOSITORY} at {REVISION}')
    check(parser.parse_args().checkout)
