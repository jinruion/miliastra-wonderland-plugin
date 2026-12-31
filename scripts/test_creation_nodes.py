"""Exercise every new palette signature against the actual Graph Code writer and reader."""
import unittest

from graph_language import assembly, library, port_names
from miliastra.native.core import audit, get, model, ref
from miliastra.native.graph_edit import edit
from miliastra.native.graph_file import write
from miliastra.native.graph_words import Words
from miliastra.native.new_graph import add_graph
from node_build import EMPTY, metadata
from node_table import enum_values, nodes
from test_node_table import GRAPH


def literal(token):
    if token.startswith('E<'):
        return repr(next(iter(enum_values(token).values())))
    return {'Bol': 'True', 'Flt': '1.0', 'Int': '1', 'Str': '"test"', 'Vec': '(0.0, 1.0, 2.0)',
            'Cfg': '配置ID(1)', 'Fct': '阵营(1)', 'R<T>': '1', 'R<K>': '1', 'R<V>': '1',
            'L<R<T>>': '[1]', 'L<R<K>>': '[1]', 'L<R<V>>': '[1]', 'D<R<K>,R<V>>': '{1: 1}',
            'L<Enum>': 'None', 'Ety': 'None'}[token]


def statement(ident, call):
    row = nodes()[ident]
    custom = {
        200126: 'pass',
        200173: 'out: "整数" = 获取自定义变量(self.game, 目标实体="仇恨目标", 变量名="键")',
        200178: 'out = 枚举匹配(self.game, 枚举1="造物", 枚举2="造物", 类型="枚举200015")',
        200189: 'out: "字符串" = 数据类型转换(self.game, 输入=1)',
    }
    if ident in custom:
        return custom[ident]
    arguments = [(name, literal(row['in'][index][1])) for index, name in port_names(row, 'in').items()]
    if assembly(row):
        args = [value for _, value in arguments[:2 if ident == 200228 else 1]]
    else:
        args = [name + '=' + value for name, value in arguments]
    prefix = 'out = ' if row['class'] in ('Query', 'Arithmetic') else ''
    return prefix + call + '(' + ', '.join(['self.game', *args]) + ')'


def source(category, body):
    event = '按顺序唯一执行' if category in ('creation_status', 'creation_decision') else '节点图开始'
    return GRAPH.format(scope='client', name='Demo', category=category, event=event + '(self)', body='        ' + body)


class CreationNodes(unittest.TestCase):
    def test_creation_and_controller_palettes(self):
        tested = set()
        for entry in library():
            ident = entry['id']
            kinds = nodes()[ident]['graphs']
            # Project declarations store a project ID, tested in test_dynamic_nodes.
            if 'project_binding' in entry or set(kinds).intersection(('server', 'filter', 'skill')):
                continue
            for kind in kinds:
                category = 'skill' if kind == 'control_skill' else kind
                with self.subTest(ident=ident, category=category):
                    code = source(category, statement(ident, entry['call']))
                    raw, _ = add_graph(EMPTY, code)
                    result = audit(raw)
                    self.assertEqual(result['status'], 'passed', result)
                    contents = model(raw)
                    graph, = contents['graphs']
                    self.assertIn(ident, {ref(get(n, 2)) for n in graph['nodes'].values()})
                    words = Words(contents)
                    text, _ = write(graph, words)
                    self.assertEqual(edit(graph, text, words)[0], graph['raw'])
                    tested.add(ident)
        self.assertEqual(len(tested), 132)

    def test_shared_name_records_the_right_graph_kind(self):
        body = '值 = 获取射线筛选类型列表(self.game, "受击盒")'
        for category, expected in (('skill', 200110), ('creation_decision', 200302)):
            report = metadata('demo.py', source(category, body))
            self.assertIn(expected, [r['type_id'] for r in report['node_reviews']])
