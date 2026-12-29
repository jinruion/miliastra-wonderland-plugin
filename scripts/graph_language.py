"""The names, types and fill-in values Graph Code uses for the nodes of the table."""
from functools import lru_cache
import re

from node_table import PAYLOAD_PORTS, RECEIVE_MIRROR, SEND_NOTIFICATION, TABLE, enum_values, nodes, options

TYPES = {
    'Ety': '实体', 'Gid': 'GUID', 'Int': '整数', 'Bol': '布尔值', 'Flt': '浮点数', 'Str': '字符串', 'Vec': '三维向量',
    'Fct': '阵营', 'Cfg': '配置ID', 'Pfb': '元件ID', 'Struct': '结构体', 'Cred': '玩家凭证', 'Loc': '局部变量',
    'Snapshot': '自定义变量快照', 'Enum': '枚举',
}
CATEGORIES = {'Execution': '执行节点', 'Query': '查询节点', 'Arithmetic': '运算节点', 'Trigger': '事件节点', 'Control': '流程控制节点'}
# Identical spellings in separate creation palettes can have different IDs and ports.
LISTED = {'server': {'server'}, 'client': {'filter', 'skill', 'control_skill',
                                           'creation_decision', 'creation_skill', 'creation_status'}}
RETURNS = {200000, 200122}      # Graph Code writes these as `return`.
# These IDs select a palette entry. The graph stores its project declaration instead.
DECLARED = {
    **dict.fromkeys((200124, 300000, 300001, 300005), '信号名'),
    **dict.fromkeys((200160, 200161, 200236, 200237, 300002, 300003, 300004), '结构体名'),
}
DECLARED_OUTPUTS = {200161, 200237, 300001, 300003}


def query_only_reason(row):
    if not row.get('graphs'):
        return '原生表未标明适用图类型。需要可用图类型及对应编辑器样本，不能按客户端或服务端推定。'
    if row['id'] == 833:
        return '消息队列要求整份结构体。缺少原生类型绑定，需包含图文组模板及已连接数据端口的编辑器另存样本。'
    return None


def identifier(text):
    """The spelling Graph Code uses: 激活/关闭寻路阻挡 -> 激活关闭寻路阻挡, 三维向量：上方 -> 三维向量_上方"""
    text = re.sub(r'\W+', '_', text.replace('/', '')).strip('_')
    return '_' + text if text[:1].isdigit() else text


def port_identifier(text):
    return identifier(text.replace('/', '_'))


def type_text(token):
    """'L<Int>' -> 整数列表, 'D<Cred,Str>' -> 玩家凭证-字符串字典"""
    if token.startswith('E<'):
        return '枚举'
    if token.startswith('R<'):
        return '泛型'
    if token.startswith('L<'):
        return type_text(token[2:-1]) + '列表'
    if token.startswith('D<'):
        if 'R<' in token:
            return '泛型字典'
        key, value = token[2:-1].split(',', 1)
        return f'{type_text(key)}-{type_text(value)}字典'
    return TYPES.get(token, '结构体')


def visible(row, side='in'):
    return [index for index, pin in enumerate(row.get(side, ())) if not options(pin).get('hidden')]


def assembly(row):
    """Whether a node puts a list or dictionary together from numbered inputs, which its first, hidden one counts."""
    first = next(iter(row.get('in', ())), None)
    return bool(first) and first[0].casefold() == 'count' and bool(options(first).get('hidden'))


def port_names(row, side):
    """Position -> name of each data port that Graph Code shows."""
    own = row.get('code', {}).get('names', {}) if side == 'in' else {}
    plain_numbers = side == 'in' and assembly(row)
    return {index: own.get(str(index)) or (row[side][index][0] if plain_numbers else port_identifier(row[side][index][0])) or f'端口{index}'
            for index in visible(row, side)}


def flow_names(row, side):
    return [name[0] or ('流程入' if side == 'in' else '流程出') for name in row.get('flow_' + side, ())]


def default_text(token, value):
    if token.startswith('E<'):
        return enum_values(token).get(str(value))
    return tuple(map(float, value)) if token == 'Vec' else value


def fill_ins(row):
    """Port name -> the value a new node takes when the code leaves the port out. None leaves it empty, as the editor may."""
    result = {}
    for index, name in port_names(row, 'in').items():
        token, marks = row['in'][index][1], options(row['in'][index])
        if 'default' in marks:
            result[name] = default_text(token, marks['default'])
    own = row.get('code', {}).get('defaults', {})
    return {**result, **{name: tuple(value) if isinstance(value, list) and len(value) == 3 else value for name, value in own.items()}}


def accepted(row, token):
    """The types a generic port takes."""
    result = []
    for name in re.findall(r'R<(\w)>', token):
        for choice in row.get('choices', {}).get(name, ()):
            if not choice.startswith('E<'):
                text = '字典' if choice == 'D' else type_text(choice)
                result.append(text + '列表' if token.startswith('L<') else text)
    return list(dict.fromkeys(result))


def ports(row, side):
    """What a lookup says about one side of a node: (name, type) with the flows first, and what enum and generic ports take."""
    names, listed, enums, types = port_names(row, side), [], {}, {}
    if assembly(row) and side == 'in':
        groups = {}
        for index, name in names.items():
            groups.setdefault(re.sub(r'\d+$', '', name), []).append(index)
        shown = [(f'{prefix}{names[found[0]][len(prefix):]}~{names[found[-1]][len(prefix):]}', found[0]) for prefix, found in groups.items()]
    else:
        shown = [(name, index) for index, name in names.items()]
    for name, index in shown:
        token = row[side][index][1]
        if PAYLOAD_PORTS.get(row['id']) == (3 if side == 'in' else 4, index):
            token = token.replace('R<T>', 'Struct').replace('R<K>', 'Cred').replace('R<V>', 'Struct')
        choosing = token == 'R<T>' and row.get('choices', {}).get('T', [''])[0].startswith('E<')
        listed.append((name, '枚举' if choosing else type_text(token)))
        if 'E<' in token and enum_values(token[2:-1] if token.startswith('L<') else token):
            enums[name] = list(enum_values(token[2:-1] if token.startswith('L<') else token).values())
        elif 'R<' in token and not token.startswith('D<') and accepted(row, token):
            types[name] = accepted(row, token)
    flows = [name for name in flow_names(row, side) if not name.isdigit()]   # the numbered ways out of 多分支 are written as cases
    return [(name, '流程') for name in flows] + listed, enums, types


@lru_cache(maxsize=1)
def library():
    """Every node exposed as a Graph Code call."""
    result = []
    for ident, row in nodes().items():
        if not LISTED[row['side']] & set(row['graphs']) or query_only_reason(row):
            continue
        code = row.get('code', {})
        entry = {
            'id': ident, 'scope': row['side'], 'call': identifier(row['zh']), 'name': row['zh'],
            'category': CATEGORIES[row['class']], 'description': row.get('usage') or code.get('usage', ''),
            'other_names': [row['zh']] if row['zh'] != identifier(row['zh']) else [],
        }
        for side, key in (('in', 'input'), ('out', 'output')):
            entry[key + 's'], enums, types = ports(row, side)
            entry.update({f'{key}_{name}': found for name, found in (('enum_options', enums), ('types', types)) if found})
        if ident in DECLARED:
            label = DECLARED[ident]
            entry['inputs'].insert(len(flow_names(row, 'in')), (label, '字符串'))
            entry['project_binding'] = {'keyword': label, 'dynamic_ports': 'outputs' if ident in DECLARED_OUTPUTS else 'inputs'}
            note = f'通过{label}选择工程声明。实际端口以 graph_check 返回的 project_ports 为准。'
            entry['description'] = (entry['description'] + '\n' + note).strip()
        if ident in PAYLOAD_PORTS:
            if ident == RECEIVE_MIRROR:
                note = '镜像存档字典标注为“玩家凭证-结构体:名称字典”，使用当前启用的镜像存档结构体。'
            else:
                annotation = '结构体:名称' if ident == SEND_NOTIFICATION else '结构体列表:名称'
                note = f'通知内容使用“{annotation}”。生成需要当前关卡中已绑定同一普通结构体的同类节点样本。'
            entry['description'] += '\n' + note
        if fill_ins(row):
            entry['input_defaults'] = fill_ins(row)
        result.append(entry)
    return result


@lru_cache(maxsize=1)
def _table_lines():
    found = (re.match(r'\s*\{"id": ?(\d+)', line) for line in TABLE.read_text(encoding='utf-8').splitlines())
    return {int(hit[1]): number for number, hit in enumerate(found, 1) if hit}


def table_line(ident):
    return _table_lines()[ident]

