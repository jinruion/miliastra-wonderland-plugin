"""Check the bundled contracts against the selected guide. No original text is retained."""

from collections import defaultdict
from itertools import takewhile

from authoring_io import PLUGIN, read_json, sha
from graph_language import library
from knowledge import REGISTRY
from miliastra.client.api_catalogue import catalogue
from node_contracts import REGISTRY as NODE_REGISTRY
from platform_version import DEFAULT_VERSION


def _check(actual, expected, context):
    if actual != expected:
        raise ValueError(f'Contract differs from guide {DEFAULT_VERSION}: {context}')


def _lines(index, originals, ident, digest):
    text = originals[ident].strip() + '\n'
    _check(sha(text.encode()), digest, f'{ident} source SHA-256')
    _check(index['documents'][ident]['versions'][DEFAULT_VERSION]['source_sha256'], digest, f'{ident} revision')
    return ['', *text.splitlines()]  # Source locations are one-based.


def _cells(line):
    return [cell.strip().replace('`', '').replace('\\', '') for cell in line.strip('|').split('|')]


def _nodes(index, originals):
    contracts = read_json(NODE_REGISTRY)
    documents = {ident: _lines(index, originals, ident, hashes[DEFAULT_VERSION])
                 for ident, hashes in contracts['source_sha256'].items()}
    compiled = {(row['scope'], row['call']): row for row in library()}
    count = 0
    for row in contracts['nodes']:
        call = row['call']
        lines = documents[row['document_id']]
        loc = row['revisions'][DEFAULT_VERSION]
        number = loc['line']
        _check(lines[number:number + 1], [loc['section']], f'{call} section at {number}')
        ports = {'入参': [], '出参': []}
        for line in takewhile(lambda line: not line.startswith('#'), lines[number + 1:]):
            if not line.startswith('|'):
                continue
            cells = _cells(line)
            if cells[0] in ports:
                ports[cells[0]].append(cells[1:3])
        for kind, side in (('入参', 'inputs'), ('出参', 'outputs')):
            values = [[name, typ] for name, typ in compiled[row['scope'], call][side] if typ != '流程']
            _check(ports[kind], row[side], f'{call} {side}')
            _check(values, ports[kind], f'{call} compiler {side}')
            count += len(values)
    return {'nodes': len(contracts['nodes']), 'value_ports': count}


def _method(owner, signature):
    """The guide omits the receiver for methods listed under a specific control."""
    name, params = signature.removesuffix(')').split('(', 1)
    if name in ('Color', 'print', 'printerr', 'typeof'):
        name = '_G.' + name
    elif '.' not in name and ':' not in name:
        name = owner + ':' + name
    indexer = ':' if ':' in name else '.'
    return name.replace('script:', 'Script:').replace(':', '.'), indexer, params


def _api_tables(lines):
    methods, fields, callbacks, enums = {}, {}, {}, defaultdict(list)
    positions = defaultdict(dict)
    sections = {}
    section = ''
    for number, line in enumerate(lines):
        if line.startswith('## '):
            section = line[3:].strip()
        if not section or not line.startswith('|'):
            continue
        owner = section.partition('.')[2]
        cells = _cells(line)
        name = cells[0]
        if not name or name.startswith(('---', '**')) or owner == '客户端控件':
            continue
        sections[number] = section
        # Earlier guide editions placed the tween marker in the permission cell.
        if cells[2] in ('读写', '只读', '读写、Tweenable'):
            for field in name.split(', '):
                symbol = owner + '.' + field
                fields[symbol] = (cells[1], cells[2] != '只读', 'Tweenable' in cells[2] or 'Tweenable' in cells[3])
                positions['field_type_access_tweenable'][symbol] = number
        elif name.startswith('Enum.'):
            positions['enum_values'].setdefault(name, number)
            _check(number, positions['enum_values'][name] + len(enums[name]), f'{name} line sequence')
            enums[name].append(cells[1])
        elif owner == '脚本生命周期':
            symbol, params = name.removesuffix(')').split('(', 1)
            callbacks[symbol] = params
            positions['lifecycle_parameters'][symbol] = number
        elif '(' in name and name.endswith(')'):
            symbol, indexer, params = _method(owner, name)
            signature = (indexer, params, cells[1])
            # Some constructors also appear in the section for the type they return.
            _check(methods.setdefault(symbol, signature), signature, f'{symbol} repeated declaration')
            positions['declared_signature'][symbol] = number
        elif name not in ('script', 'Enum'):
            raise ValueError(f'Unrecognized client API row at line {number}')
    return methods, fields, callbacks, enums, positions, sections


def _api(index, originals):
    registry = read_json(REGISTRY)
    local = registry['sources']['client_api']
    linked = local['related_official_document']
    review = registry['reviewed_api_members']
    ident = linked['id']
    _check(linked['source_version'], DEFAULT_VERSION, 'client API version')
    _check(linked['sha256'], review['source_sha256'], 'client API reference')
    lines = _lines(index, originals, ident, linked['sha256'])
    methods, fields, callbacks, enums, positions, sections = _api_tables(lines)

    cat = catalogue(PLUGIN / local['path'])
    _check(cat['sha256'], local['sha256'], 'bundled client API SHA-256')
    _check(cat['sha256'], review['index_sha256'], 'reviewed client API SHA-256')
    _check(cat['unparsed'], [], 'unparsed declarations')
    _check(methods, {name: (row['indexer'], ', '.join(row['declared_parameters']), row['returns'])
                     for name, row in cat['methods'].items()}, 'method declarations')
    _check(fields, {owner + '.' + name: (row['type'], row['writable'], row['tweenable'])
                    for owner, group in cat['fields'].items() for name, row in group.items()}, 'field permissions')
    _check(callbacks, {name: ', '.join(row['parameters']) for name, row in cat['callbacks'].items()}, 'callbacks')
    _check(enums, cat['enums'], 'enumeration values')
    for scope, mapping in positions.items():
        _check(mapping, review[scope], f'{scope} source locations')

    usage = index['documents'][ident]['verified_api_usage'][linked['sha256']]
    locations = {name: line for mapping in positions.values() for name, line in mapping.items()}
    for name, rule in usage.items():
        number = rule['source_line']
        _check(number, locations.get(name), f'{name} usage location')
        _check(rule['section'], sections[number], f'{name} usage section')
        if 'writable' in rule:
            _check(rule['writable'], fields[name][1], f'{name} access')
    return {'methods': len(methods), 'fields': len(fields), 'callbacks': len(callbacks), 'enums': len(enums),
            'enum_values': sum(map(len, enums.values())), 'usage_rules': len(usage)}


def verify_contracts(index, originals):
    """Validate declarations and usage locations. Prose meaning still requires editorial review."""
    from prepare_node_review import REVIEW, coverage, review

    batch = review(index, originals)
    _check(batch, read_json(REVIEW), 'node review manifest')
    return {**_nodes(index, originals), **_api(index, originals), 'node_review': coverage(batch)}
