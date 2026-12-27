"""Read the rule decisions a component script reports. Plain log lines are never decisions."""
import math
from urllib.parse import unquote

from miliastra.client.interfaces import action_index

PREFIX = 'MW.ACTION.1\t'


def _scalar(value):
    if value == '-':
        return None
    if value in ('b0', 'b1'):
        return value == 'b1'
    if value.startswith('s'):
        return unquote(value[1:], errors='strict')
    if value.startswith('n'):
        number = float(value[1:])
        if math.isfinite(number):
            return int(number) if number.is_integer() and abs(number) < 2**53 else number
    raise ValueError('无效的动作观察值。')


def read_actions(logs, mapping):
    """The decisions in LOGS, in order, named after the actions MAPPING declares. None when it reports none."""
    if not mapping or not mapping.get('wiring', {}).get('trace'):
        return None
    ports = action_index(mapping['instances'])
    rows = []
    for log in logs:
        if log.get('level') != 'info' or not log['text'].startswith(PREFIX):
            continue
        try:
            _, path, action, occurrence, decision, reason, before, after, number = log['text'].split('\t')
            if (number != str(len(rows) + 1) or not occurrence.isascii() or not occurrence.isdecimal()
                    or occurrence.startswith('0') or decision not in ('b0', 'b1')):
                raise ValueError('动作序号或判定值无效')
            rows.append({'at': log['time'], 'instance': path, 'action': action, 'occurrence': int(occurrence),
                         **ports[path, action], 'accepted': _scalar(decision), 'reason': _scalar(reason),
                         'before': _scalar(before), 'after': _scalar(after)})
        except (KeyError, ValueError, OverflowError) as exc:
            raise ValueError('脚本报告的动作与声明不符。请检查 observe 的动作名和参数。') from exc
    return rows


def first_rule_difference(before, after):
    """The index of the first decision that differs between two plays of the same input, by what was decided."""
    keys = ('instance', 'action', 'accepted', 'reason', 'before', 'after')
    for index, (a, b) in enumerate(zip(before, after)):
        # Lua booleans are distinct from 0 and 1, even though Python equates them.
        if any(a[k] != b[k] or isinstance(a[k], bool) != isinstance(b[k], bool) for k in keys):
            return index
    return None if len(before) == len(after) else min(len(before), len(after))
