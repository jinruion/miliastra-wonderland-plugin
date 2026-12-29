"""Bindings for the structure-dependent notification and mirrored-save nodes.

The 7.3 editor sample proves the mirror event encoding. Notification variants are
copied only from matching, internally consistent records in the user's own file.
"""
from level_inventory import fields, vals
from miliastra.native.core import get, ref, slot, structure_ids
from miliastra.native.graph_ir import (SERVER, SERVER_NAMES, SHELL, Link, Node, base, declared_type, decode_node,
                                      generic_types, server_pins, struct_of)
from miliastra.native.graph_registration import registration
from node_table import (PAYLOAD_PORTS, RECEIVE_MIRROR, RECEIVE_NOTIFICATION, SEND_NOTIFICATION,
                        SERVER_TYPES, fill, nodes, plain)

NOTIFICATIONS = {SEND_NOTIFICATION, RECEIVE_NOTIFICATION}
# mhb4giryqciu supports the basic scalar types and their lists, except entities and credentials.
MEMBERS = {2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 15, 17, 20, 21, 22, 23, 24}


def payload(contents, ident, types):
    """Check the actual declaration, not just the 'Struct' type tag."""
    token = types.get('V' if ident == RECEIVE_MIRROR else 'T', '')
    sid = struct_of(token)
    if not sid or token != f'Struct#{sid}':
        raise ValueError('请选择已声明的具体结构体。')
    bodies = [get(s, 1, default=b'') for s in contents['structs']]
    matches = [body for body in bodies if get(body, 1, 0) == sid]
    if len(matches) != 1:
        raise ValueError(f'找不到唯一的结构体 {sid}。')
    body = matches[0]
    if ident == RECEIVE_MIRROR:
        if types.get('K') != 'Cred' or get(body, 2, 0) != 3:
            raise ValueError('镜像存档字典须以玩家凭证为键、镜像存档结构体为值。')
        if contents['format'] == 'gil':
            enabled = [get(t, 2, default=b'') for t in contents.get('mirror_templates', ())
                       if get(t, 1, 0) == 1]
            if len(enabled) != 1 or get(enabled[0], 1, 0) != 1 or get(enabled[0], 2, 0) != sid:
                raise ValueError('请选择本关唯一启用的镜像存档模板对应的结构体。')
    else:
        if get(body, 2, 0, 0):
            raise ValueError('玩家通知只能选择普通结构体。')
        for member in vals(fields(body), 3):
            if get(get(member, 1, default=b''), 1, 0) not in MEMBERS:
                raise ValueError('通知结构体包含不支持的成员类型，请检查实体、凭证、结构体和字典。')
    return sid


def _check_ports(record, row, types):
    """Every stored flow and data slot must agree with this version's node table."""
    ports = fields(get(record, 3, default=b''))
    for kind, side in enumerate(('flow_in', 'flow_out', 'in', 'out'), 1):
        expected = row.get(side, ())
        seen = set()
        for descriptor in vals(ports, 99 + kind):
            position = get(descriptor, 3, default=b'')
            index = get(position, 2, 0, 0)
            if get(position, 1, 0) != kind or index >= len(expected) or index in seen:
                raise ValueError('通知节点注册槽位无效或重复。')
            seen.add(index)
            if kind > 2:
                token = fill(expected[index][1], types)
                datatype = get(descriptor, 4, default=b'')
                if (declared_type(descriptor, SERVER_NAMES) != token or
                        get(datatype, 4, 0) != SERVER_TYPES[plain(base(token))]):
                    raise ValueError(f'通知节点「{expected[index][0]}」注册类型不一致。')
        if len(seen) != len(expected):
            raise ValueError('通知节点注册端口不完整。')


def _observation(contents, graph, raw, ident):
    """Read the node, the exact graph registration and the payload's stored type independently."""
    row, port = nodes()[ident], PAYLOAD_PORTS[ident]
    keys = vals(fields(raw), 10)
    locator = get(raw, 2, default=b'')
    if (len(keys) != 1 or get(keys[0], 1) != locator or
            tuple(get(locator, k, 0) for k in (1, 2, 3)) != (10001, SERVER, SHELL)):
        raise ValueError('结构体注册键与服务端节点不一致。')
    key = keys[0]
    records = [r for r in vals(fields(graph['raw']), 7) if get(r, 1) == key]
    if len(records) != 1:
        raise ValueError('缺少唯一的图内结构体注册记录。')
    record = records[0]
    pins = [p for p in vals(fields(raw), 4) if slot(p) == port]
    if len(pins) != 1:
        raise ValueError('结构体端口缺失或重复。')
    pin = pins[0]
    types = generic_types(row, {port: pin}, False)
    sid = payload(contents, ident, types)
    if ident == RECEIVE_MIRROR:
        expected = dict(server_pins(Node(1, row, SERVER, types), {}))[port]
        if (get(raw, 3) is not None or registration(row, types) != record or
                get(pin, 3) != get(expected, 3) or get(pin, 4, 0) != 27):
            raise ValueError('镜像存档字典端口与 7.3 注册记录不一致。')
        return sid, None
    # Do not derive the registration family, variant index, or picker from a different node.
    _check_ports(record, row, types)
    if (get(key, 3, 0) != 1 or get(key, 101) is not None or get(get(key, 100, default=b''), 1, 0) != sid
            or not get(get(record, 2, default=b''), 1, 0)
            or structure_ids(raw, *port, contents['definitions']) != {sid}):
        raise ValueError('通知结构体与端口注册不一致。')
    return sid, {
        'graph_id': graph['id'], 'node_id': get(raw, 1, 0), 'key': key, 'registration': record,
        'locators': b''.join(part for k, _, _, part in fields(raw) if k in (2, 3)),
        'binding': b''.join(part for k, _, _, part in fields(pin) if k != 5),
    }


def witnesses(contents):
    """One unambiguous notification binding per (node type, ordinary structure) in this file."""
    result, conflicts = {}, set()
    for graph in contents['graphs'] + contents['composite_graphs']:
        for raw in graph['nodes'].values():
            ident = ref(get(raw, 2, default=b''))
            if ident not in NOTIFICATIONS:
                continue
            try:
                sid, row = _observation(contents, graph, raw, ident)
            except ValueError:
                continue
            key = (ident, sid)
            old = result.setdefault(key, row)
            if any(old[k] != row[k] for k in ('registration', 'locators', 'binding')):
                conflicts.add(key)
    return {key: row for key, row in result.items() if key not in conflicts}


def bind(contents, graph, changed):
    """Bind only new or modified nodes. An unrelated edit keeps the original bytes."""
    available = None
    for number in changed:
        node = graph[number]
        ident = node.row['id']
        if ident not in PAYLOAD_PORTS:
            continue
        sid = payload(contents, ident, node.types)
        if ident == RECEIVE_MIRROR:
            continue
        if available is None:
            available = witnesses(contents)
        sample = available.get((ident, sid))
        if not sample:
            raise ValueError(f'「{node.row["zh"]}」缺少唯一可核对的注册样本。请在本关编辑器中先放置同类节点，'
                             f'选中普通结构体 {sid} 并保存。')
        if ident == SEND_NOTIFICATION:
            if not all(isinstance(node.inputs.get(i), Link) for i in (0, 1, 2)) or 4 not in node.inputs:
                raise ValueError('发送通知需要连接目标玩家凭证、发送者玩家实体和通知内容，并指定玩家通知配置ID。')
            data = node.inputs[2]
            if graph[data.node].pin_type('out', data.output) != f'Struct#{sid}':
                raise ValueError('通知内容连线的结构体与所选结构体不一致。')
        node.row = {**node.row, 'witness': sample}


def audit_bindings(contents, graph, issues, unknown, references=None):
    from miliastra.native.structures import record_reference
    mirrors = {}
    for number, raw in graph['nodes'].items():
        ident = ref(get(raw, 2, default=b''))
        if ident not in PAYLOAD_PORTS:
            continue
        context = {'graph': graph['id'], 'graph_kind': graph['kind'], 'node': number}
        try:
            sid, _ = _observation(contents, graph, raw, ident)
        except ValueError as error:
            issues.append({**context, 'error': 'invalid dynamic payload binding', 'detail': str(error)})
        else:
            record_reference(references, context, sid, 'dynamic_payload')
            if ident == RECEIVE_MIRROR:
                mirrors[number] = f'D<Cred,Struct#{sid}>'
    if not mirrors:
        return
    # Type 27 alone loses both the key type and the structure number.
    for number, raw in graph['nodes'].items():
        for pin in vals(fields(raw), 4):
            kind, index = slot(pin)
            if kind != 3:
                continue
            for link in vals(fields(pin), 5):
                source = get(link, 1, 0)
                target = get(link, 2, default=b'')
                if source not in mirrors or (get(target, 1, 0), get(target, 2, 0)) != PAYLOAD_PORTS[RECEIVE_MIRROR]:
                    continue
                location = {'graph': graph['id'], 'node': number, 'input': index, 'source': source}
                try:
                    found = decode_node(raw, contents['definitions'], {}).pin_type('in', index)
                except ValueError:
                    found = None
                if found in (None, 'D'):
                    unknown.append({**location, 'error': 'mirror dictionary input type unresolved'})
                elif found != mirrors[source]:
                    issues.append({**location, 'error': 'mirror dictionary type mismatch',
                                   'expected': mirrors[source], 'actual': found})
