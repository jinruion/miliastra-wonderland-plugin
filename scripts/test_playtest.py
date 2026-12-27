"""Playback over the real software worker. No UI automation or native game required."""
import asyncio
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from authoring_io import PLUGIN, read_json, sha_file, write_json
from client_preview import run
from playtest_session import _digest, read_recording


class RecordingTests(unittest.TestCase):
    def test_invalid_recording_is_rejected(self):
        with tempfile.TemporaryDirectory() as td:
            file = Path(td) / 'recording.json'
            binding = {'kind': 'project', 'runtime_sha256': 'b'*64, 'spec_sha256': 'a'*64,
                       'artifact_sha256': 'c'*64}
            data = {'format': 'miliastra-playtest', 'schema': 1, 'binding': binding,
                    'timeline': {'canvas': {'id': 'pc-16-9', 'width': 1600, 'height': 900},
                                 'case': {'format': 'qxqy-autotest', 'version': 1, 'asserts': [],
                                          'events': [], 'playerCount': 1, 'duration': 0},
                                 'points': [{'kind': k, 'event': 0, 'note': None, 'paint': '0'*64, 'image': None,
                                             'frame': 0, 'at': 0, 'pointer': None, 'recent_logs': [], 'text_sha256': 'f'*64,
                                             'changes': [], 'change_count': 0}
                                            for k in ('start', 'end')], 'batches': [[0, 0, None]]}}
            write_json(file, {**data, 'checksum': _digest(data)})
            self.assertEqual(read_recording(file, binding, False)[1], sha_file(file))
            for changes in [
                {'case': {**data['timeline']['case'], 'asserts': [{'kind': 'lua', 'source': 'invalid'}]}},
                {'batches': [[0, 1, None]]},
                {'batches': [[-1, 0, None]]},
                {'points': []},
                {'points': [{**p, 'image': '../outside'} for p in data['timeline']['points']]},
                {'points': [{**p, 'pointer': 'bad'} for p in data['timeline']['points']]},
                {'points': [{**p, 'at': -1} for p in data['timeline']['points']]},
                {'case': {**data['timeline']['case'], 'steps': []}},
            ]:
                changed = {**data, 'timeline': {**data['timeline'], **changes}}
                write_json(file, {**changed, 'checksum': _digest(changed)})
                with self.assertRaises(ValueError):
                    read_recording(file, binding, True)
            write_json(file, {**data, 'checksum': 'wrong'})
            with self.assertRaisesRegex(ValueError, '校验值'):
                read_recording(file, binding, False)


class SoftwarePlaytestTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory(prefix='mw-play-')
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.project = self.root / '界面'
        shutil.copytree(PLUGIN / 'samples/screen-button', self.project)
        self.spec = self.project / 'preview.json'
        self.recorded = self.project / '记录'
        self.recording = self.recorded / 'recording.json'
        self.output = self.root / 'outputs'
        self.output.mkdir()

    def capture(self, chunks):
        def play(command, env, *, record):
            lines = ''.join(json.dumps(request) + '\n' for request in chunks)
            proc = subprocess.run(command, input=lines, capture_output=True, encoding='utf-8',
                                  env=env, timeout=30)
            self.assertEqual(proc.returncode, 0, proc.stderr)
            self.assertEqual(json.loads(proc.stdout.splitlines()[-1]), {'saved': True})
            return record, False

        with patch('preview_player.play_window', play):
            return run(self.spec, None, preview=True, interactive=True, record=self.recorded)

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
        out = self.output / 'scaled'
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

    def test_same_tick_drag_mark_and_exact_replay(self):
        comment = '位置 </script><script>throw Error()</script>'
        receipt = self.capture([
            {'start': True, 'events': []},
            {'events': [['down', 800, 450], ['up', 800, 450]], 'note': comment},
            {'events': [['down', 800, 450], ['move', 830, 459]]},
            {'events': [['up', 900, 499]], 'save': True},
        ])
        self.assertEqual(receipt['status'], 'closed')
        self.assertEqual(receipt['recording_sha256'], sha_file(self.recording))
        self.assertEqual(receipt['event_count'], 5)
        self.assertEqual(receipt['mark_count'], 1)
        self.assertEqual(receipt['release_count'], 2)
        self.assertEqual(receipt['gameplay'], 'not_checked')
        self.assertNotIn(comment, (self.recorded / 'review.html').read_text(encoding='utf-8'))
        case = read_json(self.recorded / 'case.json')
        self.assertEqual(case['asserts'], [])
        self.assertEqual(case['events'][0]['t'], case['events'][1]['t'])
        report = read_json(self.recorded / 'review.json')
        self.assertEqual(report['format'], 'miliastra-playtest-review')
        self.assertEqual(report['points'][1]['recent_logs'][-1]['text'], 'Button clicked')
        self.assertEqual(report['points'][1]['pointer']['down']['control']['name'], 'Action')
        self.assertEqual(report['points'][2]['note'], comment)
        self.assertEqual(report['points'][3]['pointer']['x'], 900)
        target = self.output / 'again'
        rerun = run(self.spec, target, preview=True, recording=self.recording)
        self.assertEqual(rerun['difference_count'], 0)
        self.assertEqual(rerun['recording_sha256'], receipt['recording_sha256'])
        self.assertEqual(rerun['original_recording_sha256'], receipt['recording_sha256'])
        self.assertEqual((rerun['host'], rerun['editor']), ('not_checked', 'not_checked'))
        with self.assertRaises(ValueError):
            run(self.spec, target, preview=True, recording=self.recording)

    def test_canvas_change_is_rejected_even_for_comparison(self):
        self.capture([{'events': [], 'start': True}, {'events': [], 'save': True}])
        path = self.project / 'project.json'
        write_json(path, {**read_json(path), 'canvas': {'id': 'mobile-16-9', 'width': 1600, 'height': 900}})
        target = self.output / 'compare'
        with self.assertRaisesRegex(ValueError, '画布'):
            run(self.spec, target, preview=True, recording=self.recording, compare=True)
        self.assertFalse(target.exists())

    def test_text_can_change_without_any_pixels_changing(self):
        from level_authoring import compile_spec

        def build(value):
            script = self.project / 'label.lua'
            script.write_text(f'''function OnStart()
                local label = game.InstantiateClientUIControl(TEMPLATES.Caption, script.object)
                label.name = "ShortLabel"
                label:SetSizeDelta(250, 8)
                label:SetActive(true)
                label:SetVisible(true)
                label.adaptiveFontSize = false
                label.fontSize = 36
                label.text = "{value}"
            end''', encoding='utf-8')
            raw, bindings = compile_spec({
                'schema': 'miliastra-level-spec/v1', 'id': 'label', 'root_script': script.name,
                'scripts': [{'name': script.name, 'source': script.name, 'templates_as': 'TEMPLATES'}],
                'templates': [{'name': 'Caption', 'kind': 'text', 'size': [250, 8]}],
            }, self.project)
            level = self.project / 'level.gil'
            level.write_bytes(raw)
            mount = {'source': level.name, 'sha256': sha_file(level)}
            root = bindings['root_guid']
            write_json(self.spec, {'schema': 2, 'case': {},
                                  'gil': {**mount, 'canvas': 'pc-16-9', 'root_guid': root},
                                  'scripts': [{**mount, 'mapping': script.name, 'control_guid': root, 'path': 'label'}]})

        build('1')
        self.capture([{'start': True, 'events': []}, {'save': True, 'events': []}])
        build('3')
        result = run(self.spec, self.output / 'text', preview=True, recording=self.recording, compare=True)
        self.assertEqual(result['first_difference']['fields'], ['control_text'])
        self.assertEqual(result['original']['image'], result['observation']['image'])
        self.assertTrue(result['observation']['changes'][0]['no_visible_lines'])

    def test_unrecorded_and_discarded_sessions_have_no_output(self):
        with patch('preview_player.play_window', return_value=None):
            for record in (None, self.recorded):
                result = run(self.spec, None, preview=True, interactive=True, record=record)
                self.assertNotIn('recording', result)
                self.assertFalse(self.recorded.exists())

    def test_mcp_rejects_stale_build_and_compares_same_input(self):
        from mcp import Client, StdioServerParameters
        self.capture([{'events': [], 'start': True},
                      {'events': [['down', 800, 450], ['up', 800, 450]], 'save': True}])
        path = self.project / 'project.json'
        scene = read_json(path)
        scene['root']['children'][0]['anchoredPositionX'] = 300
        write_json(path, scene)
        server = StdioServerParameters(
            command=sys.executable,
            args=['-B', '-X', 'utf8', str(PLUGIN / 'scripts/qianxing.py'), 'mcp', 'serve',
                  '--project', str(self.project), '--output-root', str(self.output)],
            env={**os.environ, 'MILIASTRA_WONDERLAND_PLUGIN_DATA': str(self.root / 'data')},
        )

        async def exercise():
            async with Client(server) as client:
                args = {'spec': self.spec.name, 'sha256': sha_file(self.spec), 'preview': True,
                        'recording': str(self.recording), 'recording_sha256': sha_file(self.recording),
                        'output': '对照'}
                for invalid in ({}, {'recording_sha256': '0'*64}, {'preview': False},
                                {'recording': str(self.root / 'outside.json')}):
                    result = await client.call_tool('simulate', {**args, **invalid})
                    if invalid:
                        self.assertTrue(result.is_error, result)
                    else:
                        self.assertEqual(result.structured_content['status'], 'failed', result)
                        self.assertIn('--compare', result.structured_content['error'])
                    self.assertFalse((self.output / '对照').exists())
                outcome = await client.call_tool('simulate', {**args, 'compare': True})
                response = outcome.structured_content
                self.assertEqual(response['status'], 'passed', response)
                self.assertEqual(sum(block.type == 'image' for block in outcome.content), 2)
                self.assertIn('首处差异', outcome.content[-2].text)
                self.assertIn('picture', response['result']['first_difference']['fields'])
                self.assertEqual(response['result']['first_target_difference']['index'], 1)
                changes = read_json(self.output / '对照/review.json')['differences']
                self.assertTrue(any('pressed_control' in d['fields'] for d in changes))
                self.assertNotIn('qianxing-mcp-', json.dumps(response))
                self.assertEqual(response['outputs_sha256']['review.html'],
                                 sha_file(self.output / '对照/review.html'))
        asyncio.run(exercise())


if __name__ == '__main__':
    unittest.main()
