"""Official 7.3 character preset facts. State numbers are not global resource IDs."""
from collections import Counter
import json
from pathlib import Path
import re

from authoring_io import schema, sha

GUIDE = 'mhbfkcr7jrp2'
TABLE = 'mhtz0294z98y'
FACTS = Path(__file__).with_name('person-actions.json')


def extract(text):
    rows = []
    for number, line in enumerate(text.strip().splitlines(), 1):
        match = re.fullmatch(r'\| (.+?) \| (.+?)：(\d+) \| (\d+(?:\.\d+)?) \|', line)
        if match:
            group, action, state, seconds = match.groups()
            rows.append([group, action, int(state), float(seconds), number])
    if not rows:
        raise ValueError('人物模型动作表格式变化，请重新核对列和单位。')
    return {'source_sha256': sha((text.strip() + '\n').encode()), 'rows': rows}


def presets(inputs=None):
    from platform_profiles import documents

    raw = FACTS.read_bytes()
    digest = sha(raw)
    records = json.loads(raw)
    source = documents('7.3')[TABLE]
    if source['source_sha256'] != records['source_sha256'] or source['actions_sha256'] != digest:
        raise ValueError('人物模型动作表与已核对的 7.3 资料不一致。')
    if inputs is not None:
        inputs[str(FACTS)] = digest
    entries = [(body, name, state, seconds, line)
               for group, name, state, seconds, line in records['rows'] for body in group.split('、')]
    counts = Counter((body, state) for body, _, state, _, _ in entries)
    for body, name, state, seconds, line in entries:
        yield {'body': body, 'action': name, 'state': state, 'cycle_seconds': seconds,
               'ambiguous_state': counts[body, state] > 1, 'line': line}


def resources(inputs):
    from platform_profiles import documents

    doc = documents('7.3')[TABLE]
    for row in presets(inputs):
        yield {**row, 'type': 'person_action', 'name': row['body'] + ' · ' + row['action'],
               'id': None, 'version': '7.3', 'requested_version': '7.3', 'source_version': '7.3',
               'mode': None, 'host': 'not_checked', 'evidence': 'official_document',
               'native_write_evidence': 'none', 'dependencies': None,
               'source': {'url': doc['official_url'], 'sha256': doc['source_sha256'], 'line': row['line']}}


def check_person(obj, emit):
    body, action, settings = obj['body'], obj['action'], obj['settings']
    if not isinstance(body, str) or not body.strip() or not isinstance(action, str) or not action.strip():
        raise ValueError('请给出体型和动作名称。')
    flags = ('scale_change', 'material_change', 'object_recolor', 'decoration', 'placement_outfit_change',
             'requires_motion', 'has_mover')
    schema(settings, (*flags, 'outfit_body', 'state'), ())
    if any(type(settings[k]) is not bool for k in flags if k in settings):
        raise ValueError('人物编辑和运动器选项必须是布尔值。')
    if 'state' in settings and (type(settings['state']) is not int or settings['state'] < 0):
        raise ValueError('动作状态值需要非负整数。')
    if 'outfit_body' in settings and not isinstance(settings['outfit_body'], str):
        raise ValueError('请用体型名称表示外观适配的体型。')
    available = [r for r in presets() if r['body'] == body]
    candidates = [r for r in available if r['action'] == action and
                  ('state' not in settings or settings['state'] == r['state'])]
    emit('body', bool(available) and settings.get('outfit_body', body) == body, {'body': body},
         '请选择资料收录的体型，并使用同体型的外观。')
    emit('action', bool(candidates), {'matches': candidates}, '该体型未列出对应动作或状态，请查人物动作表。')
    if candidates:
        unique = len(candidates) == 1 and not candidates[0]['ambiguous_state']
        emit('state', True if unique else None,
             {'unique': unique, 'reason': '按体型与状态复核' if unique else '动作名称或状态值重复，请在编辑器确认预设。'})
    blocked = [k for k in flags[:-2] if settings.get(k)]
    emit('editing', not blocked, {'unsupported': blocked}, '人物模型不支持所选编辑操作。')
    if settings.get('requires_motion'):
        emit('motion', settings.get('has_mover'), '动作循环不会自行移动或转向。', '需要位移或转向时请同步配置运动器。')
