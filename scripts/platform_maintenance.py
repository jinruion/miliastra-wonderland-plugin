"""Compare the bundled platform contracts to the official index and pinned upstream inputs."""
import argparse
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from contextlib import redirect_stdout
from http.client import HTTPException
from io import StringIO
import json
import os
from pathlib import Path
import re
from tempfile import TemporaryDirectory
from zipfile import BadZipFile
from time import sleep
from urllib.request import Request, urlopen

from authoring_io import read_json, sha
from check_contract_sources import _api_tables
from check_editor_samples import REVISION, SAMPLES, check as check_samples
from check_platform_sources import COMMITS, read_snapshot, snapshot, verify
from check_resource_sources import MODEL_GUIDES
from knowledge import REGISTRY
from platform_profiles import CATALOGUE, documents as selected_documents
from platform_version import DEFAULT_VERSION
from prepare_node_review import REVIEW, coverage

OFFICIAL = 'https://act-webstatic.mihoyo.com/ugc-tutorial/knowledge/cn/zh-cn'
OFFICIAL_INDEX = Path(__file__).with_name('official-guide-digests.json')
MIRROR = 'duduk233/Miliastra-knowledge'
SEARCH = 'klee-windtrace/miliastra-search'
NODE_DIGEST = '57f7c1913fc8ef8eb0cf1f464720e5021a09a7fc856f3a5e39a95c4f982868f7'
API = 'mhtakr07vej4'
CHANGES = ('added', 'removed', 'modified')
# Track the individual metadata files. Unrelated code commits do not invalidate the review.
RESOURCE_FILES = {
    'model': ('FurinaWai77/miliastra-crazyworld-3d-modeling', 'data/measured_bounds_seed.json',
              'ec4d9fc04574c3e2f87edd4dc2f3c73165f759f0'),
    'image': ('HarukaTea/miliastra-2d-lua-skill', 'assets/asset-index.jsonl.gz', None),
    'sound': ('duduk233/miliastra-sfx-search', 'data/sound-v2.json', None),
    'ui_effect': ('duduk233/miliastra-beyond-simulator', 'studio/assets/ui-vfx-data.json', None),
}


def official_index(catalog, texts, headings):
    """Record fingerprints of the official site independently of Markdown formatting."""
    rows = {}

    def visit(entries):
        for entry in entries:
            key = entry['real_id']
            if (not re.fullmatch('[a-zA-Z0-9_-]{1,80}', key) or key in rows
                    or entry['doc_type'] != 'document' or key != entry['path_id']):
                raise ValueError('Official catalogue format or identity changed')
            rows[key] = {
                'title': entry['title'], 'updated_at': entry['updated_at'],
                'text': sha(texts[key].encode()),
                'headings': sha(json.dumps([(h['level'], h.get('text', '')) for h in headings[key]],
                                           ensure_ascii=False).encode()),
            }
            visit(entry['children'])

    visit(catalog)
    if not rows or rows.keys() != texts.keys() or not headings.keys() <= rows.keys():
        raise ValueError('Official catalogue and content disagree')
    return rows


def delta(before, after):
    return {'added': sorted(after.keys() - before.keys()), 'removed': sorted(before.keys() - after.keys()),
            'modified': sorted(k for k in before.keys() & after.keys() if before[k] != after[k])}


def changed(diff):
    return [key for kind in CHANGES for key in diff[kind]]


def impact(ids, *, nodes=False, resources=False):
    """Map changed chapters to runnable test modules, including new, unclassified articles."""
    groups = {'knowledge': ['test_platform_consistency', 'test_platform_maintenance'],
              'client_ui': ['test_chinese_lookup', 'test_client_types'],
              'graph': ['test_node_review', 'test_node_table', 'test_dynamic_nodes'],
              'level': ['test_player_layout', 'test_scene_target', 'test_game_systems'],
              'resources': ['test_platform_resources', 'test_resource_evidence'],
              'scene': ['test_scene_motion', 'test_native_entity_transform']}
    from task_search import TASKS

    node_docs = read_json(REVIEW)['documents']
    task_docs = {key for _, _, links in TASKS.values() for key, _, _ in links}
    groups['examples'] = ['test_task_search', 'test_worked_examples']
    affected = {'knowledge'} if ids or nodes or resources else set()
    if resources:
        affected.add('resources')
    if nodes:
        affected.add('graph')
    for key in ids:
        if key in task_docs:
            affected.add('examples')
        if key in node_docs or key in ('mhb4giryqciu', 'mhsqkq95pkk2'):
            affected.add('graph')
        if key in (API, 'mhbgxf0nynww', 'mhlz2lrly3dq'):
            affected.add('client_ui')
        if key in ('mhn9vpia00qc', 'mh74ae9fsg8i', 'mhctmgi51lpo', 'mhe1ixri46ta', 'mh796lr44x0e'):
            affected.add('level')
        if key in MODEL_GUIDES or key in ('mh4imrrhzdzi', 'mh74ae9fsg8i'):
            affected.add('resources')
        if key in ('mhnmcmipncrg', 'mhuqbn9yn5bu', 'mhuiob9dg1dm', 'mh8w69rzuc3i', 'mho2hirgodxi'):
            affected.add('scene')
    return {name: groups[name] for name in sorted(affected)}


def api_members(article):
    if article is None:
        return {}
    tables = _api_tables(['', *article['original'].splitlines()])
    if not all(tables[:4]):
        raise ValueError('Incomplete client API tables')
    return {kind + '/' + name: signature for kind, table in
            zip(('method', 'field', 'callback', 'enum'), tables[:4], strict=True)
            for name, signature in table.items()}


def mirror_diff(before, after):
    documents = delta({k: row['sha256'] for k, row in before.items()},
                      {k: row['sha256'] for k, row in after.items()})
    try:
        members = delta(api_members(before.get(API)), api_members(after.get(API)))
    except (ValueError, IndexError, KeyError):
        members = {'status': 'unparsed', 'document': API}
    return {'documents': documents, 'client_api': members}


def node_diff(before, after):
    for table in (before, after):
        if table['formatVersion'] != 2 or not all(table[k] for k in ('nodes', 'enums', 'kernels')):
            raise ValueError('Unrecognised node source format')
    return {kind: delta(before[kind], after[kind]) for kind in ('nodes', 'enums', 'kernels')}


def report():
    """Offline coverage, with the actual unresolved IDs, independent of network checks."""
    from graph_language import library, query_only_reason
    from node_table import nodes
    from person_actions import presets
    from media_review import summary as media_summary

    index, official = read_json(CATALOGUE), read_json(OFFICIAL_INDEX)
    documents = index['documents']
    expected = {key: row['title'] for key, row in documents.items() if DEFAULT_VERSION in row['versions']}
    if (official['version'] != DEFAULT_VERSION or official['url'] != OFFICIAL
            or expected != {key: row['title'] for key, row in official['documents'].items()}):
        raise ValueError('Official baseline is out of sync with the selected guide')
    review = read_json(REVIEW)
    if review['version'] != DEFAULT_VERSION or review['table_sha256'] != sha(REVIEW.with_name('native-nodes.json').read_bytes()):
        raise ValueError('Stale node review')
    pending = {}
    for key, row in review['rows'].items():
        if row['status'] != 'matched':
            pending.setdefault(row['status'], []).append(int(key))
    reviewed = read_json(REGISTRY)['reviewed_api_members']
    from resource_catalogue import RESOURCE_EVIDENCE, RESOURCE_EVIDENCE_SHA256, search
    if sha(RESOURCE_EVIDENCE.read_bytes()) != RESOURCE_EVIDENCE_SHA256:
        raise ValueError('Resource evidence digest mismatch')
    media = read_json(RESOURCE_EVIDENCE)
    measured = {r['id']: r['bounds'] for r in search(resource_type='model')['resources'] if 'bounds' in r}
    size_conflicts = sorted(key for key, box in measured.items() if box['conflict_axes'])
    models = read_json(REVIEW.with_name('scene-model-candidates.json'))['template_id_observations'][DEFAULT_VERSION]
    sources = {v: dict(Counter(r['source_version'] for r in selected_documents(v).values())) for v in COMMITS}
    conflicts = [key for key in expected
                 if documents[key]['versions'][DEFAULT_VERSION].get('summary_kind') == 'conflicting_source']
    query_only = sorted(set(nodes()) - {row['id'] for row in library()})
    return {
        'schema': 1, 'version': DEFAULT_VERSION, 'scope': 'static', 'documents': len(expected),
        'official_ids_and_titles': len(official['documents']), 'documents_by_source': sources,
        'nodes': {**coverage(review), 'graph_code': len(library()),
                  'query_only': query_only,
                  'query_only_reasons': {str(i): query_only_reason(nodes()[i]) for i in query_only}},
        'person_actions': sum(1 for _ in presets()),
        'media_review': media_summary(),
        'resource_evidence': {
            'sound_ids_7_3': media['sound']['verified_identity_count'],
            'icon_ids_7_3': len({row['id'] for row in media['icon']['rows']}),
            'image_index_rows': len(media['image']['rows']), 'image_version': media['image']['source']['source_version'],
            'ui_effect_index_rows': len(media['ui_effect']['rows']), 'ui_effect_version': media['ui_effect']['source']['source_version'],
            'static_model_ids_7_3': len(models['record_ids']), 'measured_model_bounds': len(measured),
            'model_size_comparison': dict(Counter(row['comparison'] for row in measured.values())),
            'scene_effects_by_source': search(resource_type='effect', limit=1)['matches_by_source_version'],
            'runtime': 'not_checked',
        },
        'client_api': {key: len(reviewed[key]) for key in (
            'declared_signature', 'field_type_access_tweenable', 'lifecycle_parameters', 'enum_values')},
        'character_ids': len(index['character_ids'][DEFAULT_VERSION]['rows']),
        'editor': {'OSRELWin7.3.0': len(SAMPLES), 'CNRELWin7.3.0': 0},
        'pending': {'nodes': pending, 'conflicting_documents': conflicts,
                    'model_size_delta_over_1mm': size_conflicts,
                    'model_size_review': [{'id': key, **{k: measured[key][k] for k in
                                           ('comparison', 'conflict_axes', 'delta_from_catalogue_m')}}
                                          for key in size_conflicts],
                    'editor': ['CNRELWin7.3.0', 'notification_bindings:4553,4556'],
                    'runtime': 'editor_import_and_playtest'},
    }


def fetch(url):
    """Only public data from fixed endpoints, never running downloaded files. The job token only lifts the API rate limit."""
    for attempt in range(3):
        try:
            headers = {'User-Agent': 'miliastra-source-check'}
            if url.startswith('https://api.github.com/') and os.environ.get('GITHUB_TOKEN'):
                # Shared runners exhaust the anonymous API limit; the read-only job token avoids that.
                headers['Authorization'] = f"Bearer {os.environ['GITHUB_TOKEN']}"
            with urlopen(Request(url, headers=headers), timeout=30) as response:
                data = response.read(16 * 1024 * 1024 + 1)
            if len(data) > 16 * 1024 * 1024:
                raise ValueError('Source exceeds review size limit')
            return data
        except (OSError, HTTPException):
            if attempt == 2:
                raise
            sleep(2 ** attempt)


def revision(repo):
    value = json.loads(fetch(f'https://api.github.com/repos/{repo}/commits/HEAD'))['sha']
    if not re.fullmatch('[0-9a-f]{40}', value):
        raise ValueError('Bad upstream revision')
    return value


def archive_url(commit):
    return f'https://codeload.github.com/{MIRROR}/zip/{commit}'


def raw_url(commit, name):
    return f'https://raw.githubusercontent.com/{SEARCH}/{commit}/{name}'


def pinned(directory):
    """The same checks run against a local archive directory or the downloaded pins."""
    result = verify(read_json(CATALOGUE), directory)
    with redirect_stdout(StringIO()):
        check_samples(directory)
    result['editor_samples'] = len(SAMPLES)
    raw = (directory / 'nodes.json').read_bytes()
    if sha(raw) != NODE_DIGEST:
        raise ValueError('Pinned node source changed')
    native = read_json(REVIEW.with_name('native-nodes.json'))
    if set(json.loads(raw)['nodes']) != {str(r['id']) for r in native['nodes']}:
        raise ValueError('Node ID sets differ')
    result['native_nodes'] = len(native['nodes'])
    # Rehearse the change detector on an actual upgrade even if upstream is unchanged.
    before = snapshot(directory, '7.2')
    after = snapshot(directory, '7.3')
    result['upgrade_7_2_to_7_3'] = mirror_diff(before, after)
    if result['upgrade_7_2_to_7_3']['client_api'] != {
            'added': [], 'removed': [], 'modified': ['enum/Enum.ParamType']}:
        raise ValueError('7.2 to 7.3 client interface comparison changed')
    return result


def resource_revision(kind):
    repo, path, expected = RESOURCE_FILES[kind]
    if expected is None:
        source = read_json(REVIEW.with_name('resource-evidence.json'))[kind]['source']
        if source['repository'] != 'https://github.com/' + repo or source['upstream_path'] != path:
            raise ValueError('Resource metadata source differs from monitoring target')
        expected = source['blob_sha']
    value = json.loads(fetch(f'https://api.github.com/repos/{repo}/contents/{path}'))
    if value['type'] != 'file' or not re.fullmatch('[0-9a-f]{40}', value['sha']):
        raise ValueError('Unrecognised resource index')
    return {'path': f'{repo}/{path}', 'from': expected, 'to': value['sha'],
            'modified': value['sha'] != expected}


def review_media(directory):
    """Download only the fixed public JSON metadata. Never follow URLs in the files."""
    import media_review

    folder = directory / 'catalogues'
    folder.mkdir(exist_ok=True)
    for name, url in media_review.SOURCES.items():
        (folder / name).write_bytes(fetch(url))
    baseline, actual = media_review.pinned(), media_review.compare(folder)
    return {'modified': baseline != actual, 'effect_changes': media_review.changes(baseline, actual),
            'modified_files': [name for name in media_review.SOURCES
                               if baseline['sources'][name] != actual['sources'][name]]}


def online(directory):
    result = report()
    inputs = {f'knowledge{v.replace(".", "")}.zip': archive_url(c) for v, c in COMMITS.items()}
    inputs.update({f'test/cases/{name}': raw_url(REVISION, 'test/cases/' + name) for name in SAMPLES})
    inputs['nodes.json'] = raw_url(REVISION, 'data/nodes.json')

    def download(name):
        path = directory / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(fetch(inputs[name]))

    with ThreadPoolExecutor(max_workers=4) as pool:
        list(pool.map(download, inputs))
    result['verified'] = pinned(directory)
    # The immutable evidence is a release gate. Keep independent live-source failures
    # visible without discarding results from the other two sources.
    failures, upstream, ids = {}, {}, set()
    for source in ('official', 'mirror', 'miliastra-search'):
        try:
            if source == 'official':
                current = official_index(*(json.loads(fetch(f'{OFFICIAL}/{name}.json'))
                                           for name in ('catalog', 'textMap', 'headingsMap')))
                diff = delta(read_json(OFFICIAL_INDEX)['documents'], current)
                upstream[source] = {'documents': diff}
                ids.update(changed(diff))
            elif source == 'mirror':
                head = revision(MIRROR)
                before = snapshot(directory, DEFAULT_VERSION)
                after = before
                if head != COMMITS[DEFAULT_VERSION]:
                    path = directory / 'candidate.zip'
                    path.write_bytes(fetch(archive_url(head)))
                    after = read_snapshot(path, head)
                diff = mirror_diff(before, after)
                upstream[source] = {'from': COMMITS[DEFAULT_VERSION], 'to': head, **diff}
                ids.update(changed(diff['documents']))
                if diff['client_api'].get('status') == 'unparsed':
                    failures[source] = 'client_api_format_changed'
            else:
                head = revision(SEARCH)
                before = read_json(directory / 'nodes.json')
                after = before if head == REVISION else json.loads(fetch(raw_url(head, 'data/nodes.json')))
                upstream[source] = {'from': REVISION, 'to': head, **node_diff(before, after)}
        except (OSError, HTTPException, BadZipFile, KeyError, IndexError, TypeError, ValueError) as exc:
            failures[source] = type(exc).__name__
    resources = upstream['resources'] = {}
    for kind in RESOURCE_FILES:
        try:
            resources[kind] = resource_revision(kind)
        except (OSError, HTTPException, KeyError, TypeError, ValueError) as exc:
            failures[kind] = type(exc).__name__
    try:
        resources['media'] = review_media(directory)
    except (OSError, HTTPException, KeyError, IndexError, TypeError, ValueError) as exc:
        failures['media'] = type(exc).__name__
    nodes = upstream.get('miliastra-search', {})
    node_changes = any(changed(nodes[key]) for key in ('nodes', 'kernels', 'enums') if key in nodes)
    result['upstream'] = upstream
    result['pending']['source_errors'] = failures
    result['pending']['articles'] = [
        {'id': key, 'url': f'https://act.mihoyo.com/ys/ugc/tutorial/detail/{key}',
         'affected': sorted(impact({key}))} for key in sorted(ids)
    ]
    result['pending']['resource_indexes'] = [k for k, row in resources.items() if row['modified']]
    result['impact'] = impact(ids, nodes=node_changes, resources=bool(result['pending']['resource_indexes']))
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group()
    group.add_argument('--online', action='store_true', help='Check pinned data and compare public upstream sources')
    group.add_argument('--archives', type=Path, help='Check pinned ZIPs, nodes.json and test/cases offline')
    parser.add_argument('--editor-save', action='append', type=Path, help='核对本地独立样本另存结果，可重复指定')
    parser.add_argument('--out', type=Path)
    args = parser.parse_args()
    if args.out:
        dest = args.out.resolve()
        if (args.out.suffix.lower() in ('.gil', '.gia') or dest.suffix.lower() in ('.gil', '.gia')
                or any(dest == path.resolve() or (dest.exists() and path.exists() and dest.samefile(path))
                       for path in args.editor_save or ())):
            parser.error('报告不能覆盖输入样本或关卡文件')
    if args.online:
        with TemporaryDirectory() as tmp:
            data = online(Path(tmp))
    else:
        data = report()
        if args.archives:
            data['verified'] = pinned(args.archives)
    if args.editor_save:
        from sample_level73 import calibrate
        data['editor_comparison'] = calibrate(args.editor_save)
    output = json.dumps(data, ensure_ascii=False, indent=2) + '\n'
    if args.out:
        with TemporaryDirectory(dir=args.out.parent) as staging:
            candidate = Path(staging) / 'report.json'
            candidate.write_text(output, encoding='utf-8')
            candidate.replace(args.out)
        print(f"{data['version']} documents={data['documents']} nodes={data['nodes']['by_status']}")
        if data.get('impact'):
            print('::warning::Upstream changes require review. See the platform report.')
    else:
        print(output, end='')
    if data.get('editor_comparison', {}).get('status') == 'failed':
        raise SystemExit('Editor sample comparison failed. See the platform report.')
    if data['pending'].get('source_errors'):
        # An outage upstream must not block a release; pinned evidence above stays fatal.
        print('::warning::Live source checks incomplete. See the platform report.')


if __name__ == '__main__':
    main()
