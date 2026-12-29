"""Compare native node data pins to complete node tables in the pinned guide, without copying prose."""
import argparse
from collections import Counter, defaultdict
import json
from pathlib import Path
import re
from unicodedata import normalize

from authoring_io import PLUGIN, read_json, sha
from graph_language import CATEGORIES, RETURNS, assembly, ports, type_text, visible
from node_table import TABLE, nodes
from platform_version import DEFAULT_VERSION


REVIEW = PLUGIN / 'scripts/node-review.json'
# The guide groups graph start/end markers separately from other events and branches.
MARKERS = RETURNS | {200042, 200126}
TITLES = set(CATEGORIES.values()) | {'其它节点'}
DIRECTIONS = {'入参': 'in', '出参': 'out'}


def _clean(value):
    return re.sub(r'\s+', '', normalize('NFKC', value.replace('\\', '').replace('*', '').replace('`', '')))


def _sections(text, ident):
    """Read each numbered heading, its single parameter table and the original one-based line range."""
    rows = []
    current = None
    for number, line in enumerate(text.splitlines(), 1):
        if line.startswith('#'):
            current = None
        if line.startswith('## '):
            match = re.fullmatch(r'## \*+\d+\\?\.\s*(.*?)\*+', line.strip())
            if not match:
                raise ValueError(f'Unknown node heading at {ident}:{number}')
            current = {'title': _clean(match[1]), 'location': [ident, number], 'in': [], 'out': []}
            rows.append(current)
        elif line.startswith('|'):
            cells = [_clean(value) for value in line.strip('|').split('|')]
            if not current or len(cells) != 4:
                raise ValueError(f'Unexpected node table at {ident}:{number}')
            if cells[:3] == ['参数类型', '参数名', '类型']:
                if len(current['location']) != 2:
                    raise ValueError(f'Duplicate node table at {ident}:{number}')
                current['location'].extend([number, number])
            elif cells[0] in DIRECTIONS and len(current['location']) == 4:
                current[DIRECTIONS[cells[0]]].append(tuple(cells[1:3]))
                current['location'][3] = number
            elif any(cells) and cells != ['---'] * 4:
                raise ValueError(f'Unrecognized parameter at {ident}:{number}')
    if not rows or any(len(row['location']) != 4 for row in rows):
        raise ValueError(f'Missing node parameter table in {ident}')
    return rows


def _category(node):
    return '其它节点' if node['id'] in MARKERS else CATEGORIES[node['class']]


def _palettes(native):
    """Use the full set of named nodes in a category. Individual names cannot disambiguate graphs."""
    palettes = defaultdict(set)
    for node in native.values():
        for graph in node['graphs']:
            palettes[_category(node), graph].add(_clean(node['zh']))
    return palettes


def _candidates(native, pages, version):
    palettes = _palettes(native)
    lookup = defaultdict(list)
    for ident, (title, rows) in pages.items():
        names = {row['title'] for row in rows}
        # The 7.3 server execution page omits the node that sends client script signals.
        if version == '7.3' and ident == 'mhw66orrrfkm':
            names.add('发送客户端脚本信号')
        graphs = {graph for (category, graph), expected in palettes.items()
                  if title == category and names == expected}
        for row in rows:
            lookup[title, row['title']].append((graphs, row))
    return lookup


def _ports(node, side, documented):
    """Compare editor labels. Graph Code identifiers may be renamed or grouped for Python syntax."""
    if side == 'in' and assembly(node) and any('~' in name for name, _ in documented):
        return [(_clean(name), typ) for name, typ in ports(node, side)[0] if typ != '流程']
    return [(_clean(node[side][i][0]), type_text(node[side][i][1])) for i in visible(node, side)]


def _compare(node, section):
    partial, conflicts = set(), []
    if not section['in'] and not section['out']:
        partial.add('empty_parameter_table')
    for side in ('in', 'out'):
        actual = section[side]
        expected = _ports(node, side, actual)
        if side == 'in':
            if node['id'] == 200000 and actual == [('输出结果(布尔型)', '布尔型')]:
                actual = [('输出结果(布尔型)', '布尔值')]
            elif node['id'] == 200122 and actual == [('输出结果(整型)', '整数')]:
                actual = [('输出结果(整数)', '整数')]
            elif (node['id'] in (200050, 200110) and not actual and assembly(node)
                  and expected == [(str(i), '枚举') for i in range(10)]):
                # The guide describes only the result. The client packs a counted list of choices.
                partial.add('undocumented_enum_slots')
                continue
            elif node['id'] == 200124 and not expected and actual == [('信号名', '字符串')]:
                # This selects a project signal declaration, not a constant data pin.
                partial.add('project_defined_ports')
                continue
        if len(actual) != len(expected):
            conflicts.append([side, 'count', len(expected), len(actual)])
        for pos, ((name, typ), (label, declared)) in enumerate(zip(expected, actual), 1):
            if not label or not name:
                partial.add('unnamed_parameter')
            elif label != name:
                conflicts.append([side, pos, 'name', name, label])
            if not declared:
                partial.add('missing_type')
            elif declared == '泛型' and ('泛型' in typ or typ == '枚举'):
                partial.add('generic_type')
            elif declared == '字典' and typ.endswith('字典'):
                partial.add('dictionary_types_unspecified')
            elif declared != typ:
                conflicts.append([side, pos, 'type', typ, declared])
    if node['id'] in (200160, 200161, 300000, 300001, 300002, 300003, 300004):
        partial.add('project_defined_ports')
    if conflicts:
        return {'status': 'conflict', 'differences': conflicts}
    if partial:
        return {'status': 'partial', 'reasons': sorted(partial)}
    return {'status': 'matched'}


def _classify(node, candidates):
    if not node['graphs']:
        return {'status': 'unmatched', 'reasons': ['no_graph_membership']}
    if not candidates:
        return {'status': 'unmatched', 'reasons': ['no_title_in_category']}
    relevant = [(graphs, section) for graphs, section in candidates
                if not graphs or graphs.intersection(node['graphs'])]
    if not relevant:
        return {'status': 'unmatched', 'reasons': ['other_graphs_only']}
    locations = [s['location'] for _, s in relevant]
    if any(not graphs or not graphs.issubset(node['graphs']) for graphs, _ in relevant):
        result = {'status': 'ambiguous', 'reasons': ['graph_scope']}
    elif len({item[0] for item in locations}) != len(locations):
        result = {'status': 'ambiguous', 'reasons': ['repeated_title_in_article']}
    elif any(section[side] != relevant[0][1][side] for _, section in relevant for side in ('in', 'out')):
        result = {'status': 'ambiguous', 'reasons': ['inconsistent_tables']}
    else:
        result = _compare(node, relevant[0][1])
    return {**result, 'locations': locations}


def review(index, originals, version=DEFAULT_VERSION):
    """Produce the review manifest for an externally acquired, pinned set of Markdown documents."""
    pages, digests = {}, {}
    for ident, row in sorted(index['documents'].items()):
        if row['title'] not in TITLES:
            continue
        text = originals[ident].strip() + '\n'
        digest = sha(text.encode())
        if digest != row['versions'][version]['source_sha256']:
            raise ValueError(f'Node document differs from index: {ident}')
        pages[ident] = (row['title'], _sections(text, ident))
        digests[ident] = digest
    native = nodes()
    candidates = _candidates(native, pages, version)
    rows = {str(n['id']): _classify(n, candidates.get((_category(n), _clean(n['zh']))))
            for n in native.values()}
    return {'schema': 1, 'version': version, 'table_sha256': sha(TABLE.read_bytes()),
            'documents': digests, 'sections': sum(len(items) for _, items in pages.values()), 'rows': rows}


def encode_review(data):
    """One short row per type ID to keep changes reviewable."""
    header = json.dumps({k: v for k, v in data.items() if k != 'rows'}, ensure_ascii=False, indent=2)
    rows = [f'    "{ident}": ' + json.dumps(row, ensure_ascii=False, separators=(',', ':'))
            for ident, row in data['rows'].items()]
    return (header[:-2] + ',\n  "rows": {\n' + ',\n'.join(rows) + '\n  }\n}\n').encode()


def coverage(data):
    counts = Counter(row['status'] for row in data['rows'].values())
    total = len(data['rows'])
    return {'version': data['version'], 'documents': len(data['documents']), 'sections': data['sections'],
            'total': total, 'by_status': dict(sorted(counts.items())),
            'matched_percent': round(100 * counts['matched'] / total, 2) if total else 0}


if __name__ == '__main__':
    from check_platform_sources import snapshot
    from platform_profiles import CATALOGUE

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--archives', type=Path, required=True)
    parser.add_argument('--write', action='store_true', help='Replace the bundled review after checking the sources')
    args = parser.parse_args()
    articles = snapshot(args.archives, DEFAULT_VERSION)
    result = review(read_json(CATALOGUE), {key: value['original'] for key, value in articles.items()})
    print(json.dumps(coverage(result), ensure_ascii=False))
    if args.write:
        REVIEW.write_bytes(encode_review(result))
    elif read_json(REVIEW) != result:
        raise ValueError('Bundled node review differs from the current guide or native table')
