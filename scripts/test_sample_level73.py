"""Use only generated inputs. These tests do not supply CN Windows calibration data."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from level_authoring import initial_level, set_section
from miliastra.native.core import inspect, model
from miliastra.native.level_rules import set_level_settings
from miliastra.native.new_graph import add_graph
from sample_level73 import audit_save, build, calibrate, GRAPH, inspect_sample, sample


class Level73Tests(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.out = Path(directory.name) / 'sample'

    def test_generation_runs_the_new_node_with_sixteen_players(self):
        report = build(self.out)
        self.assertEqual(report, json.loads((self.out / 'report.json').read_bytes()))
        self.assertEqual((self.out / 'check_in.py').read_text(encoding='utf-8'), GRAPH)
        level = self.out / 'level.gil'
        data = level.read_bytes()
        self.assertEqual(data, sample())
        self.assertIn(4551, [instance['generic_type'] for instance in inspect(data)['instances']])
        self.assertEqual(report['origin'], 'generated')
        self.assertEqual(report['counts'], {'factions': 30, 'spawns': 30, 'respawns': 30})
        self.assertEqual(report['simulation'], {'status': 'passed', 'players': 16, 'player_factions': 16,
                                                'starts': 16, 'check_ins': 16})
        self.assertEqual(report['editor_record']['region'], 'OS')
        with self.assertRaises(ValueError):
            build(self.out)
        copy = audit_save(level)
        self.assertEqual(level.read_bytes(), data)
        self.assertEqual(copy['status'], 'failed')
        self.assertFalse(copy['checks']['cn_windows_record'])
        self.assertEqual(copy['origin'], 'identical_to_generated')
        self.assertEqual(copy['editor_import'], 'not_checked')
        self.assertEqual(copy['host'], 'not_checked')
        self.assertEqual(copy['simulation']['status'], 'not_checked')

    def test_static_audit_detects_lost_semantics_without_echoing_user_content(self):
        source = sample()
        changed, _ = set_level_settings(source, {'shared_spawns': True})
        graph, = model(changed)['graphs']
        changed, _ = add_graph(changed, GRAPH.replace('进场校验完成', '内容不可出现在报告里'), replaces=graph['id'])
        path = self.out.with_suffix('.gil')
        path.write_bytes(changed)
        report = audit_save(path)
        self.assertEqual(report['origin'], 'different_payload')
        self.assertEqual(report['status'], 'failed')
        self.assertTrue(report['checks']['native_audit'])
        self.assertFalse(report['checks']['shared_spawns'])
        self.assertFalse(report['checks']['check_in_graph'])
        self.assertNotIn('内容不可出现在报告里', json.dumps(report, ensure_ascii=False))
        self.assertEqual(path.read_bytes(), changed)

    def test_comparison_is_redacted_and_distinguishes_build_from_payload(self):
        from level_authoring import integer, pack
        from level_inventory import container, unique

        # Generated mutations exercise reporting only. They are never installed as evidence.
        source = sample()
        fake = source.replace(b'OSRELWin7.3.0', b'CNRELWin7.3.0')
        header, rows = container(fake)
        name = set_section(fake, 2, b'private-identifier')
        original = pack(b''.join(r[3] for r in reversed(rows)), header[1:4])
        drift = set_section(fake, 38, unique(rows, 38) + integer(999, 1))
        variant = set_section(fake, 10, unique(rows, 10) + integer(999, 1))
        inputs = []
        for n, data in enumerate((source, fake, name, original, drift, variant, variant, b'malformed')):
            path = self.out.parent / f'private-file-{n}.gil'
            path.write_bytes(data)
            inputs.append(path)
        report = calibrate(inputs)
        self.assertEqual(report['status'], 'failed')
        self.assertEqual(report['distinct_matches'], 1)
        results = report['samples']
        self.assertEqual([r['origin'] for r in results[:4]], ['identical_to_generated', 'build_metadata_only',
                                                              'no_sample_sections_changed', 'build_metadata_only'])
        self.assertEqual(results[4]['scene_differences'], ['flags'])
        self.assertIn('sample_scene', results[4]['failed_checks'])
        self.assertEqual(results[5]['scene_differences'], [])
        self.assertEqual(results[6]['duplicate_of'], 6)
        self.assertEqual(results[7]['reason'], 'unreadable_or_incompatible')
        self.assertEqual(report['candidate_builds'][0]['changed_sections'], {'changed/10': [6], 'changed/29': [6]})
        self.assertFalse(report['trusted_baseline_updated'])
        self.assertNotIn('private-', json.dumps(report))
        self.assertEqual(inputs[2].read_bytes(), name)
        self.assertEqual(report['host'], 'not_checked')
        self.assertEqual(report['editor_import'], 'not_checked')

    def test_unrelated_or_inconsistent_files_cannot_pass(self):
        source = sample()
        other = initial_level('unused', platform_version='7.3')
        report = inspect_sample(other, source)
        self.assertEqual(report['status'], 'failed')
        self.assertFalse(report['checks']['player_mounts'])
        self.assertFalse(report['checks']['check_in_graph'])
        self.assertFalse(report['checks']['factions'])
        for bad in (set_section(source, 43, b'7.2.0'), initial_level('old', platform_version='7.2')):
            with self.assertRaises(ValueError):
                inspect_sample(bad, source)


if __name__ == '__main__':
    unittest.main()
