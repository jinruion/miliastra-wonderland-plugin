"""Re-extract the resource records and editor limits from the pinned guide texts."""
import re
from hashlib import sha256

from platform_version import DEFAULT_VERSION

CHARACTER_TABLE = 'mh4imrrhzdzi'
EDITOR_LIMITS = 'mh74ae9fsg8i'
# Line numbers include the mirror's front matter.
LIMIT_ROWS = {
    'graph_nodes': (68, '单张节点图节点最大数量'),
    'composite_nodes': (72, '复合节点内节点最大数量'),
    'composites': (75, '复合节点最大数量'),
    'signals': (76, '单个关卡信号上限'),
}


def verify_resources(index, bodies):
    """Compare full normalized mirror texts with the packaged facts, including source lines."""
    for ident in (CHARACTER_TABLE, EDITOR_LIMITS):
        document = index['documents'][ident]['versions'].get(DEFAULT_VERSION)
        if not document or ident not in bodies:
            raise ValueError(f'Missing {DEFAULT_VERSION} guide for {ident}')
        digest = sha256((bodies[ident].strip() + '\n').encode()).hexdigest()
        if document['source_sha256'] != digest:
            raise ValueError(f'Guide digest mismatch for {ident}')

    table = index['character_ids'][DEFAULT_VERSION]
    expected = index['documents'][CHARACTER_TABLE]['versions'][DEFAULT_VERSION]['source_sha256']
    rows = []
    for number, line in enumerate(bodies[CHARACTER_TABLE].strip().splitlines(), 1):
        match = re.fullmatch(r'\|\s*(\d+)\s*\|\s*([^|]+)\s*\|', line.strip())
        if match:
            rows.append([int(match[1]), match[2].strip(), number])
    if not rows or table['source_sha256'] != expected or rows != table['rows']:
        raise ValueError(f'{CHARACTER_TABLE} character IDs, names, line numbers or source differ')

    limits = index['profiles'][DEFAULT_VERSION]['limits']
    lines = bodies[EDITOR_LIMITS].strip().splitlines()
    from platform_limits import EDITOR_ROWS
    rows_to_check = {**LIMIT_ROWS, **EDITOR_ROWS}
    for key, (number, label, *extra) in rows_to_check.items():
        cells = [cell.strip() for cell in lines[number - 1].split('|')] if number <= len(lines) else []
        if (len(cells) < 4 or cells[1] != label or not cells[2].isdecimal()
                or int(cells[2]) != (extra[0] if extra else limits.get(key))):
            raise ValueError(f'{EDITOR_LIMITS} line {number} differs for {key}')
    return {'character_ids': len(rows), 'editor_limits': len(rows_to_check)}
