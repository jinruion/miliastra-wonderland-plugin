"""Platform selection through game, scene and native level generation."""
import tempfile
import unittest
from pathlib import Path

from authoring_io import read_json, write_json
from game_build import expand
from level_authoring import check_editor_version, compile_spec
from level_inventory import container, fields, unique
from scene_authoring import build, scene_spec


class SceneTargetTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.game = self.root / 'game.json'
        self.scene = self.root / 'layout.json'

    def test_build_pairs_and_cache_are_target_specific(self):
        targets = {
            '7.3': (b'OSRELWin7.3.0', b'49816948', b'50108615', b'50111167', b'50111167'),
            '7.2': (b'CNRELWin7.2.0', b'49008628', b'49530578', b'49684090', b'49419538'),
        }
        for explicit in (None, '7.2', '7.3', '7.2'):
            version = explicit or '7.3'
            spec = {'schema': 'miliastra-level-spec/v1'}
            if explicit:
                spec['platform_version'] = explicit
            data, report = compile_spec(spec, self.root)
            check_editor_version(data)
            _, root = container(data)
            self.assertEqual([f[:3] for f in fields(unique(root, 29))],
                             [(i, 2, b) for i, b in enumerate(targets[version], 1)])
            self.assertEqual(unique(root, 43), f'{version}.0'.encode())
            self.assertEqual(report['platform_version'], version)
            self.assertEqual(report['editor_build'], targets[version][0].decode())
            self.assertFalse(report['playable_level_verified'])

    def test_scene_output_uses_selected_target(self):
        for target in ('7.3', '7.2'):
            layout = {'schema': 1, 'mode': 'beyond', 'objects': [
                {'key': 'step', 'name': '台阶', 'shape': 'cube', 'position_m': [2, 0, 2]}]}
            if target == '7.2':
                layout['version'] = target
            write_json(self.scene, layout)
            out = self.root / target
            result = build(self.scene, out)
            self.assertEqual(result['version'], target)
            self.assertEqual(result['checks']['readback'], 'passed')
            self.assertEqual(read_json(out / 'scene-resources.json')['version'], target)
            self.assertEqual(read_json(out / 'scene.json')['version'], target)
            self.assertIn(f'{target} 超限模式', (out / 'IMPORT.md').read_text(encoding='utf-8'))

    def test_external_layout_and_legacy_baseline_survive_rebuild(self):
        game = {'schema': 'miliastra-game/v1', 'name': '旧场景'}
        write_json(self.scene, {'schema': 1, 'mode': 'beyond', 'version': '7.2', 'objects': []})
        write_json(self.game, {**game, 'scene': self.scene.name})
        old = self.root / 'old'
        expand(self.game, old)
        write_json(self.game, game)  # earlier descriptions omitted the target
        expand(self.game, self.root / 'update', old)
        expand(old / 'game.json', self.root / 'rebuild')
        expand(self.game, self.root / 'fresh')
        for name in ('old', 'update', 'rebuild', 'fresh'):
            folder = self.root / name
            version = '7.3' if name == 'fresh' else '7.2'
            self.assertEqual(read_json(folder / 'scene.json')['version'], version)
            self.assertEqual(read_json(folder / 'game.json')['scene']['version'], version)
            self.assertEqual(read_json(folder / 'level.json')['platform_version'], version)

    def test_invalid_versions_and_modes_are_not_coerced(self):
        for version in ('7.1', '7.4', 7.3, None, []):
            with self.subTest(version=version), self.assertRaises(ValueError):
                compile_spec({'schema': 'miliastra-level-spec/v1', 'platform_version': version}, self.root)
            write_json(self.scene, {'schema': 1, 'version': version, 'mode': 'beyond', 'objects': []})
            with self.subTest(version=version), self.assertRaises(ValueError):
                scene_spec(self.scene)
        write_json(self.scene, {'schema': 1, 'mode': 'classic', 'objects': []})
        with self.assertRaisesRegex(ValueError, '超限'):
            scene_spec(self.scene)

    def test_existing_level_retains_exact_build_across_read_and_update(self):
        from game_read import read
        from game_update import update
        from level_authoring import msg, set_section

        raw, _ = compile_spec({'schema': 'miliastra-level-spec/v1', 'platform_version': '7.2'}, self.root)
        # A distinct build detects accidental regeneration even when the target stays 7.2.
        raw = set_section(raw, 29, msg(1, b'CNRELWin7.2.0') + msg(2, b'test-build'))
        old, before, after = self.root / 'old.gil', self.root / 'before', self.root / 'after'
        old.write_bytes(raw)
        self.assertEqual(read(old, before)['platform_version'], '7.2')
        path = before / 'source/game.json'
        game = read_json(path)
        self.assertEqual(game['scene']['version'], '7.2')
        game.setdefault('players', {}).setdefault('variables', []).append({'name': 'score', 'type': 'integer'})
        write_json(path, game)
        update(path, before, after)
        result = (after / 'level/level.gil').read_bytes()
        self.assertNotEqual(result, raw)
        for field in (29, 43):
            self.assertEqual(unique(container(raw)[1], field), unique(container(result)[1], field))

    def test_read_and_update_do_not_promote_old_or_incomplete_levels(self):
        from game_read import read
        from game_update import update, UpdateRefused
        from level_authoring import initial_level, msg, set_section

        current = self.root / 'current.gil'
        current.write_bytes(initial_level('fresh'))
        old = set_section(initial_level('old'), 29, msg(1, b'CNRELWin7.1.0'))
        for suffix, value, version in (('legacy', b'7.1.0', '7.1'), ('unknown', b'', None)):
            with self.subTest(version=version):
                sample = self.root / (suffix + '.gil')
                raw = set_section(old, 43, value)
                sample.write_bytes(raw)
                before, after = self.root / suffix, self.root / (suffix + '-after')
                self.assertEqual(read(sample, before).get('platform_version'), version)
                path = before / 'source/game.json'
                game = read_json(path)
                self.assertEqual(game['scene']['version'], version)
                game.setdefault('players', {}).setdefault('variables', []).append({'name': 'score', 'type': 'integer'})
                write_json(path, game)
                with self.assertRaisesRegex(UpdateRefused, '平台版本不一致'):
                    update(path, before, after, base=current)
                self.assertFalse(after.exists())
                update(path, before, after)
                self.assertEqual(read_json(after / 'source/game.json')['scene']['version'], version)
                self.assertEqual(read_json(after / 'source/scene.json')['version'], version)
                self.assertEqual(read_json(after / 'source/level.json')['platform_version'], version)
                result = (after / 'level/level.gil').read_bytes()
                for field in (29, 43):
                    self.assertEqual(unique(container(raw)[1], field), unique(container(result)[1], field))

    def test_incomplete_or_ambiguous_versions_cannot_verify_a_model(self):
        from level_authoring import editor_record, initial_level, msg, set_section
        from miliastra.native.scene import static_objects

        raw = initial_level('current')
        for invalid in (set_section(raw, 43, b''), set_section(raw, 29, b''),
                        set_section(raw, 29, msg(1, b'CNRELWin17.3.0'))):
            self.assertEqual(editor_record(invalid), {})
            with self.assertRaisesRegex(ValueError, '版本号不一致'):
                check_editor_version(invalid)
            with self.assertRaisesRegex(ValueError, 'GIL 样本版本'):
                static_objects(invalid, version='7.3')

    def test_native_catalogue_checks_the_saved_version_even_after_relabelling(self):
        from level_authoring import initial_level
        from miliastra.native.scene_edits import place_generated_objects
        from resource_catalogue import catalogue
        from scene_authoring import capture_catalogue

        obj = {'name': '梁', 'template_id': 20001038, 'position_m': [4, 0, 0],
               'rotation_deg': [0, 90, 0], 'scale': [1, 1, 8]}
        raw, _ = place_generated_objects(initial_level('sample', platform_version='7.2'), [obj])
        sample, models = self.root / 'old.gil', self.root / 'models.json'
        sample.write_bytes(raw)
        with self.assertRaisesRegex(ValueError, 'GIL 样本版本'):
            capture_catalogue(sample, models, '7.3', 'beyond')
        capture_catalogue(sample, models, '7.2', 'beyond')
        resources = catalogue('7.2', [models])['resources']
        self.assertIn(obj['template_id'], [r['id'] for r in resources if r['type'] == 'model'])
        write_json(models, {**read_json(models), 'version': '7.3'})
        with self.assertRaisesRegex(ValueError, 'GIL 样本版本'):
            catalogue('7.3', [models])
