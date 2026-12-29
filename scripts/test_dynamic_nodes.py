"""Graph Code round trips. Notification fixtures exercise replay only, never editor calibration."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from authoring_io import sha
from graph_language import library
from graph_validation import check
from level_authoring import initial_level, integer, msg, set_section, text
from level_inventory import fields, vals
from miliastra.native.core import audit, inspect, model, put
from miliastra.native.declarations import add_signals, add_structures
from miliastra.native.dynamic_nodes import witnesses
from miliastra.native.graph_edit import created, edit
from miliastra.native.graph_file import write
from miliastra.native.graph_ir import SERVER, Node, server_pins, signature
from miliastra.native.graph_registration import port_type, registration
from miliastra.native.graph_words import Words
from miliastra.native.new_graph import add_graph
from node_build import build
from node_table import RECEIVE_MIRROR, RECEIVE_NOTIFICATION, SEND_NOTIFICATION, nodes
from test_creation_nodes import source as client_graph
from test_node_table import source as graph_source

SAVE, MESSAGE = 1077936130, 1077936133
CODE = '''"""
graph_id: demo
graph_name: Demo
graph_type: server
"""
class Demo:
'''
MIRROR = CODE + '''
    def on_镜像存档获取时(self, 镜像存档字典: "玩家凭证-结构体:镜像字典"):
        打印字符串(self.game, 字符串="ok")
'''
NOTICE = CODE + '''
    def on_玩家通知获取时(self, 通知内容列表: "结构体列表:邮件", 获取通知的玩家实体: "实体"):
        凭证 = 获取目标玩家凭证(self.game, 目标玩家=获取通知的玩家实体)
        内容: "结构体:邮件" = 获取列表对应值(self.game, 列表=通知内容列表, 序号=0)
        请求向玩家发送通知(self.game, 目标玩家凭证=凭证, 发送者玩家实体=获取通知的玩家实体, 通知内容=内容,
                       发送通知请求事件名称="reply", 玩家通知配置ID=配置ID(42))
'''


def fixture(*, samples=False, enabled=True, family=999901):
    """A synthetic graph. The deliberately arbitrary family numbers must survive unmodified."""
    section = b''
    for sid, kind, name in ((SAVE, 3, '镜像'), (MESSAGE, 0, '邮件')):
        body = integer(1, sid) + (integer(2, kind) if kind else b'') + text(501, name)
        section += msg(6, msg(1, body) + msg(2, body))
    if samples:
        source = msg(1, integer(1, 10000) + integer(2, SERVER) + integer(3, 21001) + integer(5, 1073741825))
        source += text(2, 'Synthetic')
        records = []
        for ordinal, ident in enumerate((SEND_NOTIFICATION, RECEIVE_NOTIFICATION), 1):
            row = nodes()[ident]
            types = {'T': f'Struct#{MESSAGE}'}
            locator = integer(1, 10001) + integer(2, SERVER) + integer(3, 22000) + integer(5, ident)
            key = msg(1, locator) + integer(3, 1) + msg(100, integer(1, MESSAGE))
            ports = b''
            for kind, side in enumerate(('flow_in', 'flow_out', 'in', 'out'), 1):
                for i in range(len(row.get(side, []))):
                    entry = integer(2, 1) + msg(3, signature(kind, i))
                    if kind > 2:
                        descriptor = port_type(row, side, i, types)
                        if row[side][i][1] == 'E<200059>':
                            descriptor += msg(101, integer(1, 200059))
                        entry += msg(4, descriptor)
                    ports += msg(99 + kind, entry)
            records.append(msg(1, key) + msg(2, integer(1, family + ordinal)) + msg(3, ports))
            binding = server_pins(Node(ordinal, row, SERVER, types), {})[0][1]
            source += msg(3, integer(1, ordinal) + msg(2, locator) + msg(4, binding) + msg(10, key))
        section = msg(1, msg(1, source + b''.join(msg(7, r) for r in records))) + section
    data = set_section(initial_level('bindings'), 10, section)
    template = (integer(1, 1) if enabled else b'') + msg(2, integer(1, 1) + integer(2, SAVE))
    return set_section(data, 54, msg(1, integer(1, 1073741825) + msg(2, template)))


class ProjectPortsTests(unittest.TestCase):
    def setUp(self):
        base = add_signals(initial_level('ports'), [('回合', [('积分', 'Int')])])
        self.base, _ = add_structures(base, [('汇总', None, [('积分', 'Int', 1), ('状态', 'Bol', True)], False)])

    def test_signals_and_structure_members_in_each_graph_kind(self):
        body = ('数值 = 拼装结构体(self.game, 结构体名="汇总", 积分=5, 状态=False)\n'
                '        积分, 状态 = 拆分结构体(self.game, 结构体名="汇总", 结构体=数值)')
        ports = [{'name': '积分', 'type': '整数'}, {'name': '状态', 'type': '布尔值'}]
        for kind in ('server', 'skill', 'creation_skill', 'filter', 'creation_status', 'creation_decision'):
            with self.subTest(kind=kind), TemporaryDirectory() as temp:
                if kind == 'server':
                    code = graph_source('Demo', 'server', '        ' + body +
                                        '\n        发送客户端脚本信号(self.game, 信号名="回合", 目标玩家=事件源实体, 积分=积分)')
                    expected = {300002, 300003, 300005}
                elif kind in ('skill', 'creation_skill'):
                    code = client_graph(kind, body + '\n        向服务器节点图发送信号(self.game, 信号名="回合", 积分=积分)')
                    expected = {200160, 200161, 200124}
                elif kind == 'filter':
                    code = client_graph(kind, body + '\n        return 状态')
                    expected = {200160, 200161}
                else:
                    code = client_graph(kind, body)
                    expected = {200236, 200237}
                root = Path(temp)
                job, src = root / 'job.json', root / 'graph.py'
                src.write_text(code, encoding='utf-8')
                (root / 'base.gil').write_bytes(self.base)
                job.write_text(json.dumps({'schema': 1, 'base_gil': 'base.gil', 'graphs': [{'source': src.name}]}), encoding='utf-8')
                self.assertEqual(check(src)['status'], 'not_checked')
                result = check(src, job_path=job)
                self.assertEqual(result['status'], 'passed', result.get('diagnostics'))
                self.assertLessEqual(expected, {row['type_id'] for row in result['node_reviews']})
                rows = {entry['call']: entry for entry in result['project_ports']}
                self.assertEqual(rows['拼装结构体']['inputs'], ports)
                self.assertEqual(rows['拆分结构体']['outputs'], ports)
                if kind == 'server':
                    self.assertEqual(rows['发送客户端脚本信号']['inputs'], [{'name': '目标玩家', 'type': '实体'}, ports[0]])
                elif kind in ('skill', 'creation_skill'):
                    self.assertEqual(rows['向服务器节点图发送信号']['inputs'], ports[:1])
                build(job, root / 'out')
                report = json.loads((root / 'out/build-report.json').read_text(encoding='utf-8'))
                self.assertEqual(report['graphs'][0]['project_ports'], result['project_ports'])
                gia, = (root / 'out').rglob('*.gia')
                for path in (gia, root / 'out/level.gil'):
                    data = path.read_bytes()
                    self.assertEqual(audit(data)['status'], 'passed')
                    contents = model(data)
                    words = Words(contents)
                    graph, = contents['graphs']
                    self.assertEqual(words.project_ports(graph), result['project_ports'])
                    self.assertEqual(edit(graph, write(graph, words)[0], words)[0], graph['raw'])

    def test_missing_or_wrong_declarations_cannot_write_a_placeholder(self):
        for body, error in (('向服务器节点图发送信号(self.game)', '信号名'),
                            ('向服务器节点图发送信号(self.game, 信号名="回合")', '缺少参数'),
                            ('向服务器节点图发送信号(self.game, 2, 信号名="回合", 积分=3)', '重复指定输入'),
                            ('向服务器节点图发送信号(self.game, 信号名="回合", 积分="abc")', '整数'),
                            ('拼装结构体(self.game)', '结构体名'),
                            ('拼装结构体(self.game, 结构体名="汇总", 不存在=True)', '没有输入'),
                            ('拆分结构体(self.game, 结构体名="没有")', '关卡里没有结构体')):
            with self.subTest(body=body), self.assertRaisesRegex(ValueError, error):
                add_graph(self.base, client_graph('skill', body))
        for body, error in (('向服务器节点图发送信号(self.game, 信号名="回合", 积分=1)', '不能用在服务器'),
                            ('更新消息队列(self.game, 玩家实体=事件源实体, 消息队列索引=1, 消息项序号=1, 消息队列数据=1)', '图文组模板'),
                            ('停用实体镜头(self.game, 玩家实体列表=[事件源实体])', '图类型')):
            with self.subTest(body=body), self.assertRaisesRegex(ValueError, error):
                add_graph(self.base, graph_source('Demo', 'server', '        ' + body))

    def test_edit_cannot_send_another_direction_or_drop_the_declaration(self):
        code = graph_source('Demo', 'server', '        发送信号(self.game, 信号名="回合", 积分=1)')
        data, _ = add_graph(self.base, code)
        words = Words.read(data)
        graph, = words.contents['graphs']
        text, _ = write(graph, words)
        with self.assertRaisesRegex(ValueError, '不能用在服务器'):
            edit(graph, text.replace('发送信号(', '向服务器节点图发送信号('), words)
        with self.assertRaisesRegex(ValueError, '绑定工程声明'):
            edit(graph, text.replace('信号名="回合", 积分=1', ''), words)


class DynamicNodeTests(unittest.TestCase):
    def test_lookup(self):
        entries = {r['id']: r for r in library()}
        self.assertIn(('镜像存档字典', '玩家凭证-结构体字典'), entries[RECEIVE_MIRROR]['outputs'])
        self.assertIn(('通知内容列表', '结构体列表'), entries[RECEIVE_NOTIFICATION]['outputs'])
        self.assertIn(('通知内容', '结构体'), entries[SEND_NOTIFICATION]['inputs'])

    def test_mirror_matches_editor_node_and_registration(self):
        # Public save_mirror.gil with the observed node, location, target and structure number.
        row = nodes()[RECEIVE_MIRROR]
        types = {'K': 'Cred', 'V': f'Struct#{SAVE}'}
        node = Node(5, row, SERVER, types, flows={0: [(6, 0)]})
        self.assertEqual(sha(registration(row, types)),
                         '86fe9338cc1bf7c5d3b24482bc14839d20e5decc91b4f4560d403835a6b4b3ab')
        self.assertEqual(sha(created(node, {}, (-212.42857360839844, 286.1428527832031))),
                         '07c0f71a2d50eba1dcc19946186525c99b492c379f75dd58e4725073ed80d5d7')

    def test_compile_edit_reaudit(self):
        for code, samples, old in ((MIRROR, False, 'ok'), (NOTICE, True, 'reply')):
            with self.subTest(notifications=samples), TemporaryDirectory() as tmp:
                root = Path(tmp)
                base = fixture(samples=samples)
                (root / 'base.gil').write_bytes(base)
                (root / 'code.py').write_text(code, encoding='utf-8')
                job = {'schema': 1, 'base_gil': 'base.gil', 'graphs': [{'source': 'code.py'}]}
                (root / 'job.json').write_text(json.dumps(job), encoding='utf-8')
                build(root / 'job.json', root / 'out')
                gia, = (root / 'out').rglob('*.gia')
                for path in (root / 'out' / 'level.gil', gia):
                    data = path.read_bytes()
                    report = audit(data)
                    self.assertEqual(report['status'], 'passed', report)
                    contents = model(data)
                    words = Words(contents)
                    graph = next(g for g in contents['graphs'] if g['name'] == 'Demo')
                    text_code, _ = write(graph, words)
                    self.assertEqual(edit(graph, text_code, words)[0], graph['raw'])
                    changed, _ = edit(graph, text_code.replace(old, 'updated'), words)
                    self.assertIn(b'updated', changed)
                    if samples:
                        observed = witnesses(contents)
                        for k, original in witnesses(model(base)).items():
                            self.assertEqual(observed[k]['registration'], original['registration'])
                    else:
                        self.assertIn(SAVE, [p['structure_id'] for n in inspect(data)['instances'] for p in n['ports']])

    def test_reject_unproven_bindings(self):
        for source, code, message in (
            (fixture(), NOTICE, '注册样本'),
            (fixture(enabled=False), MIRROR, '启用'),
            (fixture(), MIRROR.replace('玩家凭证-', '整数-'), '玩家凭证'),
            (fixture(), MIRROR.replace('结构体:镜像', '结构体:邮件'), '镜像存档结构体'),
            (fixture(samples=True), NOTICE.replace('邮件', '镜像'), '普通结构体'),
            (fixture(samples=True), NOTICE.replace('发送者玩家实体=获取通知的玩家实体, ', ''), '发送者玩家实体'),
        ):
            with self.subTest(reason=message), self.assertRaisesRegex(ValueError, message):
                add_graph(source, code)

    def test_conflicting_notification_registrations_are_not_reused(self):
        a, b = (model(fixture(samples=True, family=number)) for number in (999901, 999951))
        self.assertEqual(set(witnesses(a)), {(SEND_NOTIFICATION, MESSAGE), (RECEIVE_NOTIFICATION, MESSAGE)})
        a['graphs'].extend(b['graphs'])
        self.assertEqual(witnesses(a), {})

    def test_fixed_notification_ports_are_checked_before_replay(self):
        source = fixture(samples=True)
        record = witnesses(model(source))[SEND_NOTIFICATION, MESSAGE]['registration']
        bad = record.replace(integer(3, 30) + integer(4, 30), integer(3, 2) + integer(4, 2))
        altered = source.replace(record, bad)
        self.assertNotIn((SEND_NOTIFICATION, MESSAGE), witnesses(model(altered)))
        self.assertIn('invalid dynamic payload binding', [i['error'] for i in audit(altered)['issues']])
        with self.assertRaisesRegex(ValueError, '注册样本'):
            add_graph(altered, NOTICE)
        descriptor = msg(100, integer(1, MESSAGE))
        altered = source.replace(integer(3, 1) + descriptor, integer(3, 2) + descriptor)
        self.assertFalse(witnesses(model(altered)))

    def test_broken_registration_fails_audit(self):
        raw, _ = add_graph(fixture(), MIRROR)
        graph = model(raw)['graphs'][0]
        record, = vals(fields(graph['raw']), 7)
        damaged = put(record, 2, integer(1, 73011))
        self.assertIn('invalid dynamic payload binding',
                      [i['error'] for i in audit(raw.replace(record, damaged))['issues']])

    def test_mirror_rejects_unknown_template_kind_and_wrong_dictionary_key(self):
        source = fixture()
        tag = integer(1, 1) + integer(2, SAVE)
        unknown = source.replace(tag, integer(1, 2) + integer(2, SAVE))
        with self.assertRaisesRegex(ValueError, '启用'):
            add_graph(unknown, MIRROR)
        code = MIRROR + '''
        全部: "结构体列表:镜像" = 获取字典中值组成的列表(self.game, 字典=镜像存档字典, 类型=("玩家凭证", "结构体:镜像"))
        打印字符串(self.game, 字符串=str(获取列表长度(self.game, 列表=全部)))
'''
        data, _ = add_graph(source, code)
        contents = model(data)
        graph, = contents['graphs']
        words = Words(contents)
        original = write(graph, words)[0]
        bad = original.replace('类型=("玩家凭证", "结构体:镜像")', '类型=("整数", "结构体:镜像")')
        self.assertNotEqual(original, bad)
        with self.assertRaisesRegex(ValueError, '整数'):
            edit(graph, bad, words)


if __name__ == '__main__':
    unittest.main()
