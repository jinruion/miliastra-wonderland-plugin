"""Community GIA assets: what one holds, and putting all of it into a level.

A GIA lists resources. Each has its place (a class and a number), the places it needs and a body, and the body is the very record
the GIL keeps in one of its sections: an asset exported both ways matches record for record. So putting a GIA into a level moves
every record to its section, numbers again whatever the level already uses, lists the records where the editor shows them and
registers the signals, which a GIL keeps a list of and a GIA does not.
"""
from collections import Counter, defaultdict
from dataclasses import dataclass, field

from level_authoring import integer, msg, set_section, text
from level_inventory import container, fields, iter_fields, unique, vals
from miliastra.native.core import get, model, ref
from miliastra.native.graph_ir import SEND, declaration_subject

# The field of a resource that holds its record -> (the section of the GIL, the field of its rows) and what the record is.
PLACES = {11: ((4, 1), 'element'), 12: ((5, 1), 'object'), 13: ((10, None), 'graph'), 14: ((10, 2), 'declaration'),
          15: ((15, 1), 'setting'), 16: ((7, 1), 'terrain'), 17: ((18, 1), 'camera'), 18: ((11, None), 'point'),
          19: ((9, 502), 'control'), 21: ((27, None), 'decoration'), 22: ((10, 6), 'structure'), 26: ((46, 1), 'drop'),
          27: ((33, 1), 'group'), 35: ((50, 1), 'script')}
WORDS = {'element': '元件', 'object': '物件', 'graph': '节点图', 'composite': '复合节点', 'declaration': '节点声明', 'signal': '信号',
         'setting': '设置', 'terrain': '地形', 'camera': '镜头', 'point': '预设点', 'control': '界面控件', 'decoration': '装饰物',
         'structure': '结构体', 'drop': '掉落物', 'group': '布设组', 'script': '界面脚本'}
# Where the editor lists a record (section 6: page, code), learned from the levels of the asset library and 8itlab's samples.
GRAPH_LISTS = {20000: (4, 800), 20001: (13, 2100), 20002: (14, 2200), 20003: (15, 2300), 20004: (16, 2400), 20005: (20, 4300),
               20006: (57, 6300), 20007: (58, 6600), 20008: (59, 6700), 20009: (60, 6800)}
SETTING_LISTS = {1: (11, 1900), 4: (10, 1800), 6: (12, 2800), 9: (19, 3100), 10: (19, 3100), 11: (23, 3700), 12: (22, 3800),
                 13: (27, 3900), 14: (25, 3500), 15: (26, 3600), 16: (24, 3400), 17: (28, 4000), 18: (37, 5000), 22: (34, 4700),
                 26: (56, 5400), 27: (55, 5300), 28: (61, 6900), 32: (113, 7002)}
ELEMENT_LISTS = {1000000: ((9, 1700),), 1000001: ((10, 1800),), 10003001: ((17, 2500),)}
OTHER_LISTS = {'object': ((3, 200),), 'structure': ((29, 4100),), 'script': ((69, 7900),)}
COMPOSITE_GRAPH = 21002
BLOCK = 20                     # the low bits a kind of record numbers within; the rest says which kind it is
LOWEST = 1 << 28               # numbers of records are at least this, so that every one takes five bytes


class AssetProblem(ValueError):
    pass


@dataclass
class Resource:
    kind: int                  # the asset's own word for it
    place: tuple               # (class, sub class)
    ident: int
    name: str
    body: int                  # the field that holds the record
    record: bytes
    needs: list = field(default_factory=list)

    @property
    def what(self):
        return PLACES[self.body][1] if self.body in PLACES else None


def resources(data):
    """Every resource of a GIA, the asset's own first."""
    header, root = container(data)
    if header[3] != 3:
        raise AssetProblem('这不是 GIA 资产文件')
    found = []
    for at in (1, 2):
        for unit in vals(root, at):
            rows = fields(unit)
            place = unique(rows, 1, default=b'')
            bodies = [(number, value) for number, wire, value, _ in rows if wire == 2 and number not in (1, 2, 3)]
            if len(bodies) != 1:
                raise AssetProblem('资产里有一项资源的内容读不出来')
            number, body = bodies[0]
            found.append(Resource(unique(rows, 5, 0), (get(place, 2, 0, 0), get(place, 3, 0, 0)), get(place, 4, 0, 0),
                                  unique(rows, 3, default=b'').decode('utf-8', 'replace'), number, get(body, 1, default=b''),
                                  [(get(r, 2, 0, 0), get(r, 3, 0, 0), get(r, 4, 0, 0)) for r in vals(rows, 2)]))
    return found


def summary(data):
    """What a GIA holds, counted by kind, with the names of what a creator would look for."""
    held, names = Counter(), defaultdict(list)
    for item in resources(data):
        what = item.what or 'unknown'
        if what == 'graph' and graph_kind(item.record) == COMPOSITE_GRAPH:
            what = 'composite'
        held[what] += 1
        if what in ('element', 'graph', 'composite', 'control', 'script', 'structure') and item.name:
            names[what].append(item.name)
    return {'held': dict(held), 'names': {k: v for k, v in names.items()}}


def graph_kind(record):
    return get(get(get(record, 1, default=b''), 1, default=b''), 3, 0)


# ---- numbering ----

def varint(value):
    out = bytearray()
    while True:
        low, value = value & 0x7f, value >> 7
        out.append(low | 0x80 if value else low)
        if not value:
            return bytes(out)


def renumbered(raw, numbers):
    """The record with every number in `numbers` changed, wherever it stands, in a field or in a packed list."""
    if not numbers:
        return raw
    try:
        rows = list(iter_fields(raw))
    except ValueError:
        return raw
    if any(number > 65535 for number, *_ in rows):
        return raw
    out, changed = [], False
    for number, wire, value, whole in rows:
        new = whole
        if wire == 0 and value in numbers:
            new = integer(number, numbers[value])
        elif wire == 2 and value:
            inner = renumbered(value, numbers)
            if inner is value or inner == value:
                inner = _packed(value, numbers)
            if inner != value:
                new = msg(number, inner)
        changed |= new != whole
        out.append(new)
    return b''.join(out) if changed else raw


def _packed(raw, numbers):
    """A packed list of numbers (the parts of an element, the members of a group) with the numbers changed."""
    values, pos = [], 0
    try:
        while pos < len(raw):
            value = shift = 0
            while True:
                byte = raw[pos]
                pos += 1
                value |= (byte & 0x7f) << shift
                shift += 7
                if byte < 0x80:
                    break
                if shift > 63:
                    return raw
            values.append(value)
    except IndexError:
        return raw
    if not any(value in numbers for value in values) or not all(value >= LOWEST for value in values):
        return raw
    return b''.join(varint(numbers.get(value, value)) for value in values)


def free_numbers(level, asset, wanted):
    """New numbers for the asset's numbers the level already uses, each in the block of the kind it had."""
    taken, numbers, top = set(), {}, {}
    for ident in sorted(wanted):
        if varint(ident) not in level:
            continue
        block = ident >> BLOCK << BLOCK
        low = top.get(block, ident & ((1 << BLOCK) - 1))
        while True:
            low += 1
            if low >= 1 << BLOCK:
                raise AssetProblem('关卡里这一类的编号已经用完')
            new = block | low
            if varint(new) not in level and varint(new) not in asset and new not in taken:
                break
        top[block] = low
        taken.add(new)
        numbers[ident] = new
    return numbers


# ---- signals: the list a GIL keeps ----

def signal_records(definitions):
    """The registry records of the signals among these declarations: {name: (record, [their places])}."""
    from miliastra.native.signals import declarations
    found = declarations({'definitions': definitions})
    by_role = defaultdict(dict)
    for ident, row in found.items():
        if row['role'] is not None:
            by_role[row['name']][row['role']] = ident
    records = {}
    for name, roles in by_role.items():
        if not {1, 2} <= set(roles) or set(roles) - {1, 2, 7, 8}:
            continue
        place = lambda ident: get(get(definitions[ident], 4, default=b''), 1, default=b'')
        ports = lambda ident: {get(get(port, 3, default=b''), 2, 0, 0): port for number, wire, port, _ in fields(definitions[ident])
                               if wire == 2 and number in (102, 103)}
        send = roles[1]
        given = ports(send)
        # each signal node and where its parameters start: send, listen (after the three fixed outputs), skill, script (after the player)
        others = [(ports(roles[role]), offset) for role, offset in ((2, 3), (7, 0), (8, 1)) if role in roles]
        rows = []
        for index in sorted(given):
            port = given[index]
            numbers = [get(port, 8, 0, 0)] + [get(held.get(index + offset, b''), 8, 0, 0) for held, offset in others]
            kind = get(get(port, 4, default=b''), 3, 0, 0)
            rows.append(msg(4, text(1, get(port, 1, default=b'').decode('utf-8')) + integer(2, kind) + integer(3, 1)
                            + b''.join(integer(at, value) for at, value in enumerate(numbers, 4))))
        version = get(get(definitions[send], 4, default=b''), 5, 0, 1)
        record = (msg(1, place(send)) + msg(2, place(roles[2])) + text(3, name) + b''.join(rows) + integer(6, version)
                  + (msg(7, place(roles[7])) if 7 in roles else b'') + (msg(9, place(roles[8])) if 8 in roles else b''))
        records[name] = (record, [place(roles[role]) for role in (1, 2, 7, 8) if role in roles])
    return records


# ---- putting an asset into a level ----

def put(level, asset, *, name=''):
    """The level with everything of the asset in it, and what was done: (data, report)."""
    items = resources(asset)
    if not items:
        raise AssetProblem('资产里没有内容，可能导出时没有选中东西')
    unknown = sorted({item.name or WORDS.get(item.what, str(item.kind)) for item in items if item.what is None})
    if unknown:
        raise AssetProblem('资产里有插件还不认识的内容：' + '、'.join(unknown[:8]))
    before = model(level)
    own = before['definitions']
    reused = _reused(before, items)
    numbers = free_numbers(level, asset, {item.ident for item in items} - set(reused))
    numbers.update(reused)
    moved = [(item, renumbered(item.record, numbers)) for item in items if item.ident not in reused]
    data = _place(level, moved)
    data = _list(data, moved)
    fresh = {ref(get(get(get(record, 1, default=b''), 4, default=b''), 1, default=b'')): get(record, 1, default=b'')
             for item, record in moved if item.what == 'declaration'}
    signals = {key: value for key, value in signal_records({**own, **fresh}).items()
               if key not in {get(s, 3, default=b'').decode('utf-8') for s in before['signals']}}
    if signals:
        data = _register(data, signals)
    report = _check(level, data, items, moved, numbers, reused, name)
    report['signals'] = sorted(signals)
    return data, report


def _reused(level, items):
    """Signals and structures the level has already, under the same name and with the same shape: asset number -> level number."""
    from miliastra.native.signals import declarations
    mapping = {}
    have = declarations(level)
    asset_rows = {item.ident: get(item.record, 1, default=b'') for item in items if item.what == 'declaration'}
    theirs = declarations({'definitions': asset_rows})
    known = defaultdict(dict)
    for ident, row in have.items():
        if row['role'] is not None:
            known[row['name']][row['role']] = ident
    shapes = lambda definitions, ident: [(get(p, 1, default=b''), get(get(p, 4, default=b''), 3, 0, 0))
                                         for number, wire, p, _ in fields(definitions[ident]) if wire == 2 and number in (102, 103)]
    clashes = []
    for ident, row in theirs.items():
        level_ident = known.get(row['name'], {}).get(row['role'])
        if row['role'] is None or level_ident is None:
            continue
        if shapes(asset_rows, ident) != shapes(level['definitions'], level_ident):
            clashes.append(row['name'])
            continue
        mapping[ident] = level_ident
    stored = {}
    for raw in level['structs']:
        body = get(raw, 1, default=b'')
        stored[get(body, 501, default=b'').decode('utf-8')] = (get(body, 1, 0), raw)
    theirs_structs = {get(get(item.record, 1, default=b''), 501, default=b'').decode('utf-8'): item for item in items if item.what == 'structure'}
    # Structures are compared by name: a member that holds another structure names it by its number, which differs between the two.
    names = sorted(set(stored) | set(theirs_structs))
    fake = {name: LOWEST + k for k, name in enumerate(names, 1)}
    ours = {ident: fake[name] for name, (ident, _) in stored.items()}
    asset_numbers = {item.ident: fake[name] for name, item in theirs_structs.items()}
    for label, item in theirs_structs.items():
        if label not in stored:
            continue
        ident, raw = stored[label]
        if _shape(raw, ours) == _shape(item.record, asset_numbers):
            mapping[item.ident] = ident
        else:
            clashes.append(label)
    if clashes:
        raise AssetProblem('关卡里已有同名但内容不同的信号或结构体：' + '、'.join(sorted(set(clashes))[:8]))
    # The nodes made for a structure the level has come along with it.
    helpers = {}
    for ident, raw in level['definitions'].items():
        kind, subject = declaration_subject(raw)
        helpers[(kind, get(get(get(raw, 4, default=b''), 1, default=b''), 2, 0), subject)] = ident
    for item in items:
        if item.what != 'declaration' or item.ident in mapping:
            continue
        raw = get(item.record, 1, default=b'')
        kind, subject = declaration_subject(raw)
        key = (kind, get(get(get(raw, 4, default=b''), 1, default=b''), 2, 0), mapping.get(subject, subject))
        if subject in mapping and key in helpers and kind != SEND:
            mapping[item.ident] = helpers[key]
    return mapping


def _members(raw):
    return [member for member in vals(fields(get(raw, 1, default=b'')), 3)]


def _shape(raw, structures):
    """The members of a structure with the structures they hold by name and every other number left out."""
    raw = renumbered(raw, structures)
    named = set(structures.values())
    return _members(renumbered(raw, {number: LOWEST for number in set(_numbers(raw)) if number not in named}))


def _place(data, moved):
    rows = defaultdict(list)
    elements = {_ident(item, record) for item, record in moved if item.what == 'element'} | _templates(data)
    for item, record in moved:
        section, at = PLACES[item.body][0]
        if item.what == 'graph':
            at = 4 if graph_kind(record) == COMPOSITE_GRAPH else 1
        elif item.what == 'decoration':
            at = 1 if _owner(record) in elements else 2
        rows[section, at].append(record)
    for (section, at), records in sorted(rows.items()):
        if section == 11:
            data = _points(data, records)
            continue
        body = unique(container(data)[1], section, default=b'')
        parts = fields(body)
        last = max((k for k, row in enumerate(parts) if row[0] == at), default=None)
        added = b''.join(msg(at, record) for record in records)
        if last is None:
            later = next((k for k, row in enumerate(parts) if row[0] > at), len(parts))
            body = b''.join(row[3] for row in parts[:later]) + added + b''.join(row[3] for row in parts[later:])
        else:
            body = b''.join(row[3] for row in parts[:last + 1]) + added + b''.join(row[3] for row in parts[last + 1:])
        data = set_section(data, section, body)
    return data


def _points(data, records):
    body = unique(container(data)[1], 11, default=b'')
    held = get(body, 5, default=b'')
    added = held + b''.join(msg(1, record) for record in records)
    parts = fields(body)
    if any(row[:2] == (5, 2) for row in parts):
        body = b''.join(msg(5, added) if row[:2] == (5, 2) else row[3] for row in parts)
    else:
        body += msg(5, added)
    return set_section(data, 11, body)


def _owner(record):
    for part in vals(fields(record), 4):
        if get(part, 1, 0) == 40:
            return get(get(part, 50, default=b''), 502, 0)
    return None


def _templates(data):
    return {get(row, 1, 0) for section in vals(container(data)[1], 4) for row in vals(fields(section), 1)}


def _list(data, moved):
    """Lists the records where the editor shows them, as the level lists its own of the same kind."""
    from miliastra.native.scene_edits import append_library_entries
    _, root = container(data)
    entries = defaultdict(list)
    own = _element_lists(root)
    for item, record in moved:
        ident = _ident(item, record)
        if item.what == 'element':
            places = own.get(get(record, 2, 0)) or ELEMENT_LISTS.get(get(record, 2, 0), ((6, 100),))
        elif item.what == 'graph':
            places = () if graph_kind(record) == COMPOSITE_GRAPH else (GRAPH_LISTS.get(get(get(get(record, 1, default=b''), 1, default=b''), 2, 0)),)
        elif item.what == 'setting':
            places = (SETTING_LISTS.get(get(record, 2, 0)),)
        else:
            places = OTHER_LISTS.get(item.what, ())
        for place in places:
            if place:
                entries[place].append(ident)
    library = unique(root, 6, default=b'')
    for (page, code), idents in sorted(entries.items()):
        library = append_library_entries(library, page, code, idents, create=True)
    return set_section(data, 6, library)


def _element_lists(root):
    """How the level lists its own elements, by the kind of element: kind -> the places of the commonest."""
    from collections import Counter as Count
    listed = defaultdict(set)
    for library in vals(root, 6):
        for tab in vals(fields(library), 1):
            folders = vals(fields(tab), 2) + vals(fields(tab), 3)
            while folders:
                folder = folders.pop()
                folders += vals(fields(folder), 4)
                for row in vals(fields(folder), 5):
                    listed[get(row, 2, 0)].add((get(tab, 1, 0), get(row, 1, 0)))
    seen = defaultdict(Count)
    for section in vals(root, 4):
        for row in vals(fields(section), 1):
            places = tuple(sorted(place for place in listed.get(get(row, 1, 0), ()) if place[1] < 200))
            if places:
                seen[get(row, 2, 0)][places] += 1
    return {kind: counts.most_common(1)[0][0] for kind, counts in seen.items()}


def _ident(item, record):
    if item.what == 'graph':
        return ref(get(get(record, 1, default=b''), 1, default=b''))
    if item.what == 'declaration':
        return ref(get(get(get(record, 1, default=b''), 4, default=b''), 1, default=b''))
    if item.what == 'structure':
        return get(get(record, 1, default=b''), 1, 0)
    if item.what == 'control':
        return get(record, 501, 0)
    return get(record, 1, 0)


def _register(data, signals):
    from miliastra.native.declarations import SECTION
    _, root = container(data)
    rows = fields(unique(root, SECTION, default=b''))
    registry = next((value for number, wire, value, _ in rows if number == 5 and wire == 2), b'')
    known = fields(registry)
    places = [place for _, listed in signals.values() for place in listed]
    registry = b''.join([*(row[3] for row in known if row[0] < 3), *(msg(2, place) for place in places),
                         *(row[3] for row in known if row[0] >= 3), *(msg(3, record) for record, _ in signals.values())])
    if any(row[:2] == (5, 2) for row in rows):
        body = b''.join(msg(5, registry) if row[:2] == (5, 2) else row[3] for row in rows)
    else:
        later = next((k for k, row in enumerate(rows) if row[0] > 5), len(rows))
        body = b''.join(row[3] for row in rows[:later]) + msg(5, registry) + b''.join(row[3] for row in rows[later:])
    return set_section(data, SECTION, body)


def _check(level, data, items, moved, numbers, reused, name):
    from miliastra.native.core import audit
    after = model(data)
    report = {'asset': name, 'added': dict(Counter(_what(item, record) for item, record in moved)),
              'renumbered': len(numbers) - len(reused), 'reused': len(reused)}
    have = {'element': _templates(data), 'graph': {g['id'] for g in after['graphs'] + after['composite_graphs']},
            'declaration': set(after['definitions'])}
    for item, record in moved:
        group = 'graph' if item.what == 'graph' else item.what
        if group in have and _ident(item, record) not in have[group]:
            raise AssetProblem(f"放进关卡后读不到{WORDS[item.what]}「{item.name}」")
    known = {item.ident for item in items}
    blocks = {ident >> BLOCK for ident in known}
    seen = {number for item in items for number in _numbers(item.record)}
    outside = sorted(number for number in seen - known - set(numbers)
                     if number >> BLOCK in blocks and varint(number) not in level)
    if outside:
        report['outside'] = len(outside)
    was, now = audit(level, strict=False), audit(data, strict=False)
    new_issues = [issue for issue in now.get('issues', []) if issue not in was.get('issues', [])]
    if new_issues:
        raise AssetProblem('放进关卡后没有通过检查：' + str(new_issues[:3]))
    return report


def _what(item, record):
    if item.what == 'graph' and graph_kind(record) == COMPOSITE_GRAPH:
        return 'composite'
    return item.what


def _numbers(raw, depth=0):
    if depth > 24:
        return
    try:
        rows = list(iter_fields(raw))
    except ValueError:
        return
    if any(number > 65535 for number, *_ in rows):
        return
    for number, wire, value, _ in rows:
        if wire == 0 and LOWEST <= value < 1 << 32:
            yield value
        elif wire == 2 and value:
            yield from _numbers(value, depth + 1)


# ---- taking elements out of a level as an asset ----

# The asset's word for a setting, by the kind the setting says it is. Kinds that no asset of the editor has shown are not taken.
SETTING_KINDS = {1: 7, 4: 17, 6: 8, 12: None, 22: 39, 26: 49, 28: 54}
ELEMENT_KINDS = {1000000: 18, 1000001: 19}
SPECIAL_ELEMENTS = (1000000, 1000001)


def take(level, elements=(), objects=(), *, label=''):
    """A GIA with the named elements and placed objects of a level and what they need: (data, report)."""
    from miliastra.native.graph_package import graph_place, package
    from miliastra.native.graph_words import Words

    _, root = container(level)
    templates = {get(row, 1, 0): row for section in vals(root, 4) for row in vals(fields(section), 1)}
    entities = {get(row, 1, 0): row for section in vals(root, 5) for row in vals(fields(section), 1)}
    settings = {get(row, 1, 0): row for section in vals(root, 15) for row in vals(fields(section), 1)}
    decorations = defaultdict(list)
    for section in vals(root, 27):
        for at in (1, 2):
            for row in vals(fields(section), at):
                decorations[_owner(row)].append(row)
    called = {'element': defaultdict(list), 'object': defaultdict(list)}
    for ident, row in templates.items():
        called['element'][_name(row)].append(ident)
    for ident, row in entities.items():
        called['object'][_name(row)].append(ident)
    contents = model(level)
    graphs = {graph['id']: graph for graph in contents['graphs']}
    names = list(elements) + list(objects)
    if not names:
        raise AssetProblem('要写出导出哪些元件或物件')
    chosen, missing = [], []
    for kind, wanted in (('element', elements), ('object', objects)):
        for name in wanted:
            found = called[kind].get(name, [])
            if len(found) != 1:
                missing.append(name if not found else f'{name}（有 {len(found)} 个同名）')
            else:
                chosen.append((kind, found[0]))
    if missing:
        raise AssetProblem('关卡里找不到这些元件或物件：' + '、'.join(missing))

    main, extra, units, skipped = [], [], {}, []
    wanted_templates, wanted_settings, wanted_graphs = [], [], []
    for kind, ident in chosen:
        if kind == 'object':
            main.append(('object', ident))
            source = get(get(entities[ident], 2, default=b''), 1, 0)
            if source in templates and source not in wanted_templates:
                wanted_templates.append(source)
        elif get(templates[ident], 2, 0) in SPECIAL_ELEMENTS:
            raise AssetProblem(f'「{name_of(templates[ident])}」是玩家或角色模板，不能单独导出')
        else:
            main.append(('element', ident))
    # What the chosen records name, followed through graphs and settings: the graphs on them, the settings and elements they use.
    queue = [templates[i] if kind == 'element' else entities[i] for kind, i in main] + [templates[i] for i in wanted_templates]
    seen = set()
    while queue:
        record = queue.pop()
        for number in set(_numbers(record)):
            if number in seen:
                continue
            seen.add(number)
            if number in graphs and number not in wanted_graphs:
                wanted_graphs.append(number)
                queue.append(graphs[number]['raw'])
            elif number in settings and number not in wanted_settings:
                if get(settings[number], 2, 0) not in SETTING_KINDS:
                    skipped.append(name_of(settings[number]) or str(number))
                    continue
                wanted_settings.append(number)
                queue.append(settings[number])
            elif number in templates and number not in wanted_templates and ('element', number) not in main \
                    and get(templates[number], 2, 0) not in SPECIAL_ELEMENTS:
                wanted_templates.append(number)
                queue.append(templates[number])
    chosen_elements = {ident for kind, ident in main if kind == 'element'}
    wanted_templates = [ident for ident in dict.fromkeys(wanted_templates) if ident not in chosen_elements]
    words = Words(contents)
    for graph in wanted_graphs:
        data, _ = package(contents, words, graph)
        for number, wire, unit, _ in container(data)[1]:
            if number in (1, 2) and wire == 2:
                units.setdefault(get(unit, 1, default=b''), unit)
    graph_places = {graph: graph_place(graphs[graph]['raw']) for graph in wanted_graphs}

    def unit(kind, record, body, place, needs, name):
        return (msg(1, place) + b''.join(msg(2, need) for need in needs) + (text(3, name) if name else b'')
                + (integer(5, kind) if kind is not None else b'') + msg(body, msg(1, record)))

    def place_of(cls, sub, ident):
        return integer(2, cls) + (integer(3, sub) if sub else b'') + integer(4, ident)

    def element_unit(ident):
        record = templates[ident]
        parts = decorations.get(ident, [])
        needs = [place_of(1, 14, get(row, 1, 0)) for row in parts]
        needs += [graph_places[n] for n in set(_numbers(record)) if n in graph_places]
        needs += [place_of(1, 3, n) for n in set(_numbers(record)) if n in wanted_settings]
        kind = ELEMENT_KINDS.get(get(record, 2, 0), 2 if 30000000 <= get(record, 2, 0) < 40000000 else 1)
        return unit(kind, record, 11, place_of(1, 1, ident), needs, name_of(record)), parts

    out_main, out_extra = [], []
    for kind, ident in main:
        if kind == 'element':
            raw, parts = element_unit(ident)
            out_main.append(raw)
        else:
            record = entities[ident]
            parts = decorations.get(ident, [])
            source = get(get(record, 2, default=b''), 1, 0)
            needs = [place_of(1, 1, source)] + [place_of(1, 14, get(row, 1, 0)) for row in parts]
            needs += [graph_places[n] for n in set(_numbers(record)) if n in graph_places]
            out_main.append(unit(4 if 30000000 <= (get(templates[source], 2, 0) if source in templates else 0) < 40000000 else 3, record, 12,
                                 place_of(1, 2, ident), needs, name_of(record)))
        out_extra += [unit(28, row, 21, place_of(1, 14, get(row, 1, 0)), [], name_of(row)) for row in parts]
    for ident in wanted_templates:
        raw, parts = element_unit(ident)
        out_extra.append(raw)
        out_extra += [unit(28, row, 21, place_of(1, 14, get(row, 1, 0)), [], name_of(row)) for row in parts]
    for ident in wanted_settings:
        record = settings[ident]
        needs = [place_of(1, 3, n) for n in set(_numbers(record)) if n in wanted_settings and n != ident]
        out_extra.append(unit(SETTING_KINDS[get(record, 2, 0)], record, 15, place_of(1, 3, ident), needs, name_of(record)))
    out_extra += list(units.values())
    title = label or (names[0] if len(names) == 1 else f'{names[0]}等{len(names)}项')
    tail = text(3, f"0-0-{chosen[0][1]}-\\{title}.gia") + text(5, '7.3.0')
    from level_authoring import pack
    data = pack(b''.join(msg(1, raw) for raw in out_main) + b''.join(msg(2, raw) for raw in out_extra) + tail, (1, 806, 3))
    held = summary(data)
    report = {'held': held['held'], 'graphs': len(wanted_graphs), 'settings': len(wanted_settings),
              'elements_brought_along': len(wanted_templates), **({'not_taken': sorted(set(skipped))} if skipped else {})}
    return data, report


def name_of(record):
    """The name a template, a placed object, a decoration or a setting shows in the editor."""
    return _name(record)


def _name(record):
    for part in vals(fields(record), 5) + vals(fields(record), 4) + vals(fields(record), 6):
        if get(part, 1, 0) == 1:
            label = get(get(part, 11, default=b''), 1, default=b'')
            if label:
                return label.decode('utf-8', 'replace')
    held = get(record, 3, default=b'')
    if isinstance(held, bytes) and held:
        try:
            return held.decode('utf-8')
        except UnicodeDecodeError:
            pass
    return ''
