"""Recheck the 7.3 GIL evidence against a local miliastra-search checkout (no downloads)."""
import argparse
import hashlib
from pathlib import Path

from level_authoring import check_editor_version, check_root_registry, initial_level
from level_inventory import calibrated_container, fields, unique, vals
from miliastra.native.scene import static_objects
from miliastra.native.scene_settings import inspect_settings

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


def scene_fields(root):
    """Compare only the first terrain, camera and spawn. Other records are project-specific."""
    grid = fields(vals(fields(unique(root, 7)), 1)[0])
    settings = inspect_settings(root)
    return {
        'editor': unique(root, 29), 'version': unique(root, 43), 'flags': unique(root, 38),
        'terrain_origin': unique(grid, 3), 'cells': sorted(vals(grid, 4)),
        'camera': {k: v for k, v in settings['cameras'][0].items() if k != 'name'},
        'spawn': {k: v for k, v in settings['points'][0].items() if k != 'name'},
    }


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
        # Record the observed difference instead of claiming 16-player output is calibrated.
        settings = fields(unique(fields(unique(root, 11)), 1))
        if (unique(settings, 7, 0), unique(settings, 9, 0), len(vals(fields(unique(root, 14)), 1))) != (16, 16, 16):
            raise ValueError(f'{name}: 玩家或阵营配置变化')
        objects = {(o['template_id'], o['record_id']) for o in static_objects(data) if o['static']}
        if objects != (STATIC_OBJECTS if name.startswith(('engine73/sharedmode_', 'shared73/stage_a/')) else set()):
            raise ValueError(f'{name}: 静态物件模板或实例编号变化')
        print(f'{name}: 7.3.0, {len(actual["cells"])} cells, {len(objects)} static objects')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('checkout', type=Path, help=f'{REPOSITORY} at {REVISION}')
    check(parser.parse_args().checkout)
