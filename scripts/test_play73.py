"""Offline 7.3 play. Everything here is synthetic, including the server replies."""
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest

from authoring_io import write_json
from game_play import play
from level_authoring import initial_level, integer, msg, set_section, text
from miliastra.native.new_graph import add_graph
from miliastra.play.interaction import Credential, FAILED, FRIENDS, FULL, LIMITED, MIRRORS, NICKNAMES, OK, RECEIVED, SENT, TIMEOUT
from miliastra.play.machine import NODES
from miliastra.play.report import examine
from miliastra.play.screen import kind_of, plain
from miliastra.play.values import Fault, flat
from miliastra.play.world import CREATED, World
from platform_version import SERVER_ADDED_73
from test_dynamic_nodes import CODE, MESSAGE, MIRROR, NOTICE, SAVE, fixture

NAMES = CODE + '''
    def on_实体创建时(self, 事件源实体, 事件源GUID):
        凭证: "玩家凭证" = 获取目标玩家凭证(self.game, 目标玩家=事件源实体)
        凭证列表: "玩家凭证列表" = 拼装列表(self.game, 凭证)
        请求玩家昵称(self.game, 玩家凭证列表=凭证列表, 昵称请求事件名称="昵称")
        请求拥有存档数据的好友的玩家凭证(self.game, 目标玩家=事件源实体, 玩家凭证请求事件名称="好友")

    def on_玩家昵称获取时(self, 昵称请求事件名称: "字符串"):
        打印字符串(self.game, 字符串=昵称请求事件名称)

    def on_拥有存档数据的好友的玩家凭证获取时(self, 玩家凭证请求事件名称: "字符串"):
        打印字符串(self.game, 字符串=玩家凭证请求事件名称)
'''

MAIL = CODE + '''
    def on_玩家通知获取时(self, 通知内容列表: "结构体列表:邮件", 请求通知事件名称: "字符串"):
        打印字符串(self.game, 字符串=请求通知事件名称)

    def on_通知发送结果(self, 发送通知请求事件名称: "字符串"):
        打印字符串(self.game, 字符串=发送通知请求事件名称)
'''


def mirror():
    body = integer(1, SAVE) + integer(2, 3) + text(501, '镜像')
    for name, kind in [('序号', 3), ('行', 26)]:
        body += msg(3, msg(1, integer(1, kind)) + text(501, name) + integer(502, kind))
    raw = set_section(fixture(), 10, msg(6, msg(1, body) + msg(2, body)))
    template = integer(1, 1) + msg(2, integer(1, 1) + integer(2, SAVE)) + msg(502, integer(3, 1) + text(4, '行'))
    return set_section(raw, 54, msg(1, integer(1, 1073741825) + msg(2, template)))


def mounted(source, raw=None, **data):
    level, graph = add_graph(raw or initial_level('test'), source)
    w = World(level, players=2, scripts=False, strict=True, simulation={'schema': 1, **data})
    return w, [w.mount(p, graph['graph_id']) for p in w.players]


def response(instance, number):
    return instance.frame.out[instance.plan.events[number][0].id]


class Settlement(unittest.TestCase):
    def test_last_departure_is_not_a_played_ending(self):
        for version in ('7.2', '7.3'):
            with self.subTest(version=version):
                report = examine(initial_level('test', platform_version=version), seconds=.1)
                ending, = [row for row in report['problems'] if row['kind'] == 'no_ending']
                self.assertEqual(ending['level'], 'note' if version == '7.3' else 'warning')
                self.assertEqual('最后一名玩家' in ending['text'], version == '7.3')
                self.assertFalse(report['endings'])

    def test_explicit_departure_and_simulation_input(self):
        with TemporaryDirectory() as folder:
            gil, config = Path(folder) / 'test.gil', Path(folder) / 'test.json'
            gil.write_bytes(initial_level('test'))
            write_json(config, {'schema': 1, 'players': {'2': {'nickname': '甲'}}})
            route = {'players': 2, 'steps': [
                {'leave': True, 'expect': {'result': 'playing', 'left': True}},
                {'player': 2, 'leave': True, 'expect': {'result': 'unspecified', 'left': True}}]}
            report = play(gil, routes={'离场': route}, seconds=.2, simulation=config)
            self.assertEqual(report['routes'][0]['status'], 'passed', report)
            self.assertEqual(report['simulation']['source'], 'offline_fixture')
            with self.assertRaisesRegex(ValueError, '不能覆盖'):
                play(gil, config, simulation=config)
            for bad in ({}, {'schema': 1, 'players': {'1': {'allow_upload': 1}}}, {'schema': 1, 'faults': {'bad': 1}},
                        {'schema': 1, 'statuses': {'1': {'kind': 'move', 'position_m': [1]}}}):
                with self.assertRaises(ValueError):
                    play(gil, seconds=.2, simulation=bad)


class Replies(unittest.TestCase):
    def test_requesting_entity_and_local_identity(self):
        w, (first, second) = mounted(NAMES, players={'1': {'nickname': '甲', 'friends': [2, 3]}, '2': {'saved': True}})
        self.assertEqual(SERVER_ADDED_73 - NODES.keys(), {NICKNAMES, FRIENDS, SENT, RECEIVED, MIRRORS})
        one, two = w.players
        w.emit(one, CREATED, one, one.guid)
        w.settle_queue()
        self.assertFalse(w.log)
        w.run(.1)
        self.assertEqual(response(first, NICKNAMES), ('昵称', OK, {Credential(1): '甲'}))
        self.assertEqual(response(first, FRIENDS), ('好友', OK, [Credential(2)]))
        self.assertFalse(second.frame.out)
        self.assertNotIn((2, '昵称'), w.interaction.replies)
        self.assertEqual(w.interaction.replies[1, '昵称'], OK)
        self.assertFalse(w.machine.failures)
        self.assertEqual(kind_of([Credential(1)]), 'PlayerCredentialList')
        self.assertEqual(plain(Credential(1)), 'sim:1')
        w.interaction.nicknames(two, [Credential(99)], '离线')
        w.run(.2)
        self.assertEqual(response(second, NICKNAMES)[2], {Credential(99): ''})

    def test_timeout_drops_late_result_and_failed_requests_do_not_spend_quota(self):
        w, (first, _) = mounted(NAMES, faults={'昵称': 'timeout', '好友': 'failure'})
        one = first.unit
        w.emit(one, CREATED, one, one.guid)
        w.run(.1)
        self.assertEqual(response(first, FRIENDS), ('好友', FAILED, []))
        w.interaction.friends(one, one, '查')
        w.run(.2)
        self.assertEqual(response(first, FRIENDS), ('查', OK, []))
        w.interaction.friends(one, one, '重试')
        w.run(4.9)
        self.assertEqual(response(first, FRIENDS), ('重试', LIMITED, []))
        w.run(5.1)
        w.interaction.friends(one, one, '再试')
        w.run(9.99)
        self.assertEqual(response(first, FRIENDS)[1], OK)
        self.assertNotIn(first.plan.events[NICKNAMES][0].id, first.frame.out)
        w.run(12)
        self.assertEqual(response(first, NICKNAMES), ('昵称', TIMEOUT, {}))
        self.assertEqual([row[0] for row in w.log if row[-1] == '昵称'], [10.0])

    def mail(self, source=MAIL):
        return mounted(source, fixture(samples=True), notifications={'42': {'structure': MESSAGE, 'capacity': 1}},
                       notification_sizes={'大': 1001}, faults={'丢包': 'timeout'})

    def test_consume_once_and_only_on_first_matching_callback(self):
        w, (first, second) = self.mail()
        one, two = w.players
        duplicate = w.mount(two, second.plan.id)
        body = {'message': [1, 2]}

        def send(name, token=f'Struct#{MESSAGE}'):
            w.interaction.send(one, Credential(2), one, body, name, 42, token)
            w.run(w.now)
            return response(first, SENT)[1]

        self.assertEqual(send('大'), FAILED)
        self.assertEqual(send('错', 'Struct#11'), FAILED)
        self.assertEqual(send('首条'), OK)
        body['message'].clear()
        self.assertEqual(send('多发'), FULL)
        w.interaction.receive(two, two, 42, '丢包')
        w.run(10)
        self.assertEqual(response(second, RECEIVED)[1], TIMEOUT)
        NODES[4554][1](w, second.frame, None, two, 42, '读')
        w.run(10.1)
        self.assertEqual(response(second, RECEIVED), ('读', OK, 42, two, [{'message': [1, 2]}], [Credential(1)]))
        self.assertFalse(duplicate.frame.out)
        w.interaction.receive(two, two, 42, '再读')
        w.run(10.2)
        self.assertEqual(response(second, RECEIVED)[4:], ([], []))

    def test_reply_graph_and_departure_before_receipt(self):
        w, (first, _) = self.mail(NOTICE)
        one, two = w.players
        w.interaction.send(one, Credential(2), one, {}, '请求', 42, f'Struct#{MESSAGE}')
        w.interaction.receive(one, two, 42, '读')
        w.run(.1)
        self.assertFalse(w.machine.failures)
        self.assertEqual(w.interaction.mail[Credential(2), 42], [(Credential(2), {})])
        w, (first, _) = self.mail()
        one, two = w.players
        w.interaction.send(one, Credential(2), one, {}, '请求', 42, f'Struct#{MESSAGE}')
        w.interaction.receive(one, two, 42, '读')
        w.interaction.depart(two)
        w.run(.1)
        self.assertEqual(response(first, RECEIVED)[3:], (None, [], []))
        self.assertEqual(len(w.interaction.mail[Credential(2), 42]), 1)

    def test_saves_are_snapshots_on_departure_with_permission(self):
        w, (_, second) = mounted(MIRROR, mirror(), players={'1': {'allow_upload': True}, '3': {'mirror': {'序号': 4, '行': []}}})
        one, two = w.players
        self.assertTrue(NODES[4561][1](w, None, None, one))
        self.assertFalse(NODES[4561][1](w, None, None, two))
        self.assertNotIn('2_mirror_1', one.vars)
        row = {'序号': 3, '行': [{'值': 10}, {'值': 12}]}
        w.change(one, '2_mirror_1', row, True)
        w.change(two, '2_mirror_1', row, True)
        self.assertNotIn(Credential(1), w.interaction.snapshots)
        w.interaction.depart(one)
        self.assertNotIn(one.id, w.units)
        self.assertNotIn(one.character.id, w.units)
        row['行'].clear()
        expected = {'序号': 3, '行': [{'值': 10}]}
        for node, args in [(4557, (2,)), (4558, (3, 3, 2)), (4559, ([Credential(1)],))]:
            NODES[node][1](w, second.frame, None, *args, '查')
            w.run(w.now + .1)
            response_row = response(second, MIRRORS)
            self.assertEqual(response_row[:2], ('查', OK))
            self.assertEqual(response_row[2][Credential(1)], expected)
            self.assertEqual(len(response_row[2]), 2 if node == 4557 else 1)
            response_row[2].clear()
        w.interaction.depart(two)
        self.assertNotIn(Credential(2), w.interaction.snapshots)


class Motion(unittest.TestCase):
    def test_motion_speed_query_tracks_horizontal_input_and_stops(self):
        data = {'schema': 1, 'statuses': {'10000103': {
            'kind': 'move', 'position_m': [3, 7, 4], 'speed_mps': 2, 'radius_m': .1}}}
        w = World(initial_level('速度'), scripts=False, strict=True, simulation=data)
        one, = w.players
        query = NODES[947][1]
        stopped = [0., (0., 0., 0.)]
        for until in (.3, .6):
            w.combat.add(one, one, 10000103)
            w.run(until)
            speed, direction = query(w, None, None, one)
            self.assertEqual(speed, 2.)
            for actual, expected in zip(direction, (1.2, 0., 1.6)):
                self.assertAlmostEqual(actual, expected)
            if until == .3:
                w.states.interrupt(one.character)
                self.assertEqual(query(w, None, None, one), stopped)
        w.run(3)
        self.assertLessEqual(flat(one.pos, (3, 7, 4)), .10001)
        self.assertEqual(query(w, None, None, one), stopped)

    def test_motion_speed_is_zero_after_a_blocked_step(self):
        data = {'schema': 1, 'statuses': {'10000103': {
            'kind': 'move', 'position_m': [51, 0, 0], 'speed_mps': 2, 'radius_m': 0}}}
        w = World(initial_level('越界'), scripts=False, strict=True, simulation=data)
        one, = w.players
        w.space.move(one, (49.6, 0, 0))
        w.combat.add(one, one, 10000103)
        w.run(.2)
        self.assertFalse(w.states.active)
        self.assertEqual(one.pos[0], 49.6)
        self.assertEqual(NODES[947][1](w, None, None, one), [0., (0., 0., 0.)])
        self.assertTrue(any(key[0] == 'status_movement' and 'boundary' in key[2] for key in w.problems))

    def test_model_parameters(self):
        w = World(initial_level('model'), scripts=False)
        obj = w.create(20000001)
        site = SimpleNamespace(node=SimpleNamespace(inputs={1: True, 2: True}))
        for args in [(True, 6721, 20., 50.), (False, 6720, 0., 0.)]:
            NODES[863][1](w, None, site, obj, *args)
            self.assertEqual(NODES[864][1](w, None, site, obj), args)
        with self.assertRaises(Fault):
            NODES[864][1](w, None, site, w.players[0])

    def test_status_bindings_control_motion(self):
        fixture_data = {'schema': 1, 'statuses': {
            '10000101': {'kind': 'lock'}, '10000102': {'kind': 'sit', 'offset_m': [1, 0, 0]},
            '10000103': {'kind': 'move', 'position_m': [2, 0, 0], 'speed_mps': 2, 'radius_m': .1}}}
        w = World(initial_level('status'), scripts=False, strict=True, simulation=fixture_data)
        one, = w.players
        creature, seat = w.create(30000001), w.create(20000001)
        w.combat.add(one, creature, 10000101)
        w.space.move(creature, (8, 0, 0))
        w.space.walk(creature, (3, 0, 0))
        w.combat.add(seat, one, 10000102)
        w.space.move(seat, (1, 0, 0), (0, 90, 0))
        w.run(.2)
        self.assertEqual(creature.pos, (0, 0, 0))
        self.assertAlmostEqual(one.pos[2], -1)
        w.combat.take_off(creature, 10000101)
        w.space.move(creature, (1, 0, 0))
        self.assertEqual(creature.pos, (1, 0, 0))
        w.states.interrupt(one.character, seated_only=True)
        self.assertFalse(one.character.statuses)
        w.combat.add(seat, one, 10000103)
        w.run(.3)
        self.assertGreater(flat(one.pos, (2, 0, 0)), .1)
        w.run(1.5)
        self.assertLessEqual(flat(one.pos, (2, 0, 0)), .10001)
        self.assertFalse(w.states.active)
