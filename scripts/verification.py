"""Normalize offline results without converting a legacy boolean into runtime proof."""
from authoring_io import canonical, read_json, sha

STATES = ('passed', 'failed', 'not_checked')


def validation(report, *, digest=None, generation=None, integrity=None, lua=None, native=None):
    def status(value):
        return value if value in STATES else 'not_checked'

    result = {'schema': 1, 'artifact_sha256': digest,
              'generation': status(generation), 'integrity': status(integrity),
              'lua_model': status(lua), 'native_graph_model': status(native),
              'browser': 'not_checked', 'editor': 'not_checked', 'host': 'not_checked',
              'user_acceptance': 'not_checked'}
    # Preserve assertions from older tools for inspection only. This code never
    # runs the editor, browser or game host and cannot certify any of them.
    claimed = [key for key in ('editor', 'editor_tested', 'editor_imported', 'host', 'host_tested',
                               'playable_level_verified') if report.get(key) in (True, 'passed')]
    if claimed:
        result['unverified_claims'] = claimed
    return result


def replay_digest(spec):
    """Bind executable inputs, independent of the @level to level.gil relocation."""
    from miliastra.client.regressions import pointer_events

    value = {k: spec[k] for k in ('case', 'scripts', 'gil', 'regressions', 'render_checks') if k in spec}
    value['case'] = pointer_events(spec['case'])

    def contract(row):
        return {name: item for name, item in row.items() if name != 'source'}

    if 'gil' in value:
        value['gil'] = contract(value['gil'])
    value['scripts'] = [contract(row) for row in value['scripts']]
    return sha(canonical(value).encode())


def game_validation(level, digest, report):
    """Only count tests bound to the final bytes. Never inherit the previous revision's results."""
    native = lua = 'not_checked'
    if (level / 'trial.json').is_file():
        trial = read_json(level / 'trial.json')
        if trial.get('level_sha256') not in (None, digest):
            raise ValueError('原生试玩与最终 GIL 不一致')
        if trial.get('error') or any(p.get('level') == 'error' for p in trial.get('problems', [])):
            native = 'failed'
        elif trial.get('level_sha256') == digest and trial.get('plays'):
            native = 'passed'
    if (level / 'play.json').is_file() and (level / 'screen/screen.json').is_file():
        from client_preview import runtime_digest
        play = read_json(level / 'play.json')
        screen = read_json(level / 'screen/screen.json')
        if ((screen.get('gil_binding') or {}).get('sha256') != digest
                or play['gil']['sha256'] != digest or screen.get('replay_sha256') != replay_digest(play)):
            raise ValueError('界面检查的脚本、用例或关卡与最终试玩不一致')
        if screen.get('runtime_sha256') == runtime_digest():
            checks = screen.get('checks', {}).get('assertions', {})
            if screen.get('status') == 'failed' or checks.get('status') == 'failed':
                lua = 'failed'
            elif screen.get('status') == checks.get('status') == 'passed' and checks.get('executed', 0):
                lua = 'passed'
    return validation(report, digest=digest, generation='passed', native=native, lua=lua)
