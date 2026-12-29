"""Generate an isolated 7.3 level or inspect a Windows editor save without modifying it.

    python scripts/sample_level73.py build <new-directory>
    python scripts/sample_level73.py audit <saved-copy.gil>
    python scripts/sample_level73.py calibrate <saved-copy.gil> [<another-save.gil> ...]

Only the generated fixture is simulated. A file can attest to its recorded build and
retained settings, never to an actual import, player login, or runtime execution.
"""
import argparse
import json
from pathlib import Path

from authoring_io import output_directory, sha, write_json
from check_editor_samples import scene_fields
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


def sections(data):
    """Ignore top-level serialization order. Keep order within each repeated field."""
    result = {}
    for n, _, _, raw in container(data)[1]:
        result.setdefault(n, []).append(raw)
    return result


def differences(data, reference):
    actual, baseline = sections(data), sections(reference)
    return {'added': sorted(actual.keys() - baseline.keys()),
            'removed': sorted(baseline.keys() - actual.keys()),
            'changed': sorted(k for k in actual.keys() & baseline.keys() if actual[k] != baseline[k])}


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


def inspect_save(data, reference):
    result = inspect_sample(data, reference)
    diff = differences(data, reference)
    changed = set().union(*diff.values())
    if data == reference:
        origin = 'identical_to_generated'
    elif not changed:
        origin = 'reordered_fields_only'
    elif changed <= {29, 43}:
        origin = 'build_metadata_only'
    elif not changed.intersection({4, 5, 6, 7, 9, 10, 11, 14, 15, 25, 36, 38, 50, 54, 55}):
        origin = 'no_sample_sections_changed'
    else:
        origin = 'different_payload'
    # The fixture intentionally moves the default spawn. Compare it against the
    # generated sample, not the empty-level baseline of compare_editor().
    expected = scene_fields(container(reference)[1])
    compared = result['editor_record']['scene']['status'] == 'compared'
    actual = scene_fields(container(data)[1]) if compared else {}
    drift = [k for k in expected if k not in ('editor', 'version') and expected[k] != actual.get(k)]
    result.update(origin=origin, sections=diff, sample_scene_differences=drift if compared else None,
                  simulation={'status': 'not_checked'})
    result['checks']['sample_scene'] = compared and not drift
    # Even a matching Windows build label alone cannot establish provenance.
    result['checks']['cn_windows_record'] = result['editor_record']['region'] == 'CN'
    result['checks']['independent_payload'] = origin == 'different_payload'
    if not all(result['checks'].values()):
        result['status'] = 'failed'
    return result


def audit_save(path):
    return inspect_save(Path(path).read_bytes(), sample())


def calibrate(paths):
    """Group candidate round trips by build without registering any as trusted saves."""
    reference = sample()
    groups, seen, rows = {}, {}, []
    for index, path in enumerate(paths, 1):
        try:
            data = Path(path).read_bytes()
            digest = sha(data)
            if digest in seen:
                rows.append({'index': index, 'duplicate_of': seen[digest], 'status': 'duplicate'})
                continue
            report = inspect_save(data, reference)
        except (ValueError, OSError, IndexError, KeyError, TypeError, OverflowError, RecursionError):
            rows.append({'index': index, 'status': 'failed', 'reason': 'unreadable_or_incompatible'})
            continue
        seen[digest] = index
        editor = report['editor_record']
        row = {'index': index, 'status': report['status'], 'origin': report['origin'],
               'editor': editor['editor'], 'sections': report['sections'],
               'scene_differences': report['sample_scene_differences'],
               'failed_checks': [key for key, ok in report['checks'].items() if not ok]}
        rows.append(row)
        if row['status'] != 'passed':
            continue
        key = (editor['editor'], *editor['build'])
        group = groups.setdefault(key, {'editor': editor['editor'], 'build': editor['build'],
                                        'indices': [], 'changed_sections': {}})
        group['indices'].append(index)
        for kind, fields in row['sections'].items():
            for field in fields:
                group['changed_sections'].setdefault(f'{kind}/{field}', []).append(index)
    passed = sum(r['status'] == 'passed' for r in rows)
    return {'schema': 1, 'layer': 'static', 'scope': 'sample_comparison_only',
            'status': 'passed' if passed and all(r['status'] != 'failed' for r in rows) else 'failed',
            'reference_sha256': sha(reference), 'distinct_matches': passed, 'samples': rows,
            'candidate_builds': list(groups.values()), 'trusted_baseline_updated': False,
            'simulation': {'status': 'not_checked'}, 'editor_import': 'not_checked', 'host': 'not_checked'}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    actions = parser.add_subparsers(dest='action', required=True)
    for action in ('build', 'audit'):
        actions.add_parser(action).add_argument('path', type=Path)
    actions.add_parser('calibrate', help='逐个比较独立样本的另存文件，按构建号汇总差异').add_argument(
        'paths', nargs='+', type=Path)
    args = parser.parse_args()
    try:
        if args.action == 'calibrate':
            result = calibrate(args.paths)
        else:
            result = (build if args.action == 'build' else audit_save)(args.path)
    except (ValueError, OSError, IndexError, KeyError, TypeError, OverflowError, RecursionError):
        # Avoid including arbitrary paths, user strings or serialized records in a shareable report.
        message = ('请指定尚不存在且可写的输出目录，并检查样本生成环境。' if args.action == 'build'
                   else '无法核对存档。请确认输入为独立样本在 Windows 7.3 编辑器中的另存文件。')
        result = {'status': 'failed', 'message': message, 'editor_import': 'not_checked', 'host': 'not_checked'}
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if result['status'] == 'passed' else 1


if __name__ == '__main__':
    raise SystemExit(main())
