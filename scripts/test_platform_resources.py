"""Regression coverage for resource provenance and the limits in the platform guide."""
import io
import json
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from tempfile import TemporaryDirectory

from authoring_io import sha
from check_resource_sources import CHARACTER_TABLE, EDITOR_LIMITS, LIMIT_ROWS, MODEL_GUIDES, verify_resources
from resource_catalogue import catalogue, main, search


class ResourceTests(unittest.TestCase):
    def test_character_table_rows_and_line_numbers(self):
        # SHA-256 over compact [id, name, source line] tuples in source order,
        # independently of the digest of the whole Markdown file.
        snapshots = {
            '7.1': (124, 'ce7d644f2f3b166df2985cde8de7d345246bdd147cd96c34bfab647c514b968e'),
            '7.2': (126, '786f78a39513de25aaf74a27784c52dc2d6800788f5121cbfa1f6806a01e6717'),
            '7.3': (128, 'fe879daea5529584f9f54ea199372032e15ce9e78a2e0fd855bc269aa2534e2a'),
        }
        for version, expected in snapshots.items():
            with self.subTest(version=version):
                rows = catalogue(version)['resources']
                table = sorted([[r['id'], r['name'], r['source']['source_line']] for r in rows],
                               key=lambda row: row[-1])
                raw = json.dumps(table, ensure_ascii=False, separators=(',', ':')).encode()
                self.assertEqual((len(table), sha(raw)), expected)
                self.assertTrue(all(r['source_version'] == r['requested_version'] == version for r in rows))

    def test_cli_default_and_explicit_older_version(self):
        output = io.StringIO()
        with redirect_stdout(output):
            self.assertEqual(main(['search', '达妮卡']), 0)
        result = json.loads(output.getvalue())
        self.assertEqual(result['requested_version'], '7.3')
        self.assertEqual(result['matches_by_source_version'], {'7.3': 1})
        self.assertEqual(result['resources'][0]['id'], 10000147)
        self.assertEqual(search('7.2', '达妮卡')['matches'], 0)
        with TemporaryDirectory() as root:
            file = Path(root) / 'old.json'
            file.write_text('{"schema":2,"version":"7.2","resources":[]}', encoding='utf-8')
            with self.assertRaisesRegex(ValueError, 'version mismatch'):
                catalogue(extensions=[file])

    def test_historical_observations_have_no_current_write_evidence(self):
        for kind, coverage in [('image', {'7.1': 1543, '7.3': 187}), ('sound', {'7.1': 1997, '7.3': 50}),
                               ('effect', {'7.1': 405, '7.2': 3023})]:
            with self.subTest(kind=kind):
                result = search(resource_type=kind, limit=1)
                self.assertEqual(result['matches_by_source_version'], coverage)
                sample = {'image': '100001', 'sound': '10002', 'effect': '2'}[kind]
                (row,) = search(query=sample, resource_type=kind)['resources']
                self.assertEqual(row['requested_version'], '7.3')
                self.assertEqual(row['source_version'], row['source']['source_version'])
                self.assertEqual(row['applicability'], 'historical_observation')
                self.assertEqual((row['native_write_evidence'], row['host']), ('none', 'not_checked'))
        self.assertEqual(search(query='10019173', resource_type='effect')['matches_by_source_version'], {'7.2': 1})

    def test_model_id_observations_do_not_upgrade_unversioned_metadata(self):
        result = search(resource_type='model')
        self.assertEqual(result['matches_by_source_version'], {'unknown': 2233, '7.3': 197})
        observed = {}
        for row in result['resources']:
            if row['evidence'] == 'third_party_preview':
                self.assertEqual(row['selection'], 'preview_only')
                self.assertIsNone(row['collision']['shape'])
                continue
            self.assertEqual(row['applicability'], 'unversioned_candidate')
            self.assertIsNone(row['source_version'])
            self.assertFalse(row['dimensions_verified'])
            if 'template_id_evidence' in row:
                evidence = row['template_id_evidence']
                self.assertEqual(evidence['source_version'], '7.3')
                self.assertEqual(evidence['scope'], 'static_template_id_only')
                self.assertEqual(len(evidence['samples_sha256']), 3)
                observed[row['id']] = evidence['record_id']
        self.assertEqual(observed, {20001028: 1077936135, 20002270: 1077936136, 20001942: 1077936137})
        (old,) = search('7.2', '20001028', 'model')['resources']
        self.assertNotIn('template_id_evidence', old)


    def test_search_candidates_never_authorize_writes(self):
        for kind, query, ident in [('model', '至冬 铁轨 桥梁', 20003798), ('image', '黑猫', 112064)]:
            by_id = {r['id']: r for r in search('7.3', query, kind)['resources']}
            if 'identity_evidence' in by_id[ident]:
                self.assertEqual(by_id[ident]['applicability'], 'id_for_requested_version')
                self.assertEqual(by_id[ident]['evidence'], 'third_party_id')
            else:
                self.assertEqual(by_id[ident]['applicability'], 'preview_only')
            self.assertEqual(by_id[ident]['native_write_evidence'], 'none')
            self.assertFalse(search('7.2', str(ident), kind)['resources'])
            self.assertFalse(any(row['id'] == ident for row in catalogue(include_model_candidates=True)['resources']))
        images = search(resource_type='image')['resources']
        self.assertEqual(len({r['id'] for r in images}), 1730)
        self.assertEqual(sum('keywords_source' in r for r in images), 35)


class EditorLimitTests(unittest.TestCase):
    def test_reverification_reads_source_rows_and_values(self):
        from platform_limits import EDITOR_ROWS
        rows = [''] * 139
        for number, label, value in EDITOR_ROWS.values():
            rows[number - 1] = f'| {label} | {value} |  |'
        rows[0] = 'guide'
        values = {'graph_nodes': 3000, 'composite_nodes': 5000, 'signals': 99, 'composites': 1000}
        for key, (number, label) in LIMIT_ROWS.items():
            rows[number - 1] = f'| {label} | {values[key]} |  |'
        bodies = {EDITOR_LIMITS: '\n'.join(rows), CHARACTER_TABLE: 'guide\n| 10000002 | 神里绫华 |'}
        for ident, evidence in MODEL_GUIDES.items():
            lines = ['guide'] * max(evidence)
            for line, phrase in evidence.items():
                lines[line - 1] = phrase
            bodies[ident] = '\n'.join(lines)
        briefs = {key: {'source_sha256': sha((text + '\n').encode())} for key, text in bodies.items()}
        index = {
            'documents': {key: {'versions': {'7.3': brief}} for key, brief in briefs.items()},
            'profiles': {'7.3': {'limits': values}},
            'character_ids': {'7.3': {**briefs[CHARACTER_TABLE], 'rows': [[10000002, '神里绫华', 2]]}},
        }
        self.assertEqual(verify_resources(index, bodies), {'editor_limits': 10, 'character_ids': 1})
        values['signals'] += 1
        with self.assertRaisesRegex(ValueError, 'signals'):
            verify_resources(index, bodies)
        values['signals'] -= 1
        index['character_ids']['7.3']['rows'][0][2] = 1
        with self.assertRaisesRegex(ValueError, 'line numbers'):
            verify_resources(index, bodies)

    def test_limits_and_guide_evidence(self):
        from miliastra.native.lint import LIMITS, LIMIT_EVIDENCE

        self.assertEqual(LIMITS, {'game_version': '7.3', 'graph_nodes': 3000, 'composite_nodes': 5000,
                                  'signals': 99, 'composites': 1000})
        self.assertEqual((LIMIT_EVIDENCE['id'], LIMIT_EVIDENCE['source_version']), ('mh74ae9fsg8i', '7.3'))
        self.assertEqual(LIMIT_EVIDENCE['source_sha256'],
                         '3827de2afd91768f91a7b77ed29ede4f97d87ffc534a50d1f3e0dd10588c7cf8')

    def test_composite_limits_count_direct_nodes_even_with_cycles(self):
        from miliastra.native.lint import findings

        graphs = [{'id': 1, 'kind': 'composite', 'name': 'A', 'nodes': 5000, 'calls': [2]},
                  {'id': 2, 'kind': 'composite', 'name': 'B', 'nodes': 5001, 'calls': [1]}]
        for fmt in ('gil', 'gia'):
            report = findings({'format': fmt, 'graphs': graphs, 'signals': [], 'signal_uses': [],
                               'graph_variables': [], 'graph_variable_accesses': []})
            self.assertEqual(report['limits']['graph_nodes']['composite_max'], 5000)
            self.assertEqual(report['limit_evidence']['source_lines']['composite_nodes'], 72)
            (warning,) = [a for a in report['advisories'] if a['type'] == 'composite-node-count-exceeded']
            self.assertEqual((warning['graph'], warning['own_nodes'], warning['max']), (2, 5001, 5000))


if __name__ == '__main__':
    unittest.main()
