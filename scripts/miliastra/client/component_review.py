"""Check that a component map belongs to the mounted script of one build, control by control."""
import re

from authoring_io import canonical, require_fields, sha
from miliastra.client.components import validate_parameter
from miliastra.client.interfaces import check_interface, wiring_report


def _hash(value):
    return isinstance(value, str) and re.fullmatch('[0-9a-f]{64}', value)


def _row(row, *, group=False):
    fields = ('type', 'definition_sha256', 'parameters', 'controls')
    if group:
        fields += ('members', 'bindings')
    require_fields(row, (*fields, 'interface'), fields)
    if (not isinstance(row['type'], str) or not _hash(row['definition_sha256'])
            or not isinstance(row['parameters'], dict) or not isinstance(row['controls'], dict)):
        raise ValueError('实例映射字段无效。')
    if 'interface' in row:
        check_interface(row['type'], row['interface'], row['controls'], row.get('members', ()))
    for key, param in row['parameters'].items():
        if (not isinstance(param, dict) or not {'type', 'value', 'default', 'source'} <= param.keys()
                or param['source'] not in ('definition', 'project', 'composition', 'override')):
            raise ValueError('实例参数来源无效。')
        validate_parameter(key, param, param['value'])
        validate_parameter(key, param, param['default'])


def _group(name, row):
    members, bindings = row['members'], row['bindings']
    if (not isinstance(members, dict) or not members or not isinstance(bindings, dict)
            or bindings.keys() != row['controls'].keys()):
        raise ValueError('组合成员或控件角色不匹配。')
    expected = {}
    for child, detail in members.items():
        if not child or '/' in child:
            raise ValueError('组合成员标识无效。')
        _row(detail)
        for role, control in detail['controls'].items():
            expected[child, role] = control
        for param in detail['parameters'].values():
            if 'via' in param:
                public = row['parameters'].get(param['via'])
                if not public or public['value'] != param['default'] or public['type'] != param['type']:
                    raise ValueError('组合参数与成员的继承值不匹配。')
    for slot, link in bindings.items():
        fields = ('member', 'role', 'source', 'default')
        require_fields(link, fields, fields)
        if (link['default'] != f'{name}/{slot}' or link['source'] not in ('composition', 'override')
                or link['source'] == 'composition' and row['controls'][slot] != link['default']
                or expected.pop((link['member'], link['role']), None) != row['controls'][slot]):
            raise ValueError('组合控件与成员绑定不一致。')
    if expected:
        raise ValueError('组合控件缺少成员绑定。')


def _controls(mapping, artifact):
    fields = ('schema', 'instances', 'project', 'host_sha256', 'layout_sha256', 'script_sha256', 'artifact_sha256')
    require_fields(mapping, (*fields, 'wiring'), fields)
    if (type(mapping['schema']) is not int or mapping['schema'] != 1 or mapping['artifact_sha256'] != artifact
            or not isinstance(mapping['project'], str) or not isinstance(mapping['instances'], dict)
            or not mapping['instances'] or not all(_hash(mapping[key]) for key in fields if key.endswith('_sha256'))):
        raise ValueError('组件映射与本次关卡不一致。')
    names = set()
    for name, row in mapping['instances'].items():
        if not name or '/' in name or not isinstance(row, dict):
            raise ValueError('实例标识或映射无效。')
        _row(row, group='members' in row)
        for control in row['controls'].values():
            if not isinstance(control, str) or not control.strip() or control in names:
                raise ValueError('组件观察需要唯一的控件名。')
            names.add(control)
        if 'members' in row:
            _group(name, row)
    if 'wiring' in mapping:
        wiring_report(mapping['instances'], mapping['wiring'])
    return names


def verify_map(mapping, artifact, code):
    names = _controls(mapping, artifact)
    source = code.split('\n', 2)[-1] if code.startswith('-- qianxing-template-alias: ') else code
    meta = {k: mapping[k] for k in ('schema', 'host_sha256', 'instances', 'wiring') if k in mapping}
    header = '-- Component map: ' + sha(canonical(meta).encode()) + '\n'
    if not source.startswith(header) or sha(source.encode()) != mapping['script_sha256']:
        raise ValueError('组件参数或观察绑定与关卡挂载脚本不匹配，请使用原始成品。')
    return sorted(names)
