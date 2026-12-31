"""Offline regression tests for the automatic guide and editor review."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from authoring_io import read_json
from editor_comparison import compare_editor
from level_authoring import initial_level, set_section
import platform_maintenance as maintenance


class MaintenanceTests(unittest.TestCase):
    def test_official_coverage_and_queue(self):
        result = maintenance.report()
        self.assertEqual(result['documents'], 226)
        self.assertEqual(result['official_ids_and_titles'], result['documents'])
        self.assertEqual(result['documents_by_source']['7.3'], {'7.3': 226})
        self.assertEqual(result['pending']['conflicting_documents'], ['mhlgj60615uw'])
        self.assertEqual(result['resource_evidence']['icon_ids_7_3'], 8)
        self.assertEqual(result['resource_evidence']['measured_model_bounds'], 185)
        self.assertEqual(len(result['pending']['model_size_delta_over_1mm']), 16)
        self.assertEqual(result['resource_evidence']['model_size_comparison'], {
            'within_1mm': 152, 'different': 14, 'matches_including_origin': 2, 'no_catalogue_size': 17})
        review = result['pending']['model_size_review']
        self.assertEqual([r['id'] for r in review if r['comparison'] == 'matches_including_origin'],
                         [20002072, 20002463])
        self.assertEqual(result['resource_evidence']['image_version'], '7.1')
        self.assertIsNone(result['resource_evidence']['ui_effect_version'])
        self.assertEqual(result['client_api']['declared_signature'], 155)
        counts = result['nodes']['by_status']
        self.assertEqual(result['nodes']['total'], 832)
        self.assertEqual((result['nodes']['graph_code'], len(result['nodes']['query_only'])), (814, 18))
        self.assertTrue(all(result['nodes']['query_only_reasons'].values()))
        self.assertIn('消息队列', result['nodes']['query_only_reasons']['833'])
        self.assertEqual(result['media_review']['image']['ids'], 1730)
        self.assertEqual(result['person_actions'], 632)
        self.assertEqual(sum(map(len, result['pending']['nodes'].values())), 832 - counts['matched'])
        self.assertEqual(result['editor']['CNRELWin7.3.0'], 0)
        for row in read_json(maintenance.OFFICIAL_INDEX)['documents'].values():
            for name in ('text', 'headings'):
                self.assertRegex(row[name], r'^[a-f0-9]{64}$')

    def test_snapshot_tracks_guide_node_and_resource_updates(self):
        from knowledge import difference, snapshot

        data = snapshot()
        records = data['records']
        keys = {'official_guide': 'mhtakr07vej4', 'node_review': '4553', 'resource_evidence': 'icon/10001',
                'model_observations': '7.3/20001028/solid', 'native_format': '7.3/section/54',
                'model_bounds': '10005010'}
        self.assertIn('老人/8/点头', records['person_actions'])
        self.assertEqual(len([k for k in records['media_review'] if k.startswith('image/')]), 1730)
        self.assertIn('effect/10002015', records['media_review'])
        self.assertIn('ui_effect/10002015', records['media_review'])
        self.assertIn('sound/51097', records['resource_evidence'])
        self.assertIn('ui_effect/10001001', records['resource_evidence'])
        with TemporaryDirectory() as tmp:
            before, after = Path(tmp) / 'before.json', Path(tmp) / 'after.json'
            before.write_text(json.dumps(data), encoding='utf-8')
            for name, key in keys.items():
                self.assertIn(key, records[name])
                records[name][key] = ['modified']
            after.write_text(json.dumps(data), encoding='utf-8')
            changes = difference(before, after)['record_changes']
        self.assertEqual({k: v['changed'] for k, v in changes.items()}, {k: [v] for k, v in keys.items()})

    def test_official_text_change_without_timestamp(self):
        row = dict(real_id='a', path_id='a', title='A', doc_type='document', children=[], updated_at='v1')
        before, after = [maintenance.official_index([row], {'a': value}, {'a': []}) for value in ('old', 'new')]
        self.assertEqual(maintenance.delta(before, after)['modified'], ['a'])
        self.assertNotIn('old', json.dumps(before))
        with self.assertRaises(ValueError):
            maintenance.official_index([row, row], {'a': 'old'}, {'a': []})

    def test_member_changes_and_unrecognised_layout(self):
        def api(args, field, event, enum):
            return {maintenance.API: {'sha256': args, 'original': (
                f'## 1.Widget\n|Run({args})|boolean|return|\n|{field}|int|只读|field|\n'
                f'## 2.脚本生命周期\n|OnReady({event})|无|event|\n'
                f'## 3.Enum\n|Enum.Mode|{enum}|description|\n')}}
        a = api('x', 'old', '', 'A')
        b = api('y', 'new', 'dt', 'B')
        result = maintenance.mirror_diff(a, b)
        self.assertEqual(result['documents']['modified'], [maintenance.API])
        self.assertEqual(result['client_api']['added'], ['field/Widget.new'])
        self.assertEqual(result['client_api']['removed'], ['field/Widget.old'])
        self.assertEqual(result['client_api']['modified'],
                         ['callback/OnReady', 'enum/Enum.Mode', 'method/Widget.Run'])
        b[maintenance.API]['original'] = 'unrecognised format'
        self.assertEqual(maintenance.mirror_diff(a, b)['client_api']['status'], 'unparsed')

    def test_tween_marker_moved_but_permission_stays_the_same(self):
        old = '## 1.Progress\n|fillAmount|number|读写、Tweenable|进度|'
        new = '## 1.Progress\n|fillAmount|number|读写|进度 Tweenable|'
        self.assertEqual(maintenance._api_tables(old.splitlines())[1], maintenance._api_tables(new.splitlines())[1])

    def test_upstream_nodes_and_impact(self):
        common = {'formatVersion': 2, 'enums': {'1': {}}, 'kernels': {'1': {}}}
        diff = maintenance.node_diff({**common, 'nodes': {'1': ['int'], '2': []}},
                                     {**common, 'nodes': {'1': ['float'], '3': []}})
        self.assertEqual(diff['nodes'], {'added': ['3'], 'removed': ['2'], 'modified': ['1']})
        tests = maintenance.impact({maintenance.API, 'mh74ae9fsg8i', 'mhnmcmipncrg'}, nodes=True)
        self.assertEqual(set(tests), {'client_ui', 'level', 'resources', 'graph', 'scene', 'knowledge', 'examples'})
        for modules in tests.values():
            for module in modules:
                self.assertTrue(Path(__file__).with_name(module + '.py').is_file())

    def test_resource_index_changed_independently_of_project_head(self):
        with patch.object(maintenance, 'fetch', return_value=json.dumps({'type': 'file', 'sha': 'a' * 40})):
            self.assertTrue(maintenance.resource_revision('image')['modified'])
        self.assertIn('resources', maintenance.impact([], resources=True))

    @patch.object(maintenance, 'resource_revision', return_value={'modified': False})
    def test_failure_does_not_hide_other_sources(self, _revision):
        with TemporaryDirectory() as tmp, patch.object(maintenance, 'pinned', return_value={}), \
                patch.object(maintenance, 'fetch', return_value=b'{}'), \
                patch.object(maintenance, 'official_index', side_effect=ValueError), \
                patch.object(maintenance, 'revision', side_effect=[maintenance.COMMITS['7.3'], OSError()]), \
                patch.object(maintenance, 'snapshot', return_value={}):
            result = maintenance.online(Path(tmp))
            self.assertEqual(result['pending']['source_errors'],
                             {'official': 'ValueError', 'miliastra-search': 'OSError', 'media': 'KeyError'})
            self.assertEqual(result['upstream']['mirror']['documents']['modified'], [])

    def test_editor_report_does_not_overwrite_input(self):
        from contextlib import redirect_stderr
        from io import StringIO
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / 'input.gil'
            path.write_bytes(b'original')
            alias = Path(tmp) / 'report.json'
            alias.hardlink_to(path)
            for dest in (path, alias, Path(tmp) / 'other.GIA'):
                args = ['review', '--editor-save', str(path), '--out', str(dest)]
                with patch('sys.argv', args), redirect_stderr(StringIO()), self.assertRaises(SystemExit) as stop:
                    maintenance.main()
                self.assertEqual(stop.exception.code, 2)
                self.assertEqual(path.read_bytes(), b'original')

    def test_editor_probe_only_reports_structural_facts(self):
        data = initial_level('private-level-name')
        result = compare_editor(data)
        self.assertTrue(result['same_build'])
        self.assertEqual(result['scene']['differences'], [])
        self.assertEqual(result['seats'], 16)
        self.assertNotIn('private-level-name', json.dumps(result))
        # Synthetic marker to exercise the comparison path only. Never use it as a CN baseline.
        other = compare_editor(data.replace(b'OSRELWin7.3.0', b'CNRELWin7.3.0'))
        self.assertEqual(other['region'], 'CN')
        self.assertFalse(other['same_build'])
        with self.assertRaises(ValueError):
            compare_editor(set_section(data, 43, b'7.2.0'))
        with self.assertRaises(ValueError):
            compare_editor(initial_level('old', platform_version='7.2'))
