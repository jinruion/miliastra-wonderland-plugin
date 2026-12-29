"""Screens played over the real software worker. No UI automation or native game required."""
from pathlib import Path
import shutil
import tempfile
import unittest

from authoring_io import PLUGIN, read_json, sha_file, write_json
from client_preview import run


class ScreenRuntimeTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory(prefix='mw-play-')
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.project = self.root / '界面'
        shutil.copytree(PLUGIN / 'samples/screen-button', self.project)
        self.spec = self.project / 'preview.json'

    def test_gil_scripts_are_declared_once_per_control_and_mapping(self):
        from level_authoring import bind_script, compile_spec, register_script

        (self.project / 'one.lua').write_text('function OnStart() print("first") end', encoding='utf-8')
        data, binding = compile_spec({
            'schema': 'miliastra-level-spec/v1', 'root_script': 'one.lua',
            'scripts': [{'name': 'one.lua', 'source': 'one.lua'}],
        }, self.project)
        root = binding['root_guid']
        data, second = register_script(data, 'two.lua', b'function OnStart() print("second") end')
        level = self.project / 'level.gil'
        level.write_bytes(bind_script(data, root, second))
        source = {'source': level.name, 'sha256': sha_file(level)}
        mounts = [{**source, 'control_guid': root, 'mapping': name + '.lua', 'path': name} for name in ('one', 'two')]
        spec = {'schema': 2, 'gil': {**source, 'root_guid': root, 'canvas': 'pc-16-9'}, 'scripts': mounts,
                'case': {'asserts': [{'kind': 'log', 'contains': text} for text in ('first', 'second')]}}
        write_json(self.spec, spec)
        self.assertCountEqual([row['text'] for row in run(self.spec, None)['logs']], ['first', 'second'])
        mounts.append({**mounts[0], 'path': 'another'})
        write_json(self.spec, spec)
        with self.assertRaisesRegex(ValueError, '重复声明'):
            run(self.spec, None)

    def play_button(self, body, **case):
        script = self.project / 'button.lua'
        script.write_text('function OnStart()\nlocal button = script.object:FindChild("Action")\n' + body + '\nend',
                          encoding='utf-8')
        spec = read_json(self.spec)
        spec['scripts'][0]['sha256'] = sha_file(script)
        spec['case'] = {'dt': 0.25, **case}
        write_json(self.spec, spec)
        return run(self.spec, None)

    def test_case_language_is_visible_during_startup(self):
        for language, options in [('LanguageEng', {'language': 'LanguageEng'}), ('LanguageChs', {})]:
            with self.subTest(language=language):
                self.play_button('print(tostring(game.GetLanguageType()))',
                                 asserts=[{'kind': 'log', 'contains': language}], **options)

    def test_platform_outline_accepts_text_or_consistent_counts(self):
        from platform_profiles import check
        from platform_limits import OUTLINE_CHARACTERS

        def inspect(**changes):
            item = {'id': 'message', 'kind': 'text_outline', 'control': 'popup', 'outline': True, **changes}
            result = check({'schema': 2, 'version': '7.3', 'mode': 'beyond', 'objects': [item]})
            return result['checks'][0]

        word = '🌕' * OUTLINE_CHARACTERS
        self.assertEqual(inspect(text=word), inspect(characters=OUTLINE_CHARACTERS))
        self.assertEqual(inspect(text=word, characters=OUTLINE_CHARACTERS)['status'], 'passed')
        for control in ('text_box', 'popup', 'text_view'):
            row = inspect(text=word + '字', control=control)
            self.assertEqual(row['status'], 'failed')
            self.assertEqual(row['detail']['actual'], OUTLINE_CHARACTERS + 1)
            self.assertEqual(inspect(text=word + '字', control=control, outline=False)['status'], 'passed')
        for invalid in ({}, {'text': None}, {'text': '字', 'characters': True}, {'text': '字', 'characters': 0}):
            with self.assertRaises(ValueError):
                inspect(**invalid)

    def test_outline_in_saved_controls_and_typed_lua(self):
        from level_authoring import initial_level, set_section, msg, integer, text
        from miliastra.client.api import analyze
        from miliastra.client.check import check
        from platform_limits import OUTLINE_CHARACTERS

        for count, enabled, expected in ((OUTLINE_CHARACTERS, True, 'passed'),
                                         (OUTLINE_CHARACTERS + 1, True, 'failed'),
                                         (OUTLINE_CHARACTERS + 1, False, 'passed')):
            with self.subTest(count=count, enabled=enabled):
                word = '🌕' * count
                saved = msg(510, text(501, word)) + (b'' if enabled else integer(506, 1))
                box = integer(501, 38) + msg(505, msg(503, msg(75, saved)))
                level = set_section(initial_level('check'), 9, msg(502, box))
                report = check(level, 'gil')
                self.assertEqual(report['checks']['text_outline'], expected)
                if expected == 'failed':
                    self.assertEqual(report['status'], 'failed')
                    self.assertEqual(report['text_outline']['issues'][0]['control_guid'], 38)
                code = f"local c = script.object\nc.text = '{word}'\nc.enableOutline = {str(enabled).lower()}"
                binding = [{'range': [6, 7], 'type': 'ClientUITextWindowControl'}]
                result = analyze(code, binding)
                self.assertEqual(result['status'], expected, result['errors'])
                if expected == 'failed':
                    self.assertEqual(result['errors'][0]['reason'], 'text_outline.length')
                    self.assertEqual(result['errors'][0]['line'], 2)
                    self.assertEqual(analyze(code + '\nc.enableOutline = false', binding)['status'], 'passed')
                    self.assertEqual(analyze(code.replace('c.enableOutline = true',
                                                         'if enabled then c.enableOutline = true end'),
                                             binding)['status'], 'passed')

    def test_outline_replay_checks_final_visible_text(self):
        from platform_limits import OUTLINE_CHARACTERS

        path = self.project / 'project.json'
        project = read_json(path)
        project['root']['children'].append({'name': 'Story', 'kind': 'textwindow', 'enableOutline': True})
        write_json(path, project)
        script = self.project / 'button.lua'
        script.write_text(f'''
function OnStart()
    local story = script.object:FindChild("Story")
    story.text = string.rep("🌕", {OUTLINE_CHARACTERS})
    script:RegisterServerSignalHandler("change", function(_, p)
        story.text = story.text .. p[1]
        story.enableOutline = p[2]
    end)
end''', encoding='utf-8')
        spec = read_json(self.spec)
        spec['scripts'][0]['sha256'] = sha_file(script)
        spec['case'] = {'duration': 0.2, 'dt': 0.1, 'events': [
            {'t': 0.1, 'kind': 'serverSend', 'name': 'change', 'params': ['字', False]},
            {'t': 0.2, 'kind': 'serverSend', 'name': 'change', 'params': ['', True]},
        ]}
        write_json(self.spec, spec)
        result = run(self.spec, None, preview=True)
        self.assertEqual(result['status'], 'failed')
        issue, = result['diagnostics']
        self.assertEqual((issue['code'], issue['target'], issue['actual'], issue['time']),
                         ('text_outline.length', 'Story', OUTLINE_CHARACTERS + 1, 0.2))
        self.assertEqual(result['checks']['lua']['status'], 'passed')

    def test_credentials_only_flow_from_server_to_lua(self):
        from miliastra.client.api import analyze
        from lua_host import LuaHost

        for kind in ('PlayerCredential', 'PlayerCredentialList'):
            code = f"local kind=Enum.ParamType.{kind}\ngame.ServerSignal('out'):AddParam(kind, {{}})"
            self.assertEqual(analyze(code)['errors'][0]['reason'], 'credential_client_send')
        with LuaHost('''
function OnStart()
    script:RegisterServerSignalHandler("incoming", function(_, p)
        local credential = game.GetGlobalCustomVariableValue(Enum.CustomVariableEntityType.PlayerSelf, "owner")
        assert(typeof(credential) == 'PlayerCredential' and credential == p[1] and credential == p[2][1])
        assert(credential ~= p[2][2] and tostring(credential) == "PlayerCredential")
        assert(not pcall(function() credential.value = 1 end))
        local out = game.ServerSignal("out")
        assert(not pcall(function() out:AddParam(Enum.ParamType.PlayerCredential, 1) end))
        assert(not pcall(function() out:AddParam(Enum.ParamType.PlayerCredentialList, {}) end))
        assert(not pcall(function() out:AddParam(Enum.ParamType.Int, p[1]) end))
        assert(not pcall(function() out:AddParam(Enum.ParamType.IntList, p[2]) end))
        assert(not pcall(function() out:AddParam(Enum.ParamType.IntList, p[1]) end))
        assert(not pcall(function() out:AddParam(Enum.ParamType.Int, p[2]) end))
        out:AddParam(Enum.ParamType.Int, 42)
        out:SendSignal()
    end)
end''', variables=[{'scope': 'PlayerSelf', 'name': 'owner', 'type': 'Cred', 'value': 'sim:1'}]) as host:
            host.receive('incoming', ['sim:1', ['sim:1', 'sim:2']],
                         [{'type': 'PlayerCredential'}, {'type': 'PlayerCredentialList'}])
            self.assertEqual(host.packets(), [{'name': 'out', 'params': [42], 'types': ['Int']}])
            with self.assertRaisesRegex(ValueError, '玩家凭证'):
                host.receive('incoming', [123], ['Cred'])

    def test_joint_server_keeps_type_of_credentials_with_string_handles(self):
        from joint_simulator import Server, variables_of
        from level_authoring import initial_level
        from miliastra.play.interaction import Credential
        from lua_host import LuaHost

        server = Server(initial_level('credentials'), 1, 1, 0)
        player = server.player(1)
        player.vars['owner'] = Credential(1)
        shown = {}
        with LuaHost('''
function OnStart()
    owner = game.GetGlobalCustomVariableValue(Enum.CustomVariableEntityType.PlayerSelf, "owner")
    script:RegisterServerSignalHandler("example", function(_, args)
        assert(typeof(owner) == "PlayerCredential" and owner == args[1])
        assert(typeof(args[2]) == "string")
        received = true
    end)
end''', variables=variables_of(server, 1, shown)) as host:
            server.world.to_script('example', player, [Credential(1), 'sim:1'])
            (target, name, values, types), = server.packets()
            self.assertEqual(target, 1)
            host.receive(name, values, types)
            self.assertTrue(host.value('received'))
            self.assertFalse(variables_of(server, 1, shown))
            player.vars['owner'] = 'sim:1'
            host.sync_variables(variables_of(server, 1, shown), True)
            self.assertEqual(host.evaluate('return game.GetGlobalCustomVariableValue(Enum.CustomVariableEntityType.PlayerSelf, "owner")'),
                             'sim:1')

    def test_scaled_row_and_mask_keep_their_paint_precision(self):
        path = self.project / 'project.json'
        project = read_json(path)
        project['root']['children'].append({
            'name': 'Mask', 'kind': 'image', 'enableMask': True, 'hideImageWhenMasked': True,
            'sizeDeltaX': 64 * 23, 'sizeDeltaY': 54, 'localScaleX': 1 / 23, 'localScaleY': 1 / 32,
            'anchoredPositionX': -32.123456, 'pivotX': 0, 'children': [
                {'name': 'Row', 'kind': 'textbox', 'fontSize': 32, 'text': '█' * 64,
                 'sizeDeltaX': 64 * 23, 'sizeDeltaY': 54},
                {'name': 'Tick', 'kind': 'image', 'localScaleX': 1 / 256, 'sizeDeltaX': 4096, 'sizeDeltaY': 54},
            ],
        })
        write_json(path, project)
        out = self.root / 'scaled'
        run(self.spec, out, preview=True)
        frame = read_json(out / 'render.json')
        items = {item['name']: item for item in frame['paint']}
        row = items['Row']
        for item in (row, row['clips'][0]):
            self.assertAlmostEqual(item['matrix'][0] * item['box']['width'], 64, places=4)
            self.assertAlmostEqual(item['matrix'][3], -1 / 32)
        self.assertAlmostEqual(items['Tick']['matrix'][0], 1 / (23 * 256))
        self.assertEqual(frame['tree'][0]['children'][-1]['box']['left'], 767.877)

    @staticmethod
    def button_x(at, offset):
        # The 150px button starts centered on the 1600px canvas.
        return {'kind': 'control', 'name': 'Action', 'field': 'left', 'at': at, 'equals': 725 + offset}

    def test_tween_and_sequence_resume_after_paused_frames(self):
        for motion in ('tween', 'game.TweenSequence():Append(tween)'):
            with self.subTest(motion=motion):
                report = self.play_button(f'''
                    local tween = game.Tween(button, {{anchoredPositionX=100}}, 1)
                    local move = {motion}
                    move:SetOnComplete(function() print("done") end):Play()
                    local pause = true
                    button:AddCursorEventListener(Enum.CursorEventType.CursorClick, function()
                        if pause then move:Pause() else move:Resume() end
                        pause = false
                    end)
                ''', events=[{'kind': 'click', 'name': 'Action', 't': t} for t in (0.25, 0.75)],
                    asserts=[self.button_x(t, x) for t, x in [(0.25, 25), (0.75, 25), (1, 50), (1.5, 100), (2, 100)]])
                self.assertEqual([row['time'] for row in report['logs'] if row['text'] == 'done'], [1.5])

    def test_repeating_and_restarting_a_sequence_restore_the_first_position(self):
        for steps in ('seq:Append(a):Append(b)', 'seq:Insert(1,b):Insert(0,a)'):
            with self.subTest(steps=steps):
                self.play_button(f'''
                    local a = game.Tween(button, {{anchoredPositionX=100}}, 1)
                    local b = game.Tween(button, {{anchoredPositionX=200}}, 1)
                    local seq = game.TweenSequence()
                    {steps}
                    seq:SetLoops(2):Play()
                    button:AddCursorEventListener(Enum.CursorEventType.CursorClick, function() seq:Restart() end)
                ''', events=[{'kind': 'click', 'name': 'Action', 't': 4.25}],
                    asserts=[self.button_x(t, x) for t, x in [(1.5, 150), (2.5, 50), (4, 200), (4.25, 0), (4.75, 50)]])


if __name__ == '__main__':
    unittest.main()
