"""Source-bound knowledge queries. Documentation authority is not host evidence."""

from difflib import SequenceMatcher
from pathlib import Path
from unicodedata import normalize
import argparse, json, re
from authoring_io import PLUGIN, read_json, sha
from platform_version import DEFAULT_VERSION

REGISTRY = PLUGIN / 'scripts/knowledge-sources.json'
HAN = re.compile(r'[\u3400-\u4dbf\u4e00-\u9fff]+')
FORMAL_NAME = re.compile(r'[a-z_][a-z_0-9]*(?:\.[a-z_][a-z_0-9]*)*')
BUTTON_CLICK = ('按钮点击', '点击按钮', '按钮被点击', '点按钮', '监听按钮', '绑定点击', '点击事件')
AREA_CLICK = ('点击区域', '区域点击')
API_ALIASES = {
    'ClientUIPresetButtonControl.AddCursorEventListener': BUTTON_CLICK,
    'ClientUICursorEventAreaControl.AddCursorEventListener': AREA_CLICK,
    'Enum.CursorEventType.CursorClick': BUTTON_CLICK + AREA_CLICK,
    'ClientUIBaseControl.SetVisible': (
        '隐藏控件',
        '隐藏界面',
        '显示控件',
        '显示界面',
        '控件显隐',
        '显示隐藏',
    ),
    'ClientUIBaseControl.SetActive': ('停用控件', '禁用控件', '激活控件'),
    'OnUpdate': ('时停时仍更新', '暂停界面', '暂停菜单'),
    'OnLevelUpdate': ('随关卡暂停', '随关卡时停'),
    'ClientUIBaseControl.SetAnchoredPosition': (
        '设置位置',
        '设置控件位置',
        '移动控件',
        '改控件位置',
    ),
    'ClientUIBaseControl.AddKeyEventListener': ('监听按键', '按键事件', '注册按键'),
    'Script.RegisterServerSignalHandler': (
        '监听服务器信号',
        '接收服务器信号',
        '监听服务端信号',
        '接收服务端信号',
    ),
}
MATCH_BASES = ('symbol_exact', 'symbol_mention', 'alias', 'description', 'symbol_fragment')


def sources(only=None):
    registry = read_json(REGISTRY)
    if registry.get('schema') != 1:
        raise ValueError('Unknown knowledge registry schema')
    result = {}
    for key, row in registry['sources'].items():
        if only is not None and key != only:
            continue
        path = (PLUGIN / row['path']).resolve()
        if not path.is_relative_to(PLUGIN.resolve()):
            raise ValueError('Knowledge source outside plugin')
        actual = sha(path.read_bytes()) if path.is_file() else None
        result[key] = {
            **row,
            'integrity': 'passed' if actual == row['sha256'] else 'failed',
            'actual_sha256': actual,
            'editor': 'not_checked',
            'host': 'not_checked',
        }
    return result


def client_catalogue(source=None, *, include_search_details=False, official_rules=None):
    from miliastra.client.api_catalogue import catalogue

    if source is None:
        source = sources('client_api')['client_api']
    if source['integrity'] != 'passed':
        raise ValueError('Client API source changed; review source registry before use')
    parsed = catalogue(PLUGIN / source['path'], include_search_details=include_search_details)
    if parsed['sha256'] != source['sha256']:
        raise ValueError('Client API source changed during parsing')
    if official_rules is None:
        official_rules = official_api_usage()
    for symbol, rule in official_rules.items():
        if 'writable' in rule:
            owner, field = symbol.rsplit('.', 1)
            parsed['fields'][owner][field]['writable'] = rule['writable']
    return parsed, source


def client_enum_symbols():
    catalogue, _ = client_catalogue()
    return {kind.removeprefix('Enum.'): {name: name for name in names}
            for kind, names in catalogue['enums'].items()}


def search_api_text(query, limit=20, *, version=None):
    """Search the bundled API index for the text-only API command."""
    if type(limit) != int or not 1 <= limit <= 100:
        raise ValueError('limit must be 1..100')
    terms = query.casefold().split()
    if not terms:
        raise ValueError('API query cannot be empty')
    document, _ = _api_document(version)
    record = {**sources('client_api')['client_api'], 'related_official_document': document}
    if record['integrity'] != 'passed':
        raise ValueError('Client API source changed; review source registry before use')
    source = PLUGIN / record['path']
    lines = source.read_text(encoding='utf-8').splitlines()
    found = []
    section = ''
    for i, line in enumerate(lines):
        if line.startswith('#'):
            section = line
        if all(t in line.casefold() for t in terms):
            found.append(
                {
                    'line': i + 1,
                    'section': section,
                    'excerpt': '\n'.join(lines[max(0, i - 1) : i + 2]),
                }
            )
    return {
        'source': record['path'],
        'sha256': sha(source.read_bytes()),
        'matches': len(found),
        'results': found[:limit],
        'source_metadata': record,
        'scope': 'text discovery only; use knowledge api for parameter authority',
        'editor': 'not_checked',
        'host': 'not_checked',
    }


def _api_document(version):
    """Select provenance and usage from the same document revision."""
    from platform_profiles import selection

    sources = read_json(REGISTRY)['sources']
    pinned = sources['client_api']['related_official_document']
    target = DEFAULT_VERSION if version is None else version
    index, _, selected, digest = selection(target)
    if digest != sources['platform_catalogue']['sha256']:
        raise ValueError('平台资料索引的 SHA-256 校验值与登记值不一致，请核对插件安装文件。')
    ident = pinned['id']
    document = selected.get(ident)
    if document is None:
        return None, {}
    if target == DEFAULT_VERSION and (
            document['source_version'] != pinned['source_version'] or document['source_sha256'] != pinned['sha256']):
        raise ValueError('客户端 API 的默认版本与核对过的官方文档不符，请检查版本和 SHA-256。')
    rules = index['documents'][ident].get('verified_api_usage', {}).get(document['source_sha256'], {})
    source = {key: document[key] for key in (
        'id', 'official_url', 'requested_version', 'source_version', 'source_sha256', 'inherited')}
    return {**source, 'sha256': source['source_sha256']}, {name: {**rule, **source} for name, rule in rules.items()}


def official_api_usage(version=None):
    """Only expose guidance reviewed against this exact source revision."""
    return _api_document(version)[1]


def _annotate_members(matches, source, review):
    """Tie declarations to the reviewed pair of files, leaving inferred types unchanged."""
    document = source['related_official_document']
    if not document or (source['sha256'], document['source_sha256']) != (
        review['index_sha256'], review['source_sha256']
    ):
        return
    for row in matches:
        for scope in ('declared_signature', 'field_type_access_tweenable', 'lifecycle_parameters', 'enum_values'):
            line = review[scope].get(row['symbol'])
            if line is None:
                continue
            evidence = {'scope': scope, 'source_line': line, 'source_version': document['source_version']}
            if scope == 'enum_values':
                # This revision lists the values consecutively in the same order as the local index.
                evidence['source_end_line'] = line + len(row['values']) - 1
                for member in row.get('matched_values', ()):
                    member['source_line'] = line + row['values'].index(member['value'])
            row['member_evidence'] = evidence
            break


def api(symbol, *, version=None, complete=False):
    if not isinstance(symbol, str) or not symbol.strip():
        raise ValueError('Nonempty API query required')
    document, guidance = _api_document(version)
    cat, source = client_catalogue(include_search_details=True, official_rules=guidance)
    source = {**source, 'related_official_document': document}
    query = normalize('NFKC', symbol).strip().casefold().replace(':', '.')
    han = HAN.findall(query)
    names = set(FORMAL_NAME.findall(query))
    member_names = names | {query}
    phrases = {phrase for phrase in han if len(phrase) >= 4}
    short = han[0] if len(han) == 1 and not names and 2 <= len(han[0]) <= 3 else ''

    def score(name, description, member=None):
        key = name.casefold()
        if complete:
            return (0, 0) if key.startswith(query) else None
        if key == query:
            return 0, 0
        if key in names or (member and member.casefold() in member_names):
            return 1, 0
        if not han:
            return (4, 0) if member is None and query in key else None
        alias_length = max(
            (len(phrase) for phrase in API_ALIASES.get(name, ()) if phrase in query), default=0
        )
        if alias_length:
            return 2, -alias_length
        if not description:
            return None
        if short and short in description:
            return 3, -len(short)
        span = max(
            (
                SequenceMatcher(None, phrase, description, autojunk=False).find_longest_match().size
                for phrase in phrases
            ),
            default=0,
        )
        return (3, -span) if span >= 4 else None

    entries = {}
    for name, row in cat['methods'].items():
        basis = row['parameter_basis'] + [row['return_basis']]
        status = (
            'unknown' if 'unknown' in basis else 'derived' if 'derived' in basis else 'documented'
        )
        entries[name] = {**row, 'knowledge_status': status}
    entries.update(
        (f'{owner}.{name}', {**row, 'knowledge_status': 'documented'})
        for owner, fields in cat['fields'].items()
        for name, row in fields.items()
    )
    entries.update(
        (name, {'values': values, 'knowledge_status': 'documented'})
        for name, values in cat['enums'].items()
    )
    entries.update(
        (name, {**row, 'knowledge_status': 'documented', 'kind': 'lifecycle_callback'})
        for name, row in cat['callbacks'].items()
    )

    ranked = []
    for name, row in entries.items():
        rule = guidance.get(name)
        description = row.get('description') or ''
        rank = score(name, description + ' ' + rule['usage'] if rule else description)
        if name in cat['enum_members']:
            members = cat['enum_members'][name]
            hits = []
            for member in members:
                value = member['value']
                member_rank = score(f'{name}.{value}', member['description'], value)
                if member_rank is not None:
                    hits.append((member_rank, member))
            hits.sort(key=lambda item: (item[0], item[1]['line']))
            row['line'] = members[0]['line']
            if hits:
                member_rank, best = hits[0]
                rank = member_rank if rank is None else min(rank, member_rank)
                row.update(
                    line=best['line'],
                    description=best['description'],
                    matched_values=[member for _, member in hits[:3]],
                )
        if rank is not None:
            description = row.get('description')
            ranked.append(
                (
                    rank,
                    {
                        **row,
                        'symbol': name,
                        **({'official_rule': rule} if rule else {}),
                        'source': source,
                        'description': None if description in ('', '-', '—') else description,
                        'match_basis': 'symbol_prefix' if complete else MATCH_BASES[rank[0]],
                    },
                )
            )

    ranked.sort(key=lambda item: (
        item[0], item[1]['symbol'].casefold().rsplit('.', 1)[-1] != query,
        item[1]['symbol'] if han else '',
    ))
    exact = [row for rank, row in ranked if rank[0] == 0]
    matches = exact or [row for _, row in ranked[:20]]
    if complete:
        matches = sorted(exact, key=lambda row: row['symbol'].casefold())[:50]
    registry = read_json(REGISTRY)
    _annotate_members(matches, source, registry['reviewed_api_members'])
    matched_names = {
        part
        for row in matches
        for part in (row['symbol'].casefold(), row['symbol'].rsplit('.', 1)[-1].casefold())
    }
    conflicts = [
        entry
        for entry in registry['conflicts']
        if any(
            query in name.casefold() or name.casefold() in query or name.casefold() in matched_names
            for name in entry['symbols']
        )
    ]
    result = {
        'schema': 1,
        'status': 'passed' if matches else 'not_checked',
        'query': symbol,
        'requested_version': DEFAULT_VERSION if version is None else version,
        'matches': matches,
        'conflicts': conflicts,
        'scope': 'bundled API contract; documented is not editor or host verified',
        'editor': 'not_checked',
        'host': 'not_checked',
    }
    if complete:
        result['total'] = len(exact)
        result['truncated'] = len(exact) > len(matches)
    if not matches:
        result['retry_hint'] = (
            '随包客户端 Lua API 资料中未找到匹配。请用更短的术语、已知别名或正式符号重查。'
        )
    return result


IMPACT = {
    'native_nodes': ('knowledge', 'native', 'simulation', 'production'),
    'node_ports': ('knowledge', 'native', 'platform'),
    'models': ('knowledge', 'scene', 'asset_fit'),
    'model_observations': ('knowledge', 'scene', 'asset_fit'),
    'node_review': ('knowledge', 'native', 'platform'),
    'official_guide': ('knowledge', 'platform'),
    'person_actions': ('knowledge', 'scene', 'platform'),
    'resource_evidence': ('knowledge', 'ui', 'native_assets'),
    'model_bounds': ('knowledge', 'scene', 'asset_fit'),
    'media': ('knowledge', 'ui', 'native_assets'),
    'media_review': ('knowledge', 'ui', 'native_assets'),
    'images': ('knowledge', 'ui', 'native_assets'),
    'sounds': ('knowledge', 'ui', 'native_assets'),
    'native_format': ('native', 'native_changes', 'production', 'scene'),
    'editor_limits': ('platform', 'native', 'scene', 'asset_fit'),
}


def fingerprints(sources):
    """Compare logical records even if a contributor only reorganized a source file."""
    import gzip
    from authoring_io import canonical

    result = {}
    for name in IMPACT:
        if name not in sources:
            raise ValueError('Missing knowledge source: ' + name)
        path = PLUGIN / sources[name]['path']
        groups = {}

        def add(key, value):
            groups.setdefault(str(key), []).append(sha(canonical(value).encode()))

        if name in ('images', 'sounds'):
            rows = gzip.decompress(path.read_bytes()).decode().splitlines()
            for line in rows[1:]:
                add(line.partition('\t')[0], line)
        elif name == 'native_format':
            from platform_schema import EDITOR_BUILDS, initial_sections
            for key, build in EDITOR_BUILDS.items():
                add(key, repr(build))
                for number, section in initial_sections(key).items():
                    add(f'{key}/section/{number}', repr(section))
        elif name == 'editor_limits':
            from platform_profiles import profile
            for mode in ('classic', 'beyond'):
                for kind, limits in profile(DEFAULT_VERSION, mode)['limit_registry'].items():
                    for key, value in limits.items():
                        add(f'{mode}/{kind}/{key}', value)
        else:
            doc = read_json(path)
            if name == 'media':
                for batch in doc['batches']:
                    for row in batch['rows']:
                        add(f"{batch['type']}/{batch['source']['source_version']}/{row[0]}", row)
            elif name in ('node_review', 'official_guide', 'model_bounds'):
                records = doc['rows'] if name == 'node_review' else doc['documents'] if name == 'official_guide' else doc
                for ident, row in records.items():
                    add(ident, row)
            elif name == 'media_review':
                for start, end, *attrs in doc['image_spans']:
                    for ident in range(start, end + 1):
                        add(f'image/{ident}', attrs)
                for kind, index in doc['facets'].items():
                    add(f'{kind}/tags', index['tags'])
                    for ident, *facts in index['rows']:
                        add(f'{kind}/{ident}', facts)
                for key in ('summary', 'sources', 'baseline_sha256'):
                    for name_key, details in doc[key].items():
                        add(f'{key}/{name_key}', details)
            elif name == 'person_actions':
                for group, action, state, seconds, line in doc['rows']:
                    for body in group.split('、'):
                        add(f'{body}/{state}/{action}', [seconds, line])
            elif name == 'resource_evidence':
                # A field icon and an interface image may have the same ID but different meanings.
                for kind in ('icon', 'image', 'sound', 'ui_effect'):
                    group = doc[kind]
                    rows = group['extra_ids'] if kind == 'sound' else group['rows']
                    for row in rows:
                        ident = row['id'] if kind == 'icon' else row[0]
                        add(f'{kind}/{ident}', row)
                    add(f'{kind}/source', {k: v for k, v in group.items() if k not in ('rows', 'extra_ids')})
            elif name == 'node_ports':
                for row in doc['nodes']:
                    add(row['scope'] + '/' + row['call'], row)
            elif name == 'model_observations':
                for row in doc['models']:
                    add(row.get('id') or row['name'], row)
                for version, observation in doc['template_id_observations'].items():
                    for ident, record in observation['record_ids'].items():
                        add(version + '/' + ident, record)
                        if 'observed_instance_solid' in observation:
                            add(f'{version}/{ident}/solid', observation['observed_instance_solid'])
            else:
                for row in doc['nodes' if name == 'native_nodes' else 'assets']:
                    add(row['id'], row)
                for key, enum in doc.get('enums', {}).items():
                    add('enum/' + key, enum)
        result[name] = {key: sorted(values) for key, values in groups.items()}
    return result


def snapshot():
    records = sources()
    if any(r['integrity'] != 'passed' for r in records.values()):
        raise ValueError('Knowledge source changed; review registry before snapshot')
    return {
        'schema': 1,
        'kind': 'knowledge_snapshot',
        'sources': records,
        'records': fingerprints(records),
        'client_api': client_catalogue(records['client_api'])[0],
        'scope': 'bundled source snapshot; no new official, editor or host verification',
    }


def difference(before, after):
    from authoring_io import schema
    from capability_index import OWNERS
    from validation_evidence import contract

    old, new = read_json(before), read_json(after)
    for value in (old, new):
        schema(
            value,
            ('schema', 'kind', 'sources', 'client_api', 'scope', 'records'),
            ('kind', 'sources', 'client_api'),
            version=1,
        )
        if value['kind'] != 'knowledge_snapshot' or not isinstance(value['sources'], dict):
            raise ValueError('Expected knowledge snapshot')
        if not isinstance(value['client_api'], dict) or any(
            not isinstance(value['client_api'].get(k), dict)
            for k in ('methods', 'fields', 'enums', 'callbacks')
        ):
            raise ValueError('Invalid API snapshot catalogue')
    changed_sources = sorted(
        k
        for k in old['sources'].keys() | new['sources'].keys()
        if old['sources'].get(k) != new['sources'].get(k)
    )
    # Location/wording changes are source changes, not automatic signature breaks.
    metadata = {'line', 'type_source_lines', 'description'}

    def contracts(value):
        result = {}
        for group in ('methods', 'enums', 'callbacks'):
            for name, row in value[group].items():
                result[group + ':' + name] = (
                    {k: v for k, v in row.items() if k not in metadata}
                    if isinstance(row, dict)
                    else row
                )
        for owner, fields in value['fields'].items():
            for name, row in fields.items():
                result['fields:' + owner + '.' + name] = {
                    k: v for k, v in row.items() if k not in metadata
                }
        return result

    left, right = contracts(old['client_api']), contracts(new['client_api'])
    added = sorted(right.keys() - left.keys())
    removed = sorted(left.keys() - right.keys())
    changed = sorted(k for k in left.keys() & right.keys() if left[k] != right[k])
    affected = set()
    if added or removed or changed or 'client_api' in changed_sources:
        affected.update(('knowledge', 'ui', 'assembly', 'simulation', 'protocol', 'storage'))
    if 'platform_catalogue' in changed_sources:
        affected.update(('platform', 'project', 'native'))
    if 'pixels' in changed_sources:
        affected.update(('asset_inspection', 'native_assets'))
    deltas = {}
    for value in (old, new):
        if not isinstance(value.get('records', {}), dict) or any(
                not isinstance(rows, dict) for rows in value.get('records', {}).values()):
            raise ValueError('Invalid snapshot records')
    for key, owners in IMPACT.items():
        a, b = old.get('records', {}).get(key), new.get('records', {}).get(key)
        if a is not None and b is not None and a != b:
            deltas[key] = {'added': sorted(b.keys() - a.keys()), 'removed': sorted(a.keys() - b.keys()),
                           'changed': sorted(k for k in a.keys() & b.keys() if a[k] != b[k])}
        elif (a is None) != (b is None):
            deltas[key] = {'status': 'no_common_baseline'}
        if key in changed_sources or key in deltas:
            affected.update(owners)
    if set(changed_sources) - {'client_api', 'platform_catalogue', 'pixels', *IMPACT}:
        affected.update(OWNERS)
    checks = contract()['public_checks']
    affected = sorted(affected)
    cases = sorted({case for name in affected for case in checks.get(name, {}).get('cases', [])})
    coverage_gaps = {
        name: checks.get(name, {}).get('gap', '请按实际改动补做此能力的定向回归。')
        for name in affected
    }
    return {
        'schema': 1,
        'changed_sources': changed_sources,
        'record_changes': deltas,
        'api': {'added': added, 'removed': removed, 'changed': changed},
        'affected_capabilities': affected,
        'suggested_suites': sorted({case.split('::')[0] for case in cases}),
        'suggested_cases': cases,
        'coverage_gaps': coverage_gaps,
        'compatibility': 'review_required'
        if removed or changed or changed_sources or added or deltas
        else 'unchanged',
        'before_sha256': sha(Path(before).read_bytes()),
        'after_sha256': sha(Path(after).read_bytes()),
        'checks_executed': False,
        'editor': 'not_checked',
        'host': 'not_checked',
        'scope': 'review aid; semantic changes require source review; use docs diff for platform bodies',
    }


def main(argv=None):
    p = argparse.ArgumentParser()
    sub = p.add_subparsers(dest='operation', required=True)
    q = sub.add_parser('api')
    q.add_argument(
        'symbol', metavar='QUERY', help='正式名称、英文片段或中文用途'
    )
    q.add_argument('--version', help='要制作的关卡面向的平台版本')
    q.add_argument('--complete', action='store_true', help='按 Lua API 前缀补全，返回签名、来源和类型依据')
    from project_target import add_project, arguments
    add_project(q)
    sub.add_parser('sources')
    sub.add_parser('snapshot')
    coverage = sub.add_parser('coverage', help='显示当前版本核对覆盖率和待核实项')
    coverage.add_argument('--editor-save', action='append', type=Path, help='独立样本的另存文件，可重复指定')
    inspector = sub.add_parser('inspect-editor', help='只读比对本地 Windows 7.3 GIL 的构建与结构')
    inspector.add_argument('gil', type=Path)
    diff = sub.add_parser('diff')
    diff.add_argument('before')
    diff.add_argument('after')
    a = p.parse_args(argv)
    if a.operation == 'coverage':
        from platform_maintenance import report
        result = report()
        if a.editor_save:
            from sample_level73 import calibrate
            result['editor_comparison'] = calibrate(a.editor_save)
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return int(result.get('editor_comparison', {}).get('status') == 'failed')
    if a.operation == 'inspect-editor':
        from editor_comparison import compare_editor
        print(json.dumps(compare_editor(a.gil.read_bytes()), ensure_ascii=False, indent=2))
        return 0
    result = (
        api(a.symbol, version=arguments(a)['version'], complete=a.complete)
        if a.operation == 'api'
        else snapshot()
        if a.operation == 'snapshot'
        else difference(a.before, a.after)
        if a.operation == 'diff'
        else {'schema': 1, 'sources': sources()}
    )
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0
