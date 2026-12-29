"""Read a single game's declared target, without scanning workspaces or guessing a GIL build."""
from pathlib import Path

from authoring_io import read_json
from platform_version import DEFAULT_VERSION

DEFAULT_MODE = 'beyond'
LOOKUPS = ('api_lookup', 'docs_search', 'nodes_lookup', 'resources_lookup')


def add_project(parser):
    parser.add_argument('--project', type=Path, help='工程根目录，默认从当前目录的 game.json 或 scene.json 读取')


def scene_settings(scene, prior=None):
    paths = scene.get('catalogues', [])
    if not isinstance(paths, list) or any(not isinstance(p, str) or not p for p in paths):
        raise ValueError('场景 catalogues 须为路径列表')
    return scene.get('version', prior or DEFAULT_VERSION), scene.get('mode', DEFAULT_MODE), paths


def discover(root=None):
    from miliastra.mcp.workspace import mounted_path

    base = Path(root or Path.cwd()).resolve(strict=True)
    if not base.is_dir():
        raise ValueError('工程路径须为目录')

    def local(path):
        if not path.is_relative_to(base) or not path.resolve().is_relative_to(base):
            raise ValueError('工程配置及目录须位于工程内')
        checked = mounted_path(path, (base,), detail='project context')
        if checked is None:
            raise ValueError('工程配置及目录须位于工程内')
        return checked

    def source(path):
        obj = read_json(local(path))
        if not isinstance(obj, dict):
            raise ValueError('工程或场景配置须为 JSON 对象')
        return obj

    for folder in (base, base / 'source'):
        game_path = local(folder / 'game.json')
        layout = local(folder / 'scene.json')
        game = source(game_path) if game_path.is_file() else {}
        if game.get('schema') == 'miliastra-game/v1':
            scene = game.get('scene', {})
            origin = game_path
            if isinstance(scene, str):
                origin = local(folder / scene)
                scene = source(origin)
            if not isinstance(scene, dict):
                raise ValueError('scene 须为场景对象或文件路径')
            if folder != base and layout.is_file() and origin != layout:
                staged = source(layout)
                for key in ('version', 'mode'):
                    if key in scene and key in staged and scene[key] != staged[key]:
                        raise ValueError('game.json 与 scene.json 的 ' + key + ' 不一致')
                scene = {**staged, **scene}
        elif layout.is_file():
            scene = source(layout)
            if scene.get('schema') != 1 or 'mode' not in scene:
                continue
            origin = layout
        else:
            level = local(folder / 'level.json')
            if not level.is_file():
                continue
            config = source(level)
            if config.get('schema') != 'miliastra-level-spec/v1':
                continue
            scene = {'version': config.get('platform_version', DEFAULT_VERSION)}
            origin = level
        version, mode, paths = scene_settings(scene)
        if mode not in ('classic', 'beyond'):
            raise ValueError('工程模式须为 classic 或 beyond')
        return {'source': origin.relative_to(base).as_posix(), 'version': version, 'mode': mode,
                'catalogues': [str(local(origin.parent / p)) for p in paths]}
    return {'source': None, 'version': DEFAULT_VERSION, 'mode': None, 'catalogues': []}


def resolve_target(context, version=None, mode=None, catalogues=()):
    selected = context['version'] if version is None else version
    if not isinstance(selected, str) or not selected:
        raise ValueError('工程版本未知，请明确指定查询版本')
    same_target = selected == context['version']
    return {'version': selected, 'mode': mode or context['mode'],
            'catalogues': list(catalogues or (context['catalogues'] if same_target else []))}


def arguments(args):
    return resolve_target(discover(args.project), getattr(args, 'version', None),
                          getattr(args, 'mode', None), getattr(args, 'catalogue', ()))
