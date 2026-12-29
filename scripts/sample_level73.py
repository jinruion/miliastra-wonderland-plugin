"""Generate an isolated 7.3 level or inspect a Windows editor save without modifying it.

    python scripts/sample_level73.py build <new-directory>
    python scripts/sample_level73.py audit <saved-copy.gil>

Only the generated fixture is simulated. A file can attest to its recorded build and
retained settings, never to an actual import, player login, or runtime execution.
"""
import argparse
import json
from pathlib import Path

from authoring_io import output_directory, sha, write_json
from editor_comparison import compare_editor
from level_authoring import initial_level
from level_inventory import container, fields, unique, vals
from miliastra.native.core import apply, audit, get, model, ref
from miliastra.native.gameplay import set_native_player_group
from miliastra.native.graph_file import write
from miliastra.native.graph_words import Words
from miliastra.native.level_rules import set_level_settings, set_native_teams
from miliastra.native.new_graph import add_graph
from miliastra.native.readback import Level
from node_build import placements


# 4551 feeds a generic list and a branch. No nickname request, mail or account
# information is needed. The log contains only the fixed success message.
GRAPH = '''"""
graph_id: seats73
graph_name: 进场校验
graph_type: server
"""
class 进场校验:
    def on_实体创建时(self, 事件源实体, 事件源GUID):
        凭证: "玩家凭证" = 获取目标玩家凭证(self.game, 目标玩家=事件源实体)
        列表: "玩家凭证列表" = 拼装列表(self.game, 凭证)
        数量: "整数" = 获取列表长度(self.game, 列表=列表)
        if 数量 == 1:
            打印字符串(self.game, 字符串="进场校验完成")
'''


def player_targets(data):
    _, root = container(data)
    owner, = (get(row, 1, 0) for row in vals(fields(unique(root, 4)), 1) if get(row, 2, 0) == 1000000)
    return [(4, owner)] + [(5, ident) for ident, template in placements(data) if template == owner]


def sample():
    data = initial_level('seats73', platform_version='7.3')
    data, _ = set_native_player_group(data, {'min_players': 1, 'max_players': 16})
    data, _ = set_native_teams(data, {
        'teams': [{'name': f'席位{i}', 'players': [i]} for i in range(1, 17)],
        'factions': [f'备用{i}' for i in range(1, 13)],
    })
    points = [{'name': f'点{i + 1}', 'position_m': [3 + i % 6 * 3, 0, 3 + i // 6 * 3]} for i in range(30)]
    data, _ = set_level_settings(data, {
        'shared_spawns': False, 'spawns': points,
        'respawns': [dict(point, priority=i, initially_active=i < 2) for i, point in enumerate(points)],
    })
    data, graph = add_graph(data, GRAPH)
    operations = [{'op': 'mount', 'section': section, 'entity_id': ident, 'graph_id': graph['graph_id']}
                  for section, ident in player_targets(data)]
    data, _ = apply(data, {'schema': 2, 'base_sha256': sha(data), 'operations': operations,
                           'allowed_top_level_fields': [4, 5]}, Path.cwd())
    return data


def graph_body(contents, graph):
    # Graph IDs, revision hashes and canvas coordinates can change on save.
    source, _ = write(graph, Words(contents))
    return source.partition('\nclass ')[2]


def payload(data):
    return b''.join(raw for n, _, _, raw in container(data)[1] if n not in (29, 43))


def inspect_sample(data, reference):
    """Compare structural facts only. Don't execute the candidate's scripts or echo its contents."""
    editor = compare_editor(data)
    report = audit(data, platform_version='7.3')
    settings = Level(data).read('settings', '')
    expected = Level(reference).read('settings', '')
    actual, baseline = model(data), model(reference)
    checks = {'native_audit': report['status'] == 'passed', 'registry': editor['registry_matches'],
              'reserved_seats': editor['seats'] == 16}
    for key in ('groups', 'factions', 'spawns', 'respawns', 'points', 'shared_spawns'):
        checks[key] = settings.get(key) == expected.get(key)
    graph, = baseline['graphs']
    candidates = [g for g in actual['graphs'] if g['name'] == graph['name']]
    checks['node_4551'] = (len(candidates) == 1
                           and any(ref(get(node, 2, default=b'')) == 4551 for node in candidates[0]['nodes'].values()))
    checks['check_in_graph'] = (len(candidates) == 1 and len(candidates[0]['nodes']) == len(graph['nodes'])
                                and graph_body(actual, candidates[0]) == graph_body(baseline, graph))
    mounted = [(row['section'], row['entity_id']) for row in actual['mounts']
               if len(candidates) == 1 and row['graph_id'] == candidates[0]['id']]
    checks['player_mounts'] = (len(mounted) == len(baseline['mounts'])
                               and sorted(mounted) == sorted(player_targets(data)))
    return {
        'schema': 1, 'layer': 'static', 'sha256': sha(data), 'editor_record': editor,
        'status': 'passed' if all(checks.values()) else 'failed', 'checks': checks,
        'counts': {key: len(settings.get(key, ())) for key in ('factions', 'spawns', 'respawns')},
        'editor_import': 'not_checked', 'host': 'not_checked',
    }


def build(out):
    from miliastra.play.world import World

    data = sample()
    result = inspect_sample(data, data)
    world = World(data, players=16, scripts=False)
    hits = sum(1 for _, graph, line in world.log if (graph, line) == ('进场校验', '进场校验完成'))
    players = len(world.players)
    teams = len({p.faction for p in world.players})
    starts = len({tuple(p.character.home[0]) for p in world.players})
    if (result['status'] != 'passed' or set(result['counts'].values()) != {30} or world.problems
            or (players, teams, starts, hits) != (16, 16, 16, 16)):
        raise ValueError('7.3 样本未通过生成自检')
    result.update(origin='generated', simulation={'status': 'passed', 'players': players,
                                                  'player_factions': teams, 'starts': starts, 'check_ins': hits})
    with output_directory(out) as stage:
        (stage / 'level.gil').write_bytes(data)
        (stage / 'check_in.py').write_text(GRAPH, encoding='utf-8', newline='\n')
        write_json(stage / 'report.json', result)
    return result


def audit_save(path):
    data = Path(path).read_bytes()
    reference = sample()
    result = inspect_sample(data, reference)
    if data == reference:
        origin = 'identical_to_generated'
    elif payload(data) == payload(reference):
        origin = 'build_metadata_only'
    else:
        origin = 'different_payload'
    result.update(origin=origin, simulation={'status': 'not_checked'})
    # Even a matching Windows build label alone cannot establish provenance.
    result['checks']['cn_windows_record'] = result['editor_record']['region'] == 'CN'
    result['checks']['independent_payload'] = origin == 'different_payload'
    if not all(result['checks'].values()):
        result['status'] = 'failed'
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', choices=('build', 'audit'))
    parser.add_argument('path', type=Path)
    args = parser.parse_args()
    try:
        result = (build if args.action == 'build' else audit_save)(args.path)
    except (ValueError, OSError, IndexError, KeyError, TypeError):
        # Avoid including arbitrary paths, user strings or serialized records in a shareable report.
        message = ('请指定尚不存在且可写的输出目录，并检查样本生成环境。' if args.action == 'build'
                   else '无法核对存档。请确认输入为独立样本在 Windows 7.3 编辑器中的另存文件。')
        result = {'status': 'failed', 'message': message, 'editor_import': 'not_checked', 'host': 'not_checked'}
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if result['status'] == 'passed' else 1


if __name__ == '__main__':
    raise SystemExit(main())
