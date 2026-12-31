"""Native node coverage, conservative source matching and Graph Code provenance."""
from copy import deepcopy
from pathlib import Path
import unittest

from authoring_io import ProductionInputs, read_json, sha
from graph_language import library
from node_build import metadata
from node_contracts import catalog, node_contracts, reviewed_ports
from node_table import TABLE, nodes
from platform_profiles import CATALOGUE, documents
from prepare_node_review import REVIEW, _classify, _sections, coverage, encode_review, review


class NodeReviewTests(unittest.TestCase):
    def test_manifest_covers_every_native_id_and_only_reviewed_tables(self):
        data = read_json(REVIEW)
        self.assertEqual(encode_review(data), REVIEW.read_bytes())
        self.assertEqual(data['table_sha256'], sha(TABLE.read_bytes()))
        self.assertEqual(set(data['rows']), {str(key) for key in nodes()})
        self.assertEqual((len(data['documents']), data['sections']), (33, 1311))
        self.assertEqual(coverage(data)['by_status'],
                         {'matched': 651, 'partial': 157, 'ambiguous': 6, 'unmatched': 18})
        docs = documents('7.3')
        for ident, row in data['rows'].items():
            detail = reviewed_ports(int(ident), docs)
            self.assertEqual(detail['port_review']['status'], row['status'])
            self.assertEqual('port_evidence' in detail, row['status'] == 'matched')
            for key, start, header, last in row.get('locations', []):
                self.assertEqual(data['documents'][key], docs[key]['source_sha256'])
                self.assertTrue(0 < start < header <= last)
            if row['status'] == 'matched':
                evidence = detail['port_evidence']
                count = len(evidence['documented_inputs']) + len(evidence['documented_outputs'])
                self.assertGreater(count, 0)
                for _, _, header, last in row['locations']:
                    self.assertEqual(last - header, count)
        manual = [data['rows'][str(row['id'])] for row in library()
                  if (row['scope'], row['call']) in node_contracts()]
        self.assertEqual([row['status'] for row in manual], ['matched'] * 13)

    def test_same_title_is_not_enough(self):
        text = ('## **1. 样例**\n\n| **参数类型** | **参数名** | **类型** | **说明** |\n'
                '| 入参 | 左 | 整数 | |\n| 入参 | 右 | 整数 | |\n| 出参 | 合计 | 浮点数 | |\n')
        section, = _sections(text, 'guide')
        node = {'id': 1, 'graphs': ['server'], 'in': [['左', 'Int'], ['右', 'Int']], 'out': [['合计', 'Flt']]}
        candidate = ({'server'}, section)
        self.assertEqual(_classify(node, [candidate])['status'], 'matched')
        for name, value in (('in', list(reversed(node['in']))), ('out', [['合计', 'Int']]),
                            ('in', node['in'] + node['out']), ('out', [])):
            with self.subTest(name=name, value=value):
                self.assertEqual(_classify({**node, name: value}, [candidate])['status'], 'conflict')
        self.assertEqual(_classify(node, [candidate, candidate])['status'], 'ambiguous')
        self.assertEqual(_classify(node, [({'server', 'skill'}, section)])['status'], 'ambiguous')
        self.assertEqual(_classify(node, [({'skill'}, section)])['status'], 'unmatched')
        other, = _sections(text.replace('浮点数', '整数'), 'second')
        self.assertEqual(_classify(node, [candidate, ({'server'}, other)])['status'], 'ambiguous')
        unknown = deepcopy(section)
        unknown['in'][0] = ('', '整数')
        self.assertEqual(_classify(node, [({'server'}, unknown)])['status'], 'partial')

    def test_parser_rejects_corrupt_sources_without_silently_dropping_ports(self):
        with self.assertRaisesRegex(ValueError, 'differs'):
            index = read_json(CATALOGUE)
            review(index, dict.fromkeys(index['documents'], 'modified'))
        with self.assertRaisesRegex(ValueError, 'Missing'):
            _sections('## **1. 样例**\n', 'guide')
        with self.assertRaisesRegex(ValueError, 'Unrecognized'):
            _sections('## **1. 样例**\n| 参数类型 | 参数名 | 类型 | 说明 |\n| 新方向 | 名称 | 整数 | |\n', 'guide')

    def test_lookup_distinguishes_non_callable_rows_and_exact_signatures(self):
        result = catalog('打印字符串', 'server', 1)
        self.assertEqual(result['coverage']['total'], 832)
        self.assertEqual(result['coverage']['graph_code'], len(library()))
        node, = result['nodes']
        self.assertEqual(node['port_evidence']['documented_inputs'], [{'name': '字符串', 'type': '字符串'}])
        self.assertEqual(node['port_review']['references'][0]['parameter_header_line'], 28)
        self.assertNotIn('coverage', catalog('打印字符串', version='7.2'))
        self.assertNotIn('port_evidence', catalog('打印字符串', version='7.2')['nodes'][0])
        for query, expected in (('取余运算', 'partial'), ('双分支', 'ambiguous'), ('200050', 'partial')):
            row = catalog(query, limit=1)['nodes'][0]
            self.assertEqual(row['port_review']['status'], expected)
            self.assertNotIn('port_evidence', row)
        only, = catalog('200046', 'client')['table_only_nodes']
        self.assertFalse(only['graph_code'])
        self.assertNotIn('signature', only)
        self.assertNotIn('table_only_nodes', catalog('200046', 'server'))
        self.assertIn('图类型', only['reason'])
        self.assertIn('图文组模板', catalog('833', 'server')['nodes'][0]['reason'])
        for ident, keyword, ports in ((200124, '信号名', 'inputs'), (300005, '信号名', 'inputs'),
                                      (200160, '结构体名', 'inputs'), (200161, '结构体名', 'outputs'),
                                      (200236, '结构体名', 'inputs'), (200237, '结构体名', 'outputs')):
            item = catalog(str(ident))['nodes'][0]
            self.assertTrue(item['graph_code'])
            self.assertEqual(item['project_binding'], {'keyword': keyword, 'dynamic_ports': ports})
            self.assertIn('*, ' + keyword, item['signature'])
            self.assertIn('project_ports', item['description'])
        self.assertIn('目标玩家', catalog('300005')['nodes'][0]['signature'])

    def test_equal_titles_distinguish_palettes_and_sources(self):
        title = nodes()[200302]['zh']
        result = catalog(title, 'client')
        self.assertEqual(result['matches'], 2)
        normal, creation = result['nodes']
        self.assertEqual((normal['type_id'], creation['type_id']), (200110, 200302))
        self.assertTrue(normal['graph_code'] and creation['graph_code'])
        self.assertTrue(set(normal['graph_categories']).isdisjoint(creation['graph_categories']))
        self.assertEqual(normal['port_review']['reasons'], ['undocumented_enum_slots'])
        self.assertEqual(creation['port_review']['status'], 'matched')
        self.assertEqual(catalog('２００３０２', 'client')['nodes'][0]['port_evidence'], creation['port_evidence'])
        self.assertEqual(catalog('200124')['nodes'][0]['port_review']['reasons'], ['project_defined_ports'])

    def test_graph_code_separates_usage_from_automatic_evidence_and_binds_sources(self):
        code = ('"""\ngraph_id: example\ngraph_type: server\ngraph_name: Example\n"""\n'
                'class Example:\n'
                '    def on_实体创建时(self, 事件源实体, 事件源GUID):\n'
                '        打印字符串(self.game, 字符串="test")\n'
                '        取余运算(self.game, 被模数=8, 模数=3)\n')
        inputs = ProductionInputs()
        result = metadata(Path('example.py'), code, inputs=inputs)
        self.assertEqual({row['call']: row['status'] for row in result['node_reviews']},
                         {'实体创建时': 'matched', '打印字符串': 'matched', '取余运算': 'partial'})
        refs = {row['call']: row for row in result['official_node_references']}
        self.assertEqual(set(refs), {'实体创建时', '打印字符串'})
        self.assertIn('usage', refs['实体创建时'])
        self.assertNotIn('usage', refs['打印字符串'])
        for file in (TABLE, REVIEW, CATALOGUE):
            self.assertEqual(inputs[str(file.resolve())], sha(file.read_bytes()))
