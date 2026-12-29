"""The plugin's evidence-bound value port contracts."""
from copy import deepcopy
from functools import lru_cache
from unicodedata import normalize
import re
import json

from authoring_io import PLUGIN, sha
from graph_language import identifier, library, table_line, type_text, visible
from node_table import TABLE, nodes, table
from platform_version import DEFAULT_VERSION
from prepare_node_review import REVIEW, coverage


REGISTRY = PLUGIN / 'scripts/node-contracts.json'
# The graph kinds Graph Code writes, by the name the editor gives them.
GRAPH_KINDS = {'server': '服务器节点图', 'filter': '过滤器节点图', 'skill': '技能节点图'}

@lru_cache(maxsize=1)
def node_contracts():
    raw = REGISTRY.read_bytes()
    data = json.loads(raw.decode('utf-8-sig'))
    if data['schema'] != 2:
        raise ValueError('Unknown supported node contract schema')
    source = {'path': REGISTRY.relative_to(PLUGIN).as_posix(), 'sha256': sha(raw)}
    contracts = {(row['scope'], row['call']): {
        **row, 'contract': source, 'source_sha256': data['source_sha256'][row['document_id']],
    } for row in data['nodes']}
    if len(contracts) != len(data['nodes']):
        raise ValueError('Node contract scope and call must be unique')
    return contracts


def port_evidence(scope, call, *, version=None):
    from platform_profiles import documents

    return _port_evidence(node_contracts()[(scope, call)], documents(DEFAULT_VERSION if version is None else version))


def _port_evidence(contract, records):
    document = records[contract['document_id']]
    revision = document['source_version']
    location = contract['revisions'].get(revision)
    if not location or document['source_sha256'] != contract['source_sha256'].get(revision):
        raise ValueError(f'{revision} {contract["call"]} port evidence differs from its contract')
    return {
        **{key: document[key] for key in ('id', 'path', 'sha256', 'source_kind', 'official_url',
                                         'requested_version', 'source_version', 'source_sha256', 'inherited')},
        'source_section': location['section'],
        'source_line': location['line'],
        'scope': 'documented_value_ports',
        'usage': contract['usage'],
        'contract': dict(contract['contract']),
        'documented_inputs': [{'name': name, 'type': kind} for name, kind in contract['inputs']],
        'documented_outputs': [{'name': name, 'type': kind} for name, kind in contract['outputs']],
    }


@lru_cache(maxsize=1)
def reviewed_nodes():
    """The review covers native type IDs, including types Graph Code does not expose."""
    raw = REVIEW.read_bytes()
    data = json.loads(raw)
    if (data['schema'] != 1 or data['version'] != DEFAULT_VERSION or data['table_sha256'] != _digest(TABLE)
            or set(data['rows']) != {str(ident) for ident in nodes()}):
        raise ValueError('Node review differs from the bundled node table')
    data['source'] = {'path': REVIEW.relative_to(PLUGIN).as_posix(), 'sha256': sha(raw)}
    data['coverage'] = {**coverage(data), 'manual_contracts': len(node_contracts()), 'graph_code': len(library())}
    return data


def _review(ident, records):
    data = reviewed_nodes()
    row = data['rows'][str(ident)]
    result = {key: deepcopy(value) for key, value in row.items() if key != 'locations'}
    result['version'] = data['version']
    result['references'] = []
    for key, section, header, last in row.get('locations', ()):
        doc = records.get(key)
        if not doc or doc['source_version'] != data['version'] or doc['source_sha256'] != data['documents'][key]:
            return {'status': 'not_checked', 'version': data['version'], 'reasons': ['source_changed'], 'references': []}
        result['references'].append({
            'id': key, 'source_line': section, 'parameter_header_line': header, 'last_parameter_line': last,
            'source_sha256': doc['source_sha256'], 'official_url': doc['official_url'],
        })
    return result


def reviewed_ports(ident, records):
    """Only exact, unambiguous value port matches get machine-comparable evidence."""
    review = _review(ident, records)
    result = {'port_review': review}
    if review['status'] == 'matched':
        node = nodes()[ident]
        first = review['references'][0]
        doc = records[first['id']]
        result['port_evidence'] = {
            **{key: doc[key] for key in ('id', 'path', 'sha256', 'source_kind', 'official_url',
                                         'requested_version', 'source_version', 'source_sha256', 'inherited')},
            'source_section': node['zh'], 'source_line': first['source_line'],
            'scope': 'documented_value_ports', 'contract': dict(reviewed_nodes()['source']),
            **{key: [{'name': node[side][i][0], 'type': type_text(node[side][i][1])} for i in visible(node, side)]
               for side, key in (('in', 'documented_inputs'), ('out', 'documented_outputs'))},
        }
    return result


@lru_cache(maxsize=1)
def graph_calls():
    return {(row['scope'], row['call']): row['id'] for row in library()}


def graph_reviews(calls, inputs):
    """Record static matches without promoting ambiguous or partial declarations to hard errors."""
    from platform_profiles import CATALOGUE, documents

    if not calls:
        return {}
    records = documents(DEFAULT_VERSION)
    data = reviewed_nodes()
    if inputs is not None:
        inputs.bind(TABLE, data['table_sha256'], 'graph_node_contract')
        inputs.bind(REVIEW, data['source']['sha256'], 'graph_node_contract')
        inputs.bind(CATALOGUE, next(iter(records.values()))['sha256'], 'graph_node_contract')
    return {key: reviewed_ports(ident, records) for key, ident in calls.items()}


def _table_only(query, scope, limit, records):
    """Exact lookup outside Graph Code. Do not advertise a callable signature for these entries."""
    value = normalize('NFKC', query).strip().casefold()
    if not value:
        return []
    listed = set(graph_calls().values())
    found = []
    for ident, row in nodes().items():
        if ident in listed or scope not in ('all', row['side']):
            continue
        if value not in (str(ident), normalize('NFKC', row['zh']).casefold()):
            continue
        found.append({'scope': row['side'], 'name': row['zh'], 'type_id': ident, 'graph_code': False,
                      'source': {'source_kind': 'node_table', 'path': TABLE.relative_to(PLUGIN).as_posix(),
                                 'sha256': _digest(TABLE), 'line': table_line(ident), 'game': table()['game']},
                      'editor': 'not_checked', 'host': 'not_checked', **reviewed_ports(ident, records)})
    return found[:limit]


def signature(spec):
    """How Graph Code calls a node: every port by keyword, with the value an omitted one takes."""
    defaults = spec.get('input_defaults', {})
    ports = [name for name, kind in spec['inputs'] if kind != '流程']
    return ', '.join(['game', *(
        f'*{name}' if '~' in name else identifier(name) + (f'={defaults[name]!r}' if name in defaults else '') for name in ports)])


@lru_cache(maxsize=2)
def _node_index(scope):
    """Every node of one scope, indexed once per process."""
    records = []
    fields = ('name', 'category', 'inputs', 'outputs', 'description', 'input_defaults', 'input_enum_options', 'output_enum_options')
    path = TABLE.relative_to(PLUGIN).as_posix()
    for row in library():
        if row['scope'] != scope:
            continue
        call = row['call']
        contract = node_contracts().get((scope, call))
        meta = {**row, 'description': contract['usage']} if contract else row
        table_row = nodes()[row['id']]
        entry = {
            'scope': scope, 'call': call, 'signature': signature(row), 'type_id': row['id'],
            'graphs': [GRAPH_KINDS[kind] for kind in table_row['graphs'] if kind in GRAPH_KINDS],
            **{key: meta[key] for key in fields if key in meta},
            **({'aliases': row['other_names']} if row['other_names'] else {}),
            'implementation': path, 'implementation_line': table_line(row['id']),
        }
        text = normalize('NFKC', json.dumps(entry, ensure_ascii=False)).casefold()
        names = tuple(normalize('NFKC', name).casefold() for name in (row['name'], call))
        labels = (*names, *(normalize('NFKC', alias).casefold() for alias in row['other_names']))
        embedded = [label for label in labels if len(label) >= 2 and re.search(r'[\u3400-\u9fff]', label)]
        records.append((entry, _digest(TABLE), text, names, labels, embedded))
    return records


@lru_cache(maxsize=None)
def _digest(path):
    return sha(path.read_bytes())


def _matches(query, scope):
    normalized = normalize('NFKC', query).casefold().strip()
    terms = normalized.split()
    direct, embedded = [], []
    for folder in ('client', 'server') if scope == 'all' else (scope,):
        for entry, digest, text, names, labels, chinese_labels in _node_index(folder):
            if all(term in text for term in terms):
                if normalized in names or normalized == str(entry['type_id']):
                    rank = 0
                elif normalized and any(label.startswith(normalized) for label in labels):
                    rank = 1
                else:
                    rank = 2
                direct.append((rank, entry, digest))
            else:
                matched = max((name for name in chinese_labels if name in normalized), key=len, default=None)
                if matched:
                    embedded.append((-len(matched), {**entry, 'matched_name': matched}, digest))
    return sorted(direct or embedded, key=lambda row: row[0])


def catalog(query='', scope='all', limit=20, *, version=None):
    from platform_profiles import documents

    if not isinstance(query, str) or scope not in ('all', 'client', 'server') or type(limit) is not int or not 1 <= limit <= 100:
        raise ValueError('Node query requires a string, all/client/server scope and a limit from 1 to 100')
    target = DEFAULT_VERSION if version is None else version
    records = documents(target)
    matches = _matches(query, scope)
    nodes = []
    for _, entry, digest in matches[:limit]:
        node = deepcopy(entry)
        node.update(source={'source_kind': 'node_table', 'path': node['implementation'], 'game': table()['game'],
                            'line': node['implementation_line'], 'sha256': digest},
                    platform_version=None, platform_applicability='not_checked', editor='not_checked', host='not_checked')
        key = node['scope'], node['call']
        if target == DEFAULT_VERSION:
            node.update(reviewed_ports(node['type_id'], records))
        if key in node_contracts():
            node['port_evidence'] = _port_evidence(node_contracts()[key], records)
        nodes.append(node)
    result = {'requested_version': target, 'matches': len(matches), 'nodes': nodes}
    if target == DEFAULT_VERSION:
        result['coverage'] = deepcopy(reviewed_nodes()['coverage'])
        result['review_source'] = dict(reviewed_nodes()['source'])
        other = _table_only(query, scope, limit, records)
        if other:
            result['table_only_nodes'] = other
            result['hint'] = 'table_only_nodes 只列节点表中的记录，不能按 Graph Code 函数调用。'
    if not nodes and 'hint' not in result:
        result['hint'] = '可换用节点名称中的短词或别名，也可用 scope=all 同时查客户端和服务端。'
    return result
