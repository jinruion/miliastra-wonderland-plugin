"""Native appearance component 22. Keep finish and fill independent of tint."""
import math
import struct

from level_authoring import flt, integer
from level_inventory import fields, unique

FILL = {'ice': 6710, 'stone': 6711}
FINISH = {'override': 6720, 'add': 6721}


def normalize(value, *, host=False):
    if value is None:
        return None
    allowed = {'fill', 'metallic', 'smoothness', 'mode'}
    if host:
        allowed.update(('override_fill', 'override_finish'))
    if not isinstance(value, dict) or set(value) - allowed or not value:
        raise ValueError('surface 须包含已支持的填充材质或质感参数')
    result = {}
    if 'fill' in value:
        if value['fill'] not in tuple(FILL):
            raise ValueError('fill 仅支持 ice、stone')
        result['fill'] = value['fill']
    if 'metallic' in value or 'smoothness' in value:
        for key in ('metallic', 'smoothness'):
            v = value.get(key, 0)
            if type(v) not in (int, float) or not math.isfinite(v) or not 0 <= v <= 100:
                raise ValueError(key + ' 必须是 0–100 的百分比')
            result[key] = struct.unpack('<f', struct.pack('<f', v))[0]
        result['mode'] = value.get('mode', 'override')
        if result['mode'] not in tuple(FINISH):
            raise ValueError('质感 mode 仅支持 override、add')
    elif 'mode' in value:
        raise ValueError('质感模式需要金属度或平滑度')
    for key, requires in [('override_fill', 'fill'), ('override_finish', 'metallic')]:
        if key in value:
            if type(value[key]) is not bool or requires not in result:
                raise ValueError(key + ' 需要对应的宿主材质和布尔开关')
            if value[key]:
                result[key] = True
    return result


def encode(value):
    if not value:
        return b''
    body = b''
    if 'fill' in value:
        body += integer(7, 1) + (integer(8, 1) if value.get('override_fill') else b'') + integer(9, FILL[value['fill']])
    if 'metallic' in value:
        body += flt(10, value['metallic']) + flt(11, value['smoothness']) + integer(12, 1)
        body += (integer(13, 1) if value.get('override_finish') else b'') + integer(14, FINISH[value['mode']])
    return body


def read(body, *, host=False):
    rows = fields(body)
    result = {}
    for key in (7, 8, 12, 13):
        if unique(rows, key, 0, 0) not in (0, 1):
            raise ValueError('未知的材质开关')
    if unique(rows, 7, 0):
        result['fill'] = {v: k for k, v in FILL.items()}.get(unique(rows, 9, 0))
        if unique(rows, 8, 0):
            result['override_fill'] = True
    if unique(rows, 12, 0):
        result['mode'] = {v: k for k, v in FINISH.items()}.get(unique(rows, 14, 0))
        for key, n in [('metallic', 10), ('smoothness', 11)]:
            result[key] = struct.unpack('<f', unique(rows, n, 5, bytes(4)))[0]
        if unique(rows, 13, 0):
            result['override_finish'] = True
    return normalize(result, host=host) if result else None


def resolved(host, part):
    """Resolve a host override when flattening an element into ordinary objects."""
    result = dict(part or {})
    if host and host.get('override_fill'):
        result['fill'] = host['fill']
    if host and host.get('override_finish'):
        result.update({k: host[k] for k in ('metallic', 'smoothness', 'mode')})
    return result or None
