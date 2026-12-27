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
