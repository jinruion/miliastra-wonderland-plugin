"""Keep documented ceilings separate from local generation budgets and observations."""
from check_resource_sources import EDITOR_LIMITS, LIMIT_ROWS

# 7.3 edition of 编辑项范围限制. Rechecked from the full pinned guide by verify_resources.
EDITOR_ROWS = {
    'terrain_cells': (17, '地块数量上限', 1200),
    'runtime_entities': (19, '运行时实体最大数量', 1000),
    'editor_entities': (22, '编辑时实体最大数量', 3000),
    'control_templates': (137, '自定义控件模板最大数量', 2000),
    'controls_per_group': (138, '单个界面控件组内界面控件最大数量', 1000),
    'controls_on_screen': (139, '单次玩家屏幕内可显示的界面控件最大数量', 10000),
}

# A safe split point for this writer does not establish an editor maximum.
PARTS_PER_ELEMENT = 999
FIT_PARTS = 5000
TERRAIN_CELLS = EDITOR_ROWS['terrain_cells'][2]
OUTLINE_CHARACTERS = 2166


def registry(version, limits, documents):
    official = {key: {'value': value} for key, value in limits.items() if value is not None}
    guide = documents.get(EDITOR_LIMITS, {})
    if version == '7.3' and guide.get('source_version') == version:
        for key, (_, _, value) in EDITOR_ROWS.items():
            official[key] = {'value': value}
        for key, (line, *_) in {**LIMIT_ROWS, **EDITOR_ROWS}.items():
            if key in official:
                official[key].update(document=EDITOR_LIMITS, line=line, source_version=version,
                                     source_sha256=guide['source_sha256'])
        official['outline_characters'] = {'value': OUTLINE_CHARACTERS, 'document': 'mhnltrr3g966'}
    return {'official': official, 'observed': {},
            'plugin_budget': {'parts_per_element': PARTS_PER_ELEMENT, 'fit_parts': FIT_PARTS,
                              'terrain_cells': TERRAIN_CELLS}}


def check_usage(registry, usage):
    """Compare a declared count per scope, without inferring totals from partial data."""
    if not isinstance(usage, dict) or not usage:
        raise ValueError('用量须为非空对象')
    rows = []
    for key, count in usage.items():
        if type(count) is not int or count < 0:
            raise ValueError('数量须为非负整数')
        for kind, limits in registry.items():
            if key not in limits:
                continue
            item = limits[key]
            maximum = item if kind == 'plugin_budget' else item['value']
            if key == 'timer_interval_seconds':
                raise ValueError('定时器间隔须使用 platform check 检查')
            rows.append({'key': key, 'kind': kind, 'used': count, 'limit': maximum,
                         'remaining': maximum - count, 'status': 'passed' if count <= maximum else 'failed'})
        if not any(r['key'] == key for r in rows):
            rows.append({'key': key, 'used': count, 'status': 'not_checked'})
    return rows
