"""Advisory cross-reference checks and editor-limit headroom for native files.

The finding types follow miliastra-search (klee-windtrace, 0BSD,
https://github.com/klee-windtrace/miliastra-search). The active platform profile
supplies the documented editor limits. Advisories never change the audit status: a
file can be valid and still send a signal that nothing in it listens to.
"""

from typing import Any

from miliastra.native.core import constant, definition_id, get, ref, slot
from check_resource_sources import EDITOR_LIMITS, LIMIT_ROWS
from level_inventory import fields, vals
from platform_profiles import selection
from platform_version import DEFAULT_VERSION


def editor_limits():
    """Only use limits from the current guide, never an unreviewed parent profile."""
    index, _, documents, _ = selection(DEFAULT_VERSION)
    document = documents[EDITOR_LIMITS]
    if document['source_version'] != DEFAULT_VERSION:
        raise ValueError('Editor limits require a guide for the requested platform version')
    lines = {key: number for key, (number, _) in LIMIT_ROWS.items()}
    limits = index['profiles'][DEFAULT_VERSION]['limits']
    evidence = {key: document[key] for key in ('id', 'title', 'official_url', 'source_version',
                                               'source_sha256', 'mirror_url', 'commit')}
    evidence.update(source_lines=lines, graph_node_count_basis='expanded_call_estimate',
                    composite_node_count_basis='direct_nodes')
    return {'game_version': DEFAULT_VERSION, **{k: limits[k] for k in lines}}, evidence


LIMITS, LIMIT_EVIDENCE = editor_limits()
SEND, LISTEN = 'send', 'listen'
# A field-9 signal is sent to a client script. Looking for a server listener
# for it would mark valid HUD updates as unused or broken.
SCRIPT_SEND = 'send_to_script'
REGISTRY_ROLES = {1: SEND, 2: LISTEN, 7: SEND, 9: SCRIPT_SEND}
GENERIC_ROLES = {300000: SEND, 300001: LISTEN}
LARGEST_GRAPHS = 5


def composite_target(n, definitions, composite_ids):
    """The composite graph a node calls, or None."""
    definition = definitions.get(definition_id(n, definitions))
    if definition is None:
        return None
    target = get(get(definition, 4, default=b''), 4)
    gid = ref(target) if target else None
    return gid if gid in composite_ids else None


def signal_roles(m):
    """Map declaration IDs to (signal name, send/listen) from the GIL registry."""
    roles = {}
    missing_client_locator = False
    for row in m['signals']:
        name = get(row, 3, default=b'').decode('utf-8')
        for key, role in REGISTRY_ROLES.items():
            locator = get(row, key)
            if locator:
                roles[ref(locator)] = (name, role)
            elif key == 7:
                missing_client_locator = True
    if missing_client_locator:
        from miliastra.native.signals import declarations, legacy_client_senders

        records = declarations(m)
        for ident in legacy_client_senders(m, records):
            roles[ident] = (records[ident]['name'], SEND)
    return roles


def selector_name(n):
    """The constant name on an unresolved generic signal node, if it has one."""

    meta = next((p for p in vals(fields(n), 4) if slot(p) == (5, 0)), None)
    value = get(meta, 3) if meta is not None else None
    if value is None or vals(fields(meta), 5):
        return None
    try:
        name = constant(value)
    except ValueError:
        return None
    return name if isinstance(name, str) else None


def collect(m, *, include_generic=False) -> dict[str, Any]:
    """Read the facts the advisory rules need from a (resolved) native model."""
    from miliastra.native.graph_variables import read, accesses

    definitions = m['definitions']
    composite_ids = {g['id'] for g in m['composite_graphs']}
    roles = signal_roles(m) if m['format'] == 'gil' else {}
    graphs = []
    signal_uses = []
    for g in m['graphs'] + m['composite_graphs']:
        calls, call_sites = [], []
        for ident, n in g['nodes'].items():
            target = composite_target(n, definitions, composite_ids)
            if target is not None:
                calls.append(target)
                call_sites.append((ident, target))
            if not roles and not include_generic:
                continue
            use = roles.get(definition_id(n, definitions))
            if use is None:
                role = GENERIC_ROLES.get(ref(get(n, 2, default=b'')))
                name = selector_name(n) if role else None
                use = (name, role) if name else None
            if use is not None:
                signal_uses.append(
                    {'signal': use[0], 'role': use[1], 'graph_kind': g['kind'],
                     'graph': g['id'], 'node': ident}
                )
        graphs.append(
            {'kind': g['kind'], 'id': g['id'], 'name': g['name'],
             'nodes': len(g['nodes']), 'calls': calls, 'call_sites': call_sites}
        )
    declarations = [
        {k: r[k] for k in ('graph_kind', 'graph', 'name')} for r in read(m)
    ]
    variable_accesses = [
        {k: a[k] for k in ('graph_kind', 'graph', 'node', 'operation', 'name', 'name_kind', 'resolution')}
        for a in accesses(m, type_at=lambda *args: None)
    ]
    signals = [get(row, 3, default=b'').decode('utf-8') for row in m['signals']]
    return {
        'format': m['format'],
        'graphs': graphs,
        'signals': signals if m['format'] == 'gil' else None,
        'signal_uses': signal_uses,
        'graph_variables': declarations,
        'graph_variable_accesses': variable_accesses,
    }


def signal_paths(facts, signal=None, *, limit=1000):
    """List concrete call sites. Distinguish roots and composites even when IDs coincide."""
    from collections import defaultdict

    groups = {(g['kind'], g['id']): g for g in facts['graphs']}
    uses, parents = defaultdict(list), defaultdict(list)
    for use in facts['signal_uses']:
        if signal is None or use['signal'] == signal:
            uses[use['graph_kind'], use['graph']].append(use)
    for key, graph in groups.items():
        for node, target in graph['call_sites']:
            parents['composite', target].append((key, node))

    paths, cycles = [], []
    budget = 50000
    for key, items in uses.items():
        pending = [(key, (), frozenset())]
        while pending:
            budget -= 1
            if budget < 0 or len(paths) >= limit or len(cycles) >= limit:
                return dict(paths=paths, cycles=cycles, truncated=True)
            current, chain, seen = pending.pop()
            if current in seen:
                cycles.append(list(chain))
                continue
            if len(chain) >= 256:
                return dict(paths=paths, cycles=cycles, truncated=True)
            if current[0] == 'ordinary' or not parents[current]:
                for use in items:
                    if len(paths) >= limit:
                        return dict(paths=paths, cycles=cycles, truncated=True)
                    paths.append(dict(signal=use['signal'], role=use['role'], root=current[1],
                                      ordinary_root=current[0] == 'ordinary', calls=list(chain),
                                      graph=key[1], graph_kind=key[0], node=use['node']))
                continue
            for caller, node in reversed(parents[current]):
                if len(pending) >= 10000:
                    return dict(paths=paths, cycles=cycles, truncated=True)
                frame = dict(graph=caller[1], kind=caller[0], name=groups[caller]['name'],
                             node=node, composite=current[1])
                pending.append((caller, (frame, *chain), seen | {current}))
    return dict(paths=paths, cycles=cycles, truncated=False)


def reachable(starts, edges, seen):
    pending = list(starts)
    while pending:
        ident = pending.pop()
        if ident not in seen:
            seen.add(ident)
            yield ident
            pending.extend(edges[ident])


def call_graph(graphs):
    """Compute strongly connected components and sizes without using the Python call stack."""
    composites = {g['id']: g for g in graphs if g['kind'] == 'composite'}
    calls = {i: g['calls'] for i, g in composites.items()}
    callers = {i: [] for i in calls}
    for i, targets in calls.items():
        for target in targets:
            callers[target].append(i)

    # Kosaraju's first pass gives a callee-first order outside cycles.
    finished = []
    seen = set()
    for start in calls:
        if start in seen:
            continue
        seen.add(start)
        stack = [(start, iter(calls[start]))]
        while stack:
            ident, children = stack[-1]
            for child in children:
                if child not in seen:
                    seen.add(child)
                    stack.append((child, iter(calls[child])))
                    break
            else:
                stack.pop()
                finished.append(ident)

    # Reverse edges separate actual cycle members from callers that depend on a cycle.
    seen.clear()
    on_cycle = set()
    for ident in reversed(finished):
        if ident not in seen:
            component = list(reachable([ident], callers, seen))
            if len(component) > 1 or ident in calls[ident]:
                on_cycle.update(component)

    sizes = {}

    def effective(g):
        total = g['nodes']
        for child in g['calls']:  # Each invocation contributes, including repeated calls.
            if sizes[child] is None:
                return None
            total += sizes[child]
        return total

    for ident in finished:
        sizes[ident] = None if ident in on_cycle else effective(composites[ident])
    ordinary = {g['id']: effective(g) for g in graphs if g['kind'] == 'ordinary'}
    return ordinary, on_cycle, calls


def where(item):
    return {k: item[k] for k in ('graph_kind', 'graph', 'node')}


def findings(facts) -> dict[str, Any]:
    """Advisories and limit headroom from collected facts. Pure, for tests."""
    advisories = []
    graphs = facts['graphs']
    sizes, on_cycle, calls = call_graph(graphs)
    full_level = facts['format'] == 'gil'

    # Graph variables: ordinary graphs only. A composite body's accesses count
    # as uses for every graph that calls it, so they never raise findings alone.
    access_by_graph = {}
    for a in facts['graph_variable_accesses']:
        access_by_graph.setdefault((a['graph_kind'], a['graph']), []).append(a)
    declared = {}
    for d in facts['graph_variables']:
        declared.setdefault((d['graph_kind'], d['graph']), set()).add(d['name'])
    for g in graphs:
        if g['kind'] != 'ordinary':
            continue
        key = (g['kind'], g['id'])
        own = access_by_graph.get(key, [])
        shared = []
        if key in declared:
            for c in reachable(g['calls'], calls, set()):
                shared.extend(access_by_graph.get(('composite', c), []))
        used = {a['name'] for a in own + shared if a['name_kind'] == 'literal'}
        dynamic = any(a['name_kind'] == 'dynamic' for a in own + shared)
        for name in sorted(declared.get(key, set()) - used):
            item = {'level': 'info', 'type': 'declared-but-unused', 'graph_kind': g['kind'],
                    'graph': g['id'], 'graph_variable': name}
            if dynamic:
                item['note'] = 'graph has dynamic-name accesses; the variable may still be used'
            advisories.append(item)
        undeclared = {}
        for a in own:
            if a['name_kind'] == 'literal' and a['resolution'] in ('undeclared_write', 'default_if_absent'):
                undeclared.setdefault(a['name'], []).append(where(a))
        for name, nodes in sorted(undeclared.items()):
            advisories.append({'level': 'warn', 'type': 'used-but-undeclared', 'graph_kind': g['kind'],
                               'graph': g['id'], 'graph_variable': name, 'nodes': nodes})

    # Signals and composite callers need the whole level; a GIA is one package.
    if full_level:
        uses = {}
        for u in facts['signal_uses']:
            uses.setdefault(u['signal'], {SEND: [], LISTEN: [], SCRIPT_SEND: []})[u['role']].append(where(u))
        for name in sorted(set(facts['signals']) | set(uses)):
            sent, heard = (uses.get(name, {}).get(r, []) for r in (SEND, LISTEN))
            if sent and not heard:
                advisories.append({'level': 'warn', 'type': 'signal-sent-never-listened',
                                   'signal': name, 'senders': sent})
            elif heard and not sent:
                advisories.append({'level': 'info', 'type': 'signal-listened-never-sent',
                                   'signal': name, 'listeners': heard})
            elif not sent and not heard and not uses.get(name, {}).get(SCRIPT_SEND):
                advisories.append({'level': 'info', 'type': 'signal-never-used', 'signal': name})
        called = {c for g in graphs for c in g['calls']}
        for g in graphs:
            if g['kind'] == 'composite' and g['id'] not in called:
                advisories.append({'level': 'info', 'type': 'composite-never-called',
                                   'graph_kind': g['kind'], 'graph': g['id'], 'name': g['name']})
    if on_cycle:
        advisories.append({'level': 'warn', 'type': 'composite-circular-call',
                           'composites': sorted(on_cycle),
                           'note': 'effective node counts are undetermined for graphs that reach a cycle'})

    counted = []
    undetermined = []
    for g in graphs:
        if g['kind'] == 'composite' and g['nodes'] > LIMITS['composite_nodes']:
            advisories.append({'level': 'warn', 'type': 'composite-node-count-exceeded',
                               'graph_kind': g['kind'], 'graph': g['id'], 'name': g['name'],
                               'own_nodes': g['nodes'], 'max': LIMITS['composite_nodes']})
        if g['kind'] != 'ordinary':
            continue
        size = sizes[g['id']]
        row = {'graph': g['id'], 'name': g['name'], 'own_nodes': g['nodes'], 'effective_nodes': size}
        if size is None:
            undetermined.append({**row, 'reason': 'composite-circular-call'})
            continue
        counted.append(row)
        if size > LIMITS['graph_nodes']:
            advisories.append({'level': 'warn', 'type': 'graph-node-count-exceeded',
                               'graph_kind': g['kind'], 'graph': g['id'], 'name': g['name'],
                               'effective_nodes': size, 'max': LIMITS['graph_nodes']})
    counted.sort(key=lambda row: (-row['effective_nodes'], row['graph']))
    limits = {
        'game_version': LIMITS['game_version'],
        'graph_nodes': {
            'max': LIMITS['graph_nodes'],
            'composite_max': LIMITS['composite_nodes'],
            'largest': counted[:LARGEST_GRAPHS],
        },
    }
    if undetermined:
        limits['graph_nodes']['undetermined'] = sorted(undetermined, key=lambda row: row['graph'])
    if full_level:
        used = {'signals': len(set(facts['signals'])),
                'composites': sum(1 for g in graphs if g['kind'] == 'composite')}
        for kind, count in used.items():
            limits[kind] = {'used': count, 'max': LIMITS[kind]}
            if count > LIMITS[kind]:
                advisories.append({'level': 'warn', 'type': kind[:-1] + '-count-exceeded',
                                   'used': count, 'max': LIMITS[kind]})
    order = {'warn': 0, 'info': 1}
    from preflight_advice import limit_advice
    for warning in advisories:
        limit_advice(warning)
    advisories.sort(key=lambda a: order[a['level']])
    return {'advisories': advisories, 'limits': limits, 'limit_evidence': LIMIT_EVIDENCE}


def advise(m) -> dict[str, Any]:
    """Advisories for a model that audit_model has already resolved."""
    return findings(collect(m))
