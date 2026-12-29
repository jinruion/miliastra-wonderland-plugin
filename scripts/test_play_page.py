"""The play page of a component game: its rule decisions, other parameter values tried on it, and what goes back."""
from copy import deepcopy
import json
from pathlib import Path
import subprocess
import tempfile
import threading
import unittest
from urllib.request import Request, urlopen

from authoring_io import read_json, write_json
from test_compositions import combined_blueprint
from test_interfaces import GATE

TOOLS = Path(__file__).with_name('miliastra') / 'client' / 'playtest_tools.mjs'

SCREEN = '''function OnStart()
    script.object.showCursor = true
    local g = COMPONENTS.Gate
    local function make(template, name, x)
        local c = game.InstantiateClientUIControl(template, script.object)
        c.name = name
        c:SetAnchorMin(0.5, 0.5)
        c:SetAnchorMax(0.5, 0.5)
        c:SetPivot(0.5, 0.5)
        c:SetSizeDelta(180, 100)
        c:SetAnchoredPosition(x, 0)
        c:SetActive(true)
        c:SetVisible(true)
        return c
    end
    local label = make(TEMPLATES.Label, g.controls.display, 200)
    label.text = tostring(g.members.meter.get())
    local press = make(TEMPLATES.Tap, g.controls.press, -200)
    press.raycastTarget = true
    press:AddCursorEventListener(Enum.CursorEventType.CursorClick, function() label.text = tostring(g.advance()) end)
    make(TEMPLATES.Tap, g.controls.switch, -500)
    make(TEMPLATES.Label, g.controls.status, 500)
    print("ready")
end
'''


def tools(name, *args):
    """Call one function of the page's tools with Node, as the page's worker does."""
    from lua_host import node_command
    code = f'import * as t from {json.dumps(TOOLS.as_uri())}\nconsole.log(JSON.stringify(t[{json.dumps(name)}](...JSON.parse(process.argv[1]))))'
    done = subprocess.run([node_command(), '--input-type=module', '-e', code, json.dumps(args)],
                          capture_output=True, encoding='utf-8', timeout=30)
    if done.returncode:
        raise ValueError(done.stderr)
    return json.loads(done.stdout)


def leaf_values(spec):
    """What the plugin itself creates each behavior with."""
    from miliastra.client.components import compile_components
    _, resolved = compile_components(spec, b'')
    result = {}
    for name, row in resolved['instances'].items():
        for path, leaf in ({f'{name}/{k}': v for k, v in row['members'].items()} if 'members' in row else {name: row}).items():
            result[path] = {key: param['value'] for key, param in leaf['parameters'].items()}
    return resolved, result


class ToolTests(unittest.TestCase):
    def test_case_language_must_be_nonempty_text(self):
        from miliastra.client.regressions import resolve_regressions

        for language in (None, 1, '  '):
            case = {'events': [], 'asserts': [{'kind': 'log', 'contains': 'ready'}], 'language': language}
            with self.subTest(language=language), self.assertRaisesRegex(ValueError, 'language'):
                resolve_regressions({'start': case}, None)

    def test_boolean_observations_differ_from_numbers(self):
        from miliastra.client.observations import first_rule_difference

        row = {'instance': 'Gate', 'action': 'advance', 'accepted': True, 'reason': None, 'before': 0, 'after': 1}
        self.assertIsNone(first_rule_difference([row], [{**row, 'after': 1.0}]))
        for change in ({'before': False}, {'after': True}):
            self.assertEqual(first_rule_difference([row, row], [row, {**row, **change}]), 1)

    def test_page_values_follow_the_rules_of_the_description(self):
        from miliastra.client.components import revise

        game = combined_blueprint()
        game['components']['instances']['solo'] = {'type': 'counter@1', 'overrides': {'step': 4}}
        game['components']['instances']['two']['member_overrides'] = {'meter': {'step': 9}}
        base = revise(None, game)
        resolved, _ = leaf_values(base)
        for edits in [{'one': {'set': {'amount': 3}}},
                      {'two': {'set': {'amount': 5}}},
                      {'two': {'members': {'meter': {'reset': ['step']}}}},
                      {'two': {'set': {'amount': 6}, 'members': {'meter': {'reset': ['step'], 'set': {'initial': 2}},
                                                                 'gate': {'set': {'initial': False}}}}},
                      {'solo': {'reset': ['step']}},
                      {'solo': {'set': {'initial': -3}}, 'one': {'members': {'gate': {'set': {'initial': False}}}}}]:
            with self.subTest(edits=edits):
                _, expected = leaf_values(revise(base, {'edits': deepcopy(edits)}))
                self.assertEqual(tools('leafValues', resolved['instances'], edits), expected)

    def test_tried_values_run_in_the_same_script(self):
        from lua_host import lua_execute
        from miliastra.client.browser import leaves
        from miliastra.client.components import compile_components, revise

        spec = revise(None, combined_blueprint())
        code, resolved = compile_components(spec, b'return COMPONENTS')
        source = code.decode()
        found = leaves(resolved, source)
        self.assertEqual([row['path'] for row in found], ['one/gate', 'one/meter', 'two/gate', 'two/meter'])
        values = tools('leafValues', resolved['instances'], {'two': {'set': {'amount': 7}}})
        tuned = tools('tunedSource', source, found, values)
        self.assertEqual(tuned.replace('["step"]=7', '["step"]=1', 1), source)
        items = lua_execute(tuned.encode())
        self.assertEqual((items.one.advance(), items.two.advance(), items.two.advance()), (1, 7, 14))
        found[1]['call'] = 'create("missing@1", '
        with self.assertRaises(ValueError):
            tools('tunedSource', source, found, values)

    def test_reported_decisions_read_alike_here_and_in_the_plugin(self):
        from miliastra.client.observations import read_actions

        mapping = {'instances': {'Gate': {'interface': {'actions': {
            'advance': {'label': '推进', 'owner': 'meter'}, 'reset': {'label': '重置', 'owner': 'meter'}}}}},
            'wiring': {'trace': True}}
        lines = [['Gate', 'advance', '1', 'b1', '-', 'n0', 'n1', '1'],
                 ['Gate', 'advance', '2', 'b0', 's%E5%B7%B2%E6%9A%82%E5%81%9C%09!', 'n1', 'n1.5', '2'],
                 ['Gate', 'reset', '1', 'b1', 's还原', 'sa', 'b0', '3']]
        logs = [{'level': 'info', 'text': 'note', 'time': 0},
                *({'level': 'info', 'text': '\t'.join(['MW.ACTION.1', *row]), 'time': i / 10} for i, row in enumerate(lines))]
        actions = [{'path': 'Gate', 'action': action} for action in ('advance', 'reset')]
        page = tools('readActions', logs, actions)
        self.assertEqual(tools('readActions', logs[2:], actions, 1), page[1:])
        for bad in (logs[2:], [{**logs[1], 'text': logs[1]['text'].replace('advance', 'advane')}],
                    [{**logs[1], 'text': logs[1]['text'].replace('b1', 'n1')}]):
            with self.assertRaisesRegex(ValueError, '动作与声明不符'):
                tools('readActions', bad, actions)
            with self.assertRaisesRegex(ValueError, '动作与声明不符'):
                read_actions(bad, mapping)
        plugin = read_actions(logs, mapping)
        keys = ('action', 'occurrence', 'accepted', 'reason', 'before', 'after', 'at')
        self.assertEqual([[row[k] for k in keys] for row in page], [[row[k] for k in keys] for row in plugin])
        self.assertEqual(page[1]['reason'], '已暂停\t!')
        self.assertEqual(plugin[2]['label'], '重置')
        self.assertIsNone(read_actions(logs, {**mapping, 'wiring': {}}))


class PageTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from production_core import produce

        temp = tempfile.TemporaryDirectory()
        cls.temp = temp
        cls.root = Path(temp.name)
        (cls.root / 'screen.lua').write_text(SCREEN, encoding='utf-8')
        write_json(cls.root / 'game.json', {'schema': 'miliastra-game/v1', 'name': '闸门', 'ui': {
            'script': 'screen.lua', 'templates_as': 'TEMPLATES',
            'templates': [{'name': 'Tap', 'kind': 'area', 'size': [180, 100]}, {'name': 'Label', 'kind': 'text', 'size': [180, 100]}],
            'components': {'compositions': {'gate@1': deepcopy(GATE)}, 'instances': {'Gate': {'type': 'gate@1'}}},
            'wiring': {'required': ['Gate'], 'trace': True},
            'case': {'events': [], 'asserts': [{'kind': 'log', 'contains': 'ready'},
                                               {'at': .1, 'kind': 'control', 'name': 'Gate/display', 'field': 'text', 'equals': '0'}]}}})
        cls.work = cls.root / '闸门'
        produce(cls.root / 'game.json', cls.work)

    @classmethod
    def tearDownClass(cls):
        cls.temp.cleanup()

    def packet(self, folder):
        html = (folder / 'level/play.html').read_text(encoding='utf-8')
        self.assertIn("connect-src 'self'", html)
        return json.loads(html.split('id="data">')[1].split('</script>')[0])['game']

    def test_a_game_of_components_gets_a_page_with_its_rules(self):
        self.assertEqual(read_json(self.work / 'source/game.json')['scene']['version'], '7.3')
        game = self.packet(self.work)
        self.assertEqual(game['case']['events'], [])
        parts = game['components']
        self.assertTrue(parts['trace'])
        self.assertEqual({(row['path'], row['action'], row['label']) for row in parts['actions']},
                         {('Gate', 'advance', '推进'), ('Gate', 'reset', '重置')})
        self.assertEqual([row['path'] for row in parts['leaves']], ['Gate/lock', 'Gate/meter'])
        self.assertEqual(parts['script_sha256'], read_json(self.work / 'level/play.json')['component_map']['script_sha256'])

    def test_feedback_replay_lists_the_decisions(self):
        from game_update import main as game_cli

        game = self.packet(self.work)
        clicks = [{'tick': tick, 'action': action, 'x': 600, 'y': 450} for tick in (3, 6) for action in ('down', 'up')]
        path = self.root / 'feedback.json'
        write_json(path, {'schema': 'miliastra-feedback/v1', **game['id'], 'note': '点两下',
                          'trace': {'tick': 9, 'events': clicks, 'labels': []}})
        report = game_cli(['feedback', str(self.work), str(path), '--out', str(self.root / '重放')])
        self.assertEqual([(row['action'], row['occurrence'], row['accepted'], row['after']) for row in report['actions']],
                         [('advance', 1, True, 1), ('advance', 2, True, 2)])

    def serving(self):
        from miliastra.client.serve import make_server

        server = make_server(self.work)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        address = f'http://127.0.0.1:{server.server_address[1]}/'

        def ask(message, origin=None):
            request = Request(address + 'api', json.dumps(message).encode(), {'Content-Type': 'application/json'})
            if origin:
                request.add_header('Origin', origin)
            with urlopen(request, timeout=300) as response:
                return json.loads(response.read())[0]

        return server, address, ask

    def test_only_an_open_page_of_the_current_version_keeps_the_server_alive(self):
        from unittest.mock import patch
        from miliastra.client.serve import IDLE

        ident = self.packet(self.work)['id']
        with patch('miliastra.client.serve.time') as clock:
            clock.monotonic.return_value = 0
            server, address, ask = self.serving()
            with urlopen(address, timeout=30) as response:
                response.read()
            clock.monotonic.return_value = IDLE - 1
            self.assertEqual(ask({'type': 'ping', 'id': ident}), {'type': 'pong'})
            clock.monotonic.return_value = IDLE + 1
            self.assertFalse(server.idle())
            for key in ('work_id', 'revision', 'level_sha256'):
                stale = {**ident, key: '0' * 64}
                self.assertEqual(ask({'type': 'ping', 'id': stale})['type'], 'failure')
            clock.monotonic.return_value = 2 * IDLE
            self.assertTrue(server.idle())

    def test_tried_values_and_kept_cases_become_the_next_version(self):
        from miliastra.client.serve import write_back

        server, address, ask = self.serving()
        self.assertEqual(urlopen(address, timeout=30).read(), (self.work / 'level/play.html').read_bytes())
        game = self.packet(self.work)
        edit = {'base_script_sha256': game['components']['script_sha256'], 'edits': {'Gate': {'set': {'amount': 3}}}}
        request = {'type': 'apply', 'id': game['id'], 'export': edit}
        with self.assertRaises(Exception):
            ask(request, origin='http://elsewhere.example')
        self.assertEqual(ask({'type': 'apply', 'export': edit})['type'], 'failure')
        self.assertEqual(ask({**request, 'export': {**edit, 'base_script_sha256': '0' * 64}})['type'], 'failure')
        applied = ask(request)
        self.assertEqual(applied['type'], 'applied', applied)
        second = Path(applied['folder'])
        self.assertEqual(second.name, '闸门-2')
        self.assertTrue(applied['reload'])
        self.assertEqual(read_json(second / 'source/game.json')['ui']['components']['instances']['Gate']['overrides'], {'amount': 3})
        self.assertEqual(urlopen(address, timeout=30).read(), (second / 'level/play.html').read_bytes())
        self.assertNotIn('overrides', read_json(self.work / 'source/game.json')['ui']['components']['instances']['Gate'])
        # A second tab still showing the old page cannot put its feedback in the new folder.
        current = self.packet(second)
        note = {'schema': 'miliastra-feedback/v1', 'note': '步子大了'}
        for ident in ({}, game['id']):
            self.assertEqual(ask({'type': 'feedback', 'value': {**note, **ident}})['type'], 'failure')
        self.assertFalse(list((second / 'feedback').glob('*.json')))
        saved = ask({'type': 'feedback', 'value': {**note, **current['id']}})
        self.assertEqual(Path(saved['path']).parent, second / 'feedback')

        # A case kept from a decision: replayed on every build, and a build that decides otherwise is not delivered.
        script = current['components']['script_sha256']
        clicks = [{'kind': 'pointer', 'source': 'desktop', 't': .1, 'payload': {'type': action, 'x': 600, 'y': 450}}
                  for action in ('down', 'up')]

        def case(accepted):
            return {'base_script_sha256': script, 'additional_regressions': {'first-advance': {
                'name': '第一次推进', 'events': clicks,
                'asserts': [{'kind': 'decision', 'at': .2, 'action': ['Gate', 'advance'], 'occurrence': 1, 'equals': accepted}]}}}

        with self.assertRaises(Exception):
            write_back(second, case(False))
        # Even with a valid export for the current script, an old tab cannot add a case.
        self.assertEqual(ask({**request, 'export': case(True)})['type'], 'failure')
        self.assertEqual(server.current[0], second)
        kept = ask({'type': 'apply', 'id': current['id'], 'export': case(True)})
        self.assertEqual(kept['type'], 'applied', kept)
        third = Path(kept['folder'])
        self.assertIn('first-advance', read_json(third / 'source/game.json')['ui']['regressions'])

    def test_language_and_decisions_survive_write_back_and_comparison(self):
        from miliastra.client.feedback import review
        from miliastra.client.serve import write_back
        from production_core import produce

        # The gate locks at startup in the default language. A replay in the wrong language rejects the click.
        lock = 'if game.GetLanguageType() == Enum.LanguageType.LanguageChs then g.members.lock.trigger() end'
        script = SCREEN.replace('print("ready")', lock + '\n    print("ready")')
        (self.root / 'localized.lua').write_text(script, encoding='utf-8')
        source = read_json(self.root / 'game.json')
        source['ui']['script'] = 'localized.lua'
        source['ui']['case']['language'] = 'LanguageEng'
        write_json(self.root / 'localized.json', source)
        first = self.root / 'localized'
        produce(self.root / 'localized.json', first)
        game = self.packet(first)
        clicks = [{'tick': 3, 'action': action, 'x': 600, 'y': 450} for action in ('down', 'up')]
        path = self.root / 'click.json'
        write_json(path, {'schema': 'miliastra-feedback/v1', **game['id'], 'note': '推进',
                          'trace': {'tick': 4, 'events': clicks, 'labels': ['1']}})
        second, _ = write_back(first, {'base_script_sha256': game['components']['script_sha256'],
                                       'edits': {'Gate': {'set': {'amount': 3}}}})
        report = review(second, path, self.root / 'compare', compare=True)
        self.assertEqual(report['original']['actions'][0]['after'], 1)
        self.assertEqual(report['actions'][0]['after'], 3)
        self.assertEqual(report['first_rule_difference'], 0)
        inputs = report['replay_inputs']
        self.assertEqual(inputs['language'], 'LanguageEng')
        self.assertEqual(read_json(self.root / 'compare/replay-inputs.json'), inputs)
        check = {'kind': 'decision', 'at': 4 / 30, 'action': ['Gate', 'advance'], 'occurrence': 1, 'equals': True}
        third, _ = write_back(second, {'base_script_sha256': self.packet(second)['components']['script_sha256'],
                                       'additional_regressions': {'advance': {**inputs, 'asserts': [check]}}})
        self.assertEqual(read_json(third / 'level/play.json')['regressions']['advance']['language'], 'LanguageEng')


if __name__ == '__main__':
    unittest.main()
