"""Actionable checks must preserve the original findings and leave the project untouched."""
import asyncio
from contextlib import redirect_stdout
import io
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from authoring_io import write_json
from graph_validation import check as graph_check
from miliastra.mcp.bridge import Bridge
from miliastra.native.core import audit_model
from miliastra.native.lint import findings
from platform_profiles import check
from project_diagnosis import diagnose, main
from resource_catalogue import check as resource_check
from test_node_table import GRAPH, edge, level, node, pin


class AdviceTests(unittest.TestCase):
    def test_graph_code_shows_ports_at_the_actual_line(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / 'example.py'
            for call, hint in (('打印字符串(self.game, 字符=1)', '字符串（字符串）'),
                               ('打印字符串(self.game, 字符串=1)', '字符串（字符串）'),
                               ('目标 = 创建实体(self.game, 目标GUID=42)', '单独写成一行')):
                code = GRAPH.format(scope='server', category='server', name='Example',
                                    event='实体创建时(self, 事件源实体, 事件源GUID)', body='        ' + call + '\n        return')
                path.write_text(code, encoding='utf-8')
                report = graph_check(path)
                self.assertEqual(report['status'], 'failed')
                issue, = report['diagnostics']
                self.assertIn(hint, issue['advice'])
                self.assertIn(call, code.splitlines()[issue['line'] - 1])
                self.assertEqual(path.read_text(encoding='utf-8'), code)

    def test_native_wiring_advice_points_to_the_actual_issue(self):
        raw = level({1: node(1, 73), 2: node(2, 818, pin(3, 0, 1, link=edge(111, 4)))})
        report = audit_model(raw, 'test')
        self.assertEqual(report['status'], 'failed')
        hint, = report['advice']
        self.assertEqual(hint['node'], 2)
        self.assertIn('111', hint['action'])
        self.assertEqual(report[hint['group']][hint['index']]['error'], 'dangling edge')

    def test_movers_retain_document_conflict_and_name_exact_slots(self):
        config = {'schema': 2, 'mode': 'beyond', 'objects': [
            {'id': 'platform', 'kind': 'movers', 'active': ['linear', 'point', 'rotation']}]}
        for version, expected in (('7.1', 'not_checked'), ('7.3', 'failed')):
            result = check({**config, 'version': version})
            self.assertEqual(result['status'], expected)
            problem, = [row for row in result['checks'] if row['status'] != 'passed']
            self.assertEqual(problem['object'], 'platform')
            self.assertIn('active[1]（point）', problem['advice'])
            self.assertIn('active[2]（rotation）', problem['advice'])
            self.assertEqual('不一致' in problem['advice'], version == '7.1')

    def test_expansion_estimate_and_declared_capacity_have_distinct_basis(self):
        result = check({'schema': 2, 'mode': 'beyond', 'objects': [
            {'id': 'level', 'kind': 'level_capacity', 'players': 19, 'factions': 30,
             'spawn_points': None, 'revive_points': None}]})
        issue, clean = result['checks']
        self.assertIn('至少减少 3', issue['advice'])
        self.assertNotIn('advice', clean)
        graph = {'id': 8, 'name': 'A', 'kind': 'ordinary', 'nodes': 3002, 'calls': []}
        report = findings({'format': 'gia', 'graphs': [graph], 'signals': [], 'signal_uses': [],
                           'graph_variables': [], 'graph_variable_accesses': []})
        warning, = report['advisories']
        self.assertIn('估算', warning['advice'])
        self.assertIn('超出上限 2 个', warning['advice'])

    def test_resource_id_check_keeps_mode_and_never_substitutes_an_id(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / 'resources.json'
            spec = {'schema': 2, 'version': '7.3', 'mode': 'beyond',
                    'uses': [{'type': 'character', 'id': 10000002}, {'type': 'image', 'id': 805002}]}
            write_json(path, spec)
            before = path.read_bytes()
            report = resource_check(path)
            self.assertEqual(report['status'], 'failed')
            self.assertEqual([row['id'] for row in report['advice']], [10000002, 805002])
            self.assertIn('classic', report['advice'][0]['action'])
            self.assertIn('核验目录中没有 image 805002', report['advice'][1]['action'])
            self.assertEqual(report, diagnose(path))
            text = io.StringIO()
            with redirect_stdout(text):
                self.assertEqual(main([str(path), '--format', 'text']), 2)
            self.assertIn('805002', text.getvalue())
            self.assertEqual(path.read_bytes(), before)
            self.assertEqual(list(path.parent.iterdir()), [path])

    def test_mcp_diagnose_reports_the_same_resource_advice(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / 'resources.json'
            write_json(path, {'schema': 2, 'version': '7.3', 'mode': 'beyond',
                              'uses': [{'type': 'image', 'id': 805002}]})
            response = asyncio.run(Bridge(directory, directory).call('diagnose', {'spec': str(path)}))
            self.assertEqual(response['result']['advice'], resource_check(path)['advice'])
            self.assertEqual(list(path.parent.iterdir()), [path])
