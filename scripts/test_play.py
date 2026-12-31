"""Levels that run here: made ones are played to both ends, and mistakes put into them on purpose are found."""
import shutil
import tempfile
import unittest
from pathlib import Path

from authoring_io import read_json, write_json
from game_play import checked_goals, play
from test_game_build import COIN, game

HEAD = '"""\ngraph_id: server_{0}\ngraph_name: {0}\ngraph_type: server\n"""\n'
BROKEN = {
    '从不停下': '''class 图:
    def __init__(self, game, owner_entity):
        self.game = game
        self.owner_entity = owner_entity

    def on_实体创建时(self, 事件源实体, 事件源GUID):
        设置自定义变量(self.game, 目标实体=self.owner_entity, 变量名="圈数", 变量值=1, 是否触发事件=True)

    def on_自定义变量变化时(self, 事件源实体, 事件源GUID, 变量名, 变化前值, 变化后值: "整数"):
        下一圈: "整数" = 加法运算(self.game, 左值=变化后值, 右值=1)
        设置自定义变量(self.game, 目标实体=self.owner_entity, 变量名="圈数", 变量值=下一圈, 是否触发事件=True)

    def register_handlers(self):
        self.game.register_event_handler("实体创建时", self.on_实体创建时, owner=self.owner_entity)
        self.game.register_event_handler("自定义变量变化时", self.on_自定义变量变化时, owner=self.owner_entity)
''',
    '写错变量': '''class 图:
    def __init__(self, game, owner_entity):
        self.game = game
        self.owner_entity = owner_entity

    def on_实体创建时(self, 事件源实体, 事件源GUID):
        设置自定义变量(self.game, 目标实体=self.owner_entity, 变量名="没有的变量", 变量值=1, 是否触发事件=False)

    def register_handlers(self):
        self.game.register_event_handler("实体创建时", self.on_实体创建时, owner=self.owner_entity)
''',
    '等不到': '''class 图:
    def __init__(self, game, owner_entity):
        self.game = game
        self.owner_entity = owner_entity

    def on_定时器触发时(self, 事件源实体, 事件源GUID, 定时器名称, 定时器序列序号, 循环次数):
        设置自定义变量(self.game, 目标实体=self.owner_entity, 变量名="圈数", 变量值=0, 是否触发事件=False)

    def register_handlers(self):
        self.game.register_event_handler("定时器触发时", self.on_定时器触发时, owner=self.owner_entity)
''',
}


DRAWBRIDGE = {
    'schema': 'miliastra-game/v1', 'name': '落桥',
    'spawn': {'position_m': [0, 0.45, -2.3]}, 'players': {'count': {'min': 1, 'max': 1}},
    'level': {'variables': [{'name': 'bridge_phase', 'type': 'integer', 'default': 0}]},
    'scene': {'models': {'schema': 1, 'elements': [
        {'key': 'drawbridge', 'name': '折桥', 'parts': [
            {'name': '桥面', 'shape': 'cube', 'position_m': [0, 4, 0], 'scale': [3.4, 8, 0.2], 'color': '#BE7955'},
            {'name': '左栏', 'shape': 'cube', 'position_m': [-1.6, 4, -0.76], 'scale': [0.1, 8, 0.11], 'color': '#DEAE64'},
            {'name': '右栏', 'shape': 'cube', 'position_m': [1.6, 4, -0.76], 'scale': [0.1, 8, 0.11], 'color': '#DEAE64'}]},
        {'key': 'wick', 'name': '灯芯', 'parts': [
            {'name': '橙光', 'shape': 'cylinder', 'position_m': [0, 0, 0], 'scale': [0.7, 0.9, 0.7], 'color': '#FFB635', 'solid': False}]}]},
        'objects': [
            {'key': 'near', 'name': '灯岸', 'shape': 'cube', 'position_m': [0, -0.6, 0.5], 'scale': [14, 1.2, 9]},
            {'key': 'far', 'name': '归岸', 'shape': 'cube', 'position_m': [0, -0.6, 17.5], 'scale': [14, 1.2, 9]},
            {'key': 'bridge', 'name': '落桥', 'model': 'drawbridge', 'position_m': [0, 0.01, 5],
             'motion': {'active': False, 'path': {'loop': 'once', 'waypoints': [{'rotation_deg': [90, 0, 0], 'seconds': 2.4}]}}},
            {'key': 'switchlit', 'name': '岸灯亮', 'model': 'wick', 'position_m': [-2.6, 2.1, 2.9]},
            {'key': 'switch', 'name': '踏灯', 'shape': 'cube', 'position_m': [0, 0.1, 2.9], 'scale': [2.55, 0.11, 1.6]},
            {'key': 'exit', 'name': '归岸印', 'shape': 'cube', 'position_m': [0, 0.12, 16.9], 'scale': [3.8, 0.13, 2]}]},
    'rules': [{'when': 'start', 'do': [{'hide': 'switchlit'}]}],
    'behaviors': [
        {'object': 'switch', 'trigger': {'size_m': [2.6, 2, 1.7], 'offset_m': [0, 1, 0]}, 'on_enter': [
            {'if': {'var': 'bridge_phase', '==': 0}, 'then': [
                {'show': 'switchlit'}, {'set': 'bridge_phase', 'to': 1}, {'start_motion': 'bridge'}, {'notify': 'crossing'}]}]},
        {'element': 'drawbridge', 'on_motion_stop': [
            {'if': {'var': 'bridge_phase', '==': 1}, 'then': [{'set': 'bridge_phase', 'to': 2}, {'each_player': [{'notify': 'crossing'}]}]}]},
        {'object': 'exit', 'trigger': {'size_m': [3.85, 2, 2.1], 'offset_m': [0, 1, 0]}, 'on_enter': [
            {'if': {'var': 'bridge_phase', '==': 2}, 'then': [{'finish': 'win'}]}]}],
    'signals': [{'name': 'crossing', 'to': 'viewer', 'fields': [{'name': 'viewer', 'type': 'entity'}, {'name': 'bridge_phase', 'type': 'integer'}]}],
    'ui': {'labels': [{'name': '航标', 'text': '踩亮岸灯，放下折桥', 'size': [740, 88], 'anchor': 'top', 'on': 'crossing', 'cases': [
        {'field': 'bridge_phase', '==': 1, 'text': '桥正在落下，请稍等'},
        {'field': 'bridge_phase', '==': 2, 'text': '桥已落稳，走到对岸'}]}]},
    'routes': {
        '等落稳再走': {'steps': [
            {'expect': {'objects': {'岸灯亮': {'visible': False}, '落桥': {'moving': False, 'rotation_deg': [0, 0, 0]}},
                        'text': {'航标': '踩亮岸灯，放下折桥'}}},
            {'walk': '踏灯', 'expect': {'objects': {'岸灯亮': {'visible': True}, '落桥': {'moving': True}},
                                       'text': {'航标': '桥正在落下，请稍等'}, 'movement': {'reached': True}}},
            {'walk': '归岸印', 'expect': {'movement': {'reached': False, 'reason': 'obstacle'}, 'result': 'playing'}},
            {'wait': 5, 'expect': {'objects': {'落桥': {'moving': False, 'rotation_deg': [90, 0, 0]}},
                                   'text': {'航标': '桥已落稳，走到对岸'}}},
            {'walk': '归岸印', 'expect': {'result': 'win', 'movement': {'reached': True, 'reason': 'settled'}}}]},
        '再踩不重放': {'steps': [
            {'to': '踏灯'}, {'wait': 5}, {'to': '@spawn'},
            {'to': '踏灯', 'expect': {'objects': {'落桥': {'moving': False}}, 'level': {'bridge_phase': 2}}}]}},
}


ORDER_SCRIPT = '''local board, text, order, count
function OnStart()
    script.object.showCursor = true
    text = game.InstantiateClientUIControl(UI.Label, script.object); text.name = "Text"; text.text = "从小到大点"
    order, count = {2, 3, 1}, 0
    for k = 1, 3 do
        local b = game.InstantiateClientUIControl(UI.Hit, script.object)
        b.name = "B" .. k; b.anchoredPositionX = k * 200 - 400
        b:AddCursorEventListener(Enum.CursorEventType.CursorClick, function()
            if text.text == "赢啦" or text.text == "没点对" then return end
            count = count + 1
            text.text = order[k] ~= count and "没点对" or count == 3 and "赢啦" or "第" .. count
        end)
    end
    local again = game.InstantiateClientUIControl(UI.Hit, script.object)
    again.name = "Again"; again.anchoredPositionY = -300
    again:AddCursorEventListener(Enum.CursorEventType.CursorClick, function() count = 0; text.text = "从小到大点" end)
end
'''
ORDER = {'schema': 'miliastra-game/v1', 'name': '按顺序点', 'goals': {'win': {'text': '赢啦'}, 'lose': {'text': '没点对'}},
         'ui': {'script': 'order.lua', 'templates_as': 'UI', 'fullscreen': True,
                'templates': [{'name': 'Label', 'kind': 'text', 'size': [300, 80]}, {'name': 'Hit', 'kind': 'area', 'size': [120, 120]}]}}


def together():
    """The drawbridge for two: each stands on a lamp of their own, and both have to reach the far bank."""
    import copy

    game = copy.deepcopy(DRAWBRIDGE)
    game['intent'] = {'request': '两个人各踩一边才开桥，两人都上岸才赢。', 'keep': ['先到的人等同伴']}
    game['players'] = {'count': {'min': 2, 'max': 2}, 'variables': [{'name': 'done', 'type': 'integer'}]}
    game['level']['variables'] += [{'name': n, 'type': 'integer'} for n in ('left', 'right', 'ashore')]
    deck, left, right = game['scene']['models']['elements'][0]['parts']
    deck['scale'][0], left['position_m'][0], right['position_m'][0] = 4.8, -2.3, 2.3
    objects = {o['key']: o for o in game['scene']['objects']}
    objects['bridge']['motion']['path']['waypoints'][0]['seconds'] = 4.4
    objects['switch']['position_m'][0], objects['switchlit']['position_m'][0] = -1.65, -3.7
    game['scene']['objects'] += [
        {'key': 'switchlit2', 'name': '东灯亮', 'model': 'wick', 'position_m': [3.7, 2.1, 2.9]},
        {'key': 'switch2', 'name': '东踏灯', 'shape': 'cube', 'position_m': [1.65, 0.1, 2.9], 'scale': [2.55, 0.11, 1.6]}]

    def lamp(mine, other, lit, alone):
        return {'object': 'switch' if mine == 'left' else 'switch2', 'trigger': {'size_m': [2.6, 2, 1.7], 'offset_m': [0, 1, 0]},
                'on_enter': [{'if': {'var': 'bridge_phase', '<=': 0}, 'then': [
                    {'add': mine}, {'show': lit}, {'if': {'var': other, '>': 0},
                                                  'then': [{'set': 'bridge_phase', 'to': 1}, {'start_motion': 'bridge'}],
                                                  'else': [{'set': 'bridge_phase', 'to': alone}]}]}],
                'on_leave': [{'if': {'var': 'bridge_phase', '<=': 0}, 'then': [
                    {'add': mine, 'by': -1}, {'if': {'var': mine, '==': 0}, 'then': [{'hide': lit}, {'set': 'bridge_phase', 'to': 0}]}]}]}

    game['behaviors'] = [lamp('left', 'right', 'switchlit', -1), lamp('right', 'left', 'switchlit2', -2), game['behaviors'][1],
                         {'object': 'exit', 'trigger': {'size_m': [3.85, 2, 2.1], 'offset_m': [0, 1, 0]}, 'on_enter': [
                             {'if': {'var': 'bridge_phase', '>=': 2}, 'then': [{'if': {'var': 'done', '==': 0}, 'then': [
                                 {'set': 'done', 'to': 1}, {'add': 'ashore'},
                                 {'if': {'var': 'ashore', '>=': 2}, 'then': [{'set': 'bridge_phase', 'to': 4}],
                                  'else': [{'set': 'bridge_phase', 'to': 3}]}]}]}]}]
    tell = [{'each_player': [{'notify': 'crossing'}]}]
    game['rules'] = [{'when': 'start', 'do': [{'hide': 'switchlit'}, {'hide': 'switchlit2'}]},
                     *({'when': {'var': 'bridge_phase', '==': n}, 'do': tell} for n in (-2, -1, 0, 1, 3)),
                     {'when': {'var': 'bridge_phase', '==': 4}, 'do': tell + [{'finish': 'win'}]}, {'when': {'every': 2}, 'do': tell}]
    label = game['ui']['labels'][0]
    label['text'] = '一人踩一边，点亮两盏岸灯'
    label['cases'] = [{'field': 'bridge_phase', '==': n, 'text': text} for n, text in (
        (1, '桥正在落下，请稍等'), (2, '桥已落稳，走到对岸'), (-1, '西灯亮了，等同伴踩东边'), (-2, '东灯亮了，等同伴踩西边'),
        (0, '一人踩一边，点亮两盏岸灯'), (3, '一人已上岸，等同伴过桥'), (4, '两人都到了，渡河成功！'))]
    say = lambda text: {'text': {'航标': text}}
    game['routes'] = {
        '两人从各自的灯直走': {'players': 2, 'steps': [
            {'player': 1, 'walk': '踏灯'}, {'player': 2, 'walk': '东踏灯'}, {'wait': 4.4, 'expect': {'level': {'bridge_phase': 2}}},
            {'player': 1, 'walk': [-1.65, 16.9], 'expect': {'variables': {'done': 1}, 'result': 'playing'}},
            {'player': 2, 'walk': [1.65, 16.9], 'expect': {'variables': {'done': 1}, 'result': 'win',
                                                           'movement': {'reached': False, 'reason': 'settled'}}},
            {'player': 1, 'expect': {'result': 'win'}}]},
        '同一时刻反向到达': {'players': 2, 'faults': [
            {'player': 1, 'signal': 'crossing', 'occurrence': 1, 'action': 'delay', 'seconds': 1.2},
            {'player': 2, 'signal': 'crossing', 'occurrence': 2, 'action': 'duplicate'}], 'steps': [
            {'player': 2, 'to': '东踏灯', 'expect': say('东灯亮了，等同伴踩西边')},
            {'player': 1, 'to': '踏灯', 'expect': {'level': {'bridge_phase': 1}, **say('桥正在落下，请稍等')}},
            {'wait': 4.4, 'expect': say('桥已落稳，走到对岸')},
            {'player': 2, 'to': '归岸印', 'expect': say('一人已上岸，等同伴过桥')},
            {'player': 1, 'to': '归岸印', 'expect': {'result': 'win', **say('两人都到了，渡河成功！')}},
            {'player': 2, 'expect': {'result': 'win', **say('两人都到了，渡河成功！')}}]},
        '再踩不重放': {'players': 2, 'steps': [
            {'player': 1, 'to': '踏灯'}, {'player': 2, 'to': '东踏灯', 'expect': {'level': {'bridge_phase': 1}}}, {'wait': 4.4},
            {'player': 2, 'to': '@spawn'},
            {'player': 2, 'to': '东踏灯', 'expect': {'objects': {'落桥': {'moving': False}}, 'level': {'bridge_phase': 2}}}]},
        '等落稳再走': {'players': 2, 'steps': [
            {'player': 1, 'expect': say('一人踩一边，点亮两盏岸灯')},
            {'player': 1, 'walk': '踏灯', 'expect': say('西灯亮了，等同伴踩东边')},
            {'player': 2, 'walk': '东踏灯', 'expect': say('桥正在落下，请稍等')},
            {'player': 1, 'walk': '归岸印', 'expect': {'movement': {'reached': False, 'reason': 'obstacle'}, 'result': 'playing'}},
            {'wait': 4.4, 'expect': say('桥已落稳，走到对岸')},
            {'player': 1, 'walk': '归岸印', 'expect': {'level': {'ashore': 1}, **say('一人已上岸，等同伴过桥')}},
            {'player': 2, 'expect': say('一人已上岸，等同伴过桥')},
            {'player': 2, 'walk': '归岸印', 'expect': {'result': 'win', **say('两人都到了，渡河成功！')}},
            {'player': 1, 'expect': {'result': 'win'}}]}}
    return game


def made(root, value, files=()):
    from game_build import build

    write_json(root / 'models.json', COIN)
    write_json(root / 'game.json', value)
    for name, text in dict(files).items():
        (root / name).write_text(text, encoding='utf-8')
    return build(root / 'game.json', root / 'out')


def timed(needed):
    """The coin game with a clock: enough coins in time win, too few lose."""
    return game(behaviors=game()['behaviors'][:1], players={
        'variables': [{'name': 'score', 'type': 'integer'}, {'name': '圈数', 'type': 'integer'}],
        'timer': {'name': '倒计时', 'seconds': 40, 'on_end': [{'if': {'var': 'score', '>=': needed}, 'then': [{'finish': 'win'}], 'else': [{'finish': 'lose'}]}]}})


@unittest.skipUnless(__import__('capabilities').doctor()['node'], 'native production needs Node')
class PlayTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)

    def test_report_cannot_replace_a_level_or_goal_input(self):
        level = self.tmp / 'level/level.gil'
        level.parent.mkdir()
        shutil.copyfile(Path(__file__).parents[1] / 'samples/creator-demos/gil/entrance.gil', level)
        description = self.tmp / 'source/game.json'
        description.parent.mkdir()
        goals = self.tmp / 'goals.json'
        write_json(goals, {'win': {'variable': 'score', '>=': 1}})
        write_json(description, {'goals': read_json(goals)})
        alias = self.tmp / 'alias.json'
        alias.hardlink_to(level)
        for source, out, given in ((level, level, None), (level, alias, None), (level, goals, goals),
                                   (self.tmp, description, None), (self.tmp, level, None)):
            with self.subTest(out=out):
                original = out.read_bytes()
                with self.assertRaisesRegex(ValueError, '不能覆盖'):
                    play(source, out, goals=given)
                self.assertEqual(original, out.read_bytes())

    def test_goal_changes_alone_refresh_the_trial_without_changing_the_level(self):
        from game_update import update

        value = game(behaviors=[{'element': 'coin', 'trigger': game()['behaviors'][0]['trigger'],
                                 'on_enter': [{'add': 'score'}, {'destroy': 'self'}]}])
        del value['ui'], value['signals']
        made(self.tmp, value)
        previous = self.tmp / 'out'
        original = (previous / 'level/level.gil').read_bytes()
        for target in (1, 2, None):
            if target is None:
                del value['goals']
            else:
                value['goals'] = {'win': {'variable': 'score', '>=': target}}
            write_json(self.tmp / 'game.json', value)
            out = self.tmp / f'goal-{target}'
            report = update(self.tmp / 'game.json', previous, out)
            self.assertEqual(['更新试玩胜负条件'], report['changes'])
            self.assertEqual(original, (out / 'level/level.gil').read_bytes())
            self.assertEqual(value.get('goals'), read_json(out / 'source/game.json').get('goals'))
            trial = read_json(out / 'level/trial.json')
            self.assertEqual(value.get('goals', {}), trial['goals'])
            if target:
                self.assertTrue(trial['endings']['win']['reached'])
            self.assertNotIn('lost_ending', [row['kind'] for row in trial['problems']])
            previous = out

    def test_old_trials_without_goal_provenance_are_replayed(self):
        from game_play import played
        import hashlib

        level = self.tmp / 'level.gil'
        shutil.copyfile(Path(__file__).parents[1] / 'samples/creator-demos/gil/entrance.gil', level)
        stale = {'level_sha256': hashlib.sha256(level.read_bytes()).hexdigest(), 'goals': {'win': {'text': '旧目标'}}}
        write_json(self.tmp / 'trial.json', stale)
        with played(level, None, 3) as result:
            self.assertEqual({}, result()['goals'])

    def test_text_that_does_not_fit_its_box_is_reported(self):
        value = timed(2)
        value['ui']['labels'].append({'name': '窄牌', 'text': '这一行提示写得太长，框又太窄，放不下', 'size': [80, 14], 'anchor': 'bottom'})
        made(self.tmp, value)
        trial = read_json(self.tmp / 'out' / 'level' / 'trial.json')
        found = [row['text'] for row in trial['problems'] if row['kind'] == 'text_overflow']
        self.assertTrue(found and '窄牌' in found[0], trial['problems'])
        self.assertNotIn('进度', found[0])

    def test_a_made_game_is_played_to_both_ends(self):
        report = made(self.tmp, timed(2))
        self.assertEqual(report['trial']['errors'], 0, report['trial'])
        trial = read_json(self.tmp / 'out' / 'level' / 'trial.json')
        self.assertTrue(trial['endings']['win']['reached'], trial)
        self.assertTrue(trial['endings']['lose']['reached'], trial)
        self.assertIn('waits', [row['manner'] for row in trial['plays'] if row['ending'] == 'lose'])
        steps = next(row for row in trial['plays'] if row['ending'] == 'win')['steps']
        self.assertTrue(any('金币' in step for step in steps), steps)

        # The same level in a scene written step by step.
        from joint_simulator import evaluate

        scene = {'schema': 2, 'clients': [], 'server': {'source': 'out/level/level.gil'}, 'steps': [
            {'op': 'walk', 'to': [8, 0, 0]}, {'op': 'tick', 'dt': 4},
            {'op': 'observe', 'entity': 'player:1', 'path': 'variable', 'variable': 'score', 'name': '第一枚'},
            {'op': 'walk', 'to': [-8, 0, 0]}, {'op': 'tick', 'dt': 40}],
            'assertions': [{'entity': 'level', 'path': 'ended', 'equals': True}, {'entity': 'player:1', 'path': 'result', 'equals': 'win'}]}
        result = evaluate(scene, self.tmp)
        self.assertEqual((result['status'], result['observations']), ('passed', {'第一枚': 1}), result.get('error'))
        scene['steps'][3]['to'] = [0, 0, 0]
        result = evaluate(scene, self.tmp)
        self.assertEqual((result['status'], result['diagnostics'][0]['actual']), ('failed', 'lose'))
        scene['steps'] = [{'op': 'option', 'entity': '草地', 'number': 1}]
        self.assertIn('选不到', evaluate(scene, self.tmp)['error'])

    def test_planted_mistakes_are_found(self):
        import asyncio
        import subprocess
        import sys
        from authoring_io import sha_file
        from miliastra.mcp.bridge import Bridge

        value = timed(5)
        value['players']['logic'] = [f'{name}.py' for name in BROKEN]
        report = made(self.tmp, value, {f'{name}.py': HEAD.format(name) + text for name, text in BROKEN.items()})
        trial = read_json(self.tmp / 'out' / 'level' / 'trial.json')
        found = {row['kind']: row for row in trial['problems']}
        self.assertFalse(trial['endings']['win']['reached'])
        self.assertIn('要和 4 比', trial['endings']['win']['why'])        # five coins wanted, two there
        self.assertTrue(trial['endings']['lose']['reached'])
        self.assertEqual((found['endless_events']['level'], found['endless_events']['where']), ('error', '从不停下'))
        self.assertEqual((found['failing_node']['level'], found['failing_node']['where']), ('warning', '写错变量'))
        self.assertIn('没有的变量', found['failing_node']['text'])
        self.assertEqual(found['silent_graph']['where'], '等不到')
        self.assertIn('没有节点启动定时器', found['silent_graph']['text'])
        self.assertEqual(report['trial']['errors'], 1)
        level = self.tmp / 'out/level/level.gil'
        cli = self.tmp / 'failed.json'
        process = subprocess.run([sys.executable, '-B', str(Path(__file__).with_name('qianxing.py')),
                                  'game', 'play', str(level), '--out', str(cli)], capture_output=True)
        self.assertEqual(process.returncode, 1, process.stderr)
        self.assertEqual(read_json(cli)['status'], 'failed')
        outputs = self.tmp / 'outputs'
        outputs.mkdir()
        response = asyncio.run(Bridge(self.tmp / 'out', outputs).call('simulate', {
            'spec': str(level), 'sha256': sha_file(level), 'output': 'failed-trial'}))
        self.assertEqual(response['status'], 'failed')
        saved = read_json(outputs / 'failed-trial/simulation.json')
        self.assertEqual(saved['status'], 'failed')
        self.assertIn('endless_events', [p['kind'] for p in saved['problems'] if p['level'] == 'error'])
        self.assertTrue(any(line.startswith('胜利：没有玩到') for line in report['trial']['found']))

    def test_a_change_answers_only_for_what_it_broke(self):
        from game_update import update

        value = timed(2)
        value['players']['logic'] = ['写错变量.py']
        made(self.tmp, value, {'写错变量.py': HEAD.format('写错变量') + BROKEN['写错变量']})
        value['scene']['objects'][0]['position_m'][1] -= .1
        write_json(self.tmp / 'game.json', value)
        first = update(self.tmp / 'game.json', self.tmp / 'out', self.tmp / 'second')['trial']
        self.assertEqual((first['errors'], first['warnings']), (0, 0), first)
        self.assertIn('改之前就有的问题 1 个，没有逐条列出', first['found'])

        value['behaviors'][0]['on_enter'] = [{'add': 'score', 'by': -1}]       # coins take away what they should give
        write_json(self.tmp / 'game.json', value)
        second = update(self.tmp / 'game.json', self.tmp / 'second', self.tmp / 'third')['trial']
        self.assertEqual(second['errors'], 1, second)
        self.assertTrue(any(line.startswith('错误：改之前能玩到胜利，现在玩不到') for line in second['found']), second)

    def test_a_script_game_is_won_and_lost_by_its_goals(self):
        script, value = ORDER_SCRIPT, ORDER
        report = made(self.tmp, value, {'order.lua': script})
        trial = read_json(self.tmp / 'out' / 'level' / 'trial.json')
        self.assertTrue(trial['endings']['win']['reached'] and trial['endings']['lose']['reached'], trial)
        self.assertEqual(report['trial']['errors'], 0, trial)
        again = play(self.tmp / 'out', self.tmp / 'again.json', budget=10)
        self.assertTrue(again['endings']['win']['reached'])
        self.assertEqual(read_json(self.tmp / 'again.json')['found'], again['found'])

        # Without a pointer nobody can click, which the report says.
        shutil.rmtree(self.tmp / 'out')
        made(self.tmp, value, {'order.lua': script.replace('script.object.showCursor = true', '')})
        problem = read_json(self.tmp / 'out' / 'level' / 'trial.json')['problems'][0]
        self.assertEqual((problem['level'], problem['kind']), ('error', 'no_pointer'))
        self.assertIn('B1', problem['text'])

    def test_walk_only_stops_at_the_slope_or_water_it_encounters(self):
        from level_authoring import compile_spec
        from level_inventory import container
        from miliastra.native.scene_settings import inspect_settings, set_terrain_cells
        from miliastra.play.book import Book
        from miliastra.play.routes import play as walk

        raw = compile_spec({'schema': 'miliastra-level-spec/v1'}, '.')[0]
        terrain = inspect_settings(container(raw)[1])['terrains'][0]
        cells = {tuple(cell['center_xz_m']): cell['index'] for cell in terrain['cells']}
        raw, _ = set_terrain_cells(raw, {
            'op': 'set_terrain_cells', 'terrain_id': terrain['terrain_id'], 'version': '7.2', 'mode': 'beyond',
            'cells': [{'index': cells[7.5, 2.5], 'water_layers': 1}, {'index': cells[2.5, 7.5], 'layers': 2, 'slope': '+x'}]})
        # Unknown footing proves neither that we can walk through, nor that the way is blocked.
        flat, wet, slope = walk(Book(raw), {
            '平路': {'steps': [{'walk': [-3, -3]}]},
            '水面': {'steps': [{'walk': [8, 2]}]},
            '斜坡': {'steps': [{'walk': [2, 8], 'expect': {'movement': {'reached': False}}}]}})
        self.assertEqual(flat['status'], 'passed')
        for row in (wet, slope):
            self.assertEqual(row['status'], 'failed')
            move = row['steps'][0]['state']['movement']
            self.assertEqual((move['reason'], move['reached']), ('unknown', False))
            self.assertGreater(max(move['blocked_at_m']), 4)

    def test_walk_checks_each_part_and_only_nearby_model_bounds(self):
        from miliastra.play.book import Book
        from miliastra.play.routes import play as walk

        # A raised deck ends at +Z. At -Z a horizontal plane continues it.
        # The roof extends from its pivot at Z=2 towards -Z, across the path at Z=0.
        elements = [
            {'key': 'roof', 'parts': [{'shape': 'cube', 'solid': False},
                                       {'template_id': 20001925, 'name': '屋顶', 'position_m': [2, 0, 2]}]},
            {'key': 'prism', 'parts': [{'shape': 'prism', 'name': '三棱柱', 'position_m': [0, .5, 0]}]},
            {'key': 'sheet', 'parts': [{'shape': 'plane', 'scale': [3, 9, 4]}]},
        ]
        objects = [
            {'key': 'deck', 'name': '高台', 'shape': 'cube', 'position_m': [0, 3.5, 0], 'scale': [8, 1, 6]},
            {'key': 'a', 'name': '混合', 'model': 'roof', 'position_m': [0, 4, 0]},
            {'key': 'b', 'name': '柱子', 'model': 'prism', 'position_m': [-2, 4, 0]},
            {'key': 'c', 'name': '薄桥', 'model': 'sheet', 'position_m': [0, 4, -5]},
        ]
        for i, part in enumerate([{'shape': shape} for shape in (
                'plane', 'prism', 'pentagonal_prism', 'pyramid', 'pentagonal_pyramid')] + [{'template_id': 20001925}]):
            key = f'prop{i}'
            elements.append({'key': key, 'parts': [{**part, 'solid': False}]})
            objects.append({'key': key, 'name': key, 'model': key, 'position_m': [10 + i, 4, 10]})
        made(self.tmp, {'schema': 'miliastra-game/v1', 'name': '脚下检查', 'spawn': {'position_m': [0, 4.1, 0]},
                        'scene': {'models': {'schema': 1, 'elements': elements}, 'objects': objects}})
        book = Book((self.tmp / 'out/level/level.gil').read_bytes())
        rows = walk(book, {name: {'steps': [{'walk': point}]} for name, point in
                           [('断口', [0, 6]), ('薄桥', [0, -6]), ('柱子', [-3, 0]), ('未知', [3, 0])]})
        gap, sheet, prism, roof = [r['steps'][0]['state']['movement'] for r in rows]
        self.assertEqual([r['status'] for r in rows], ['failed', 'passed', 'failed', 'failed'], rows)
        self.assertEqual((gap['reason'], gap['reached'], gap['surfaces']), ('gap', False, ['高台']))
        self.assertEqual(gap['nearby_solid_hosts'][0]['name'], '混合')
        self.assertIn('薄桥', sheet['surfaces'])
        self.assertEqual((prism['reason'], prism['blocked_by'][0]['part']), ('obstacle', '三棱柱'))
        self.assertEqual((roof['reason'], roof['reached'], roof['blocked_by'][0]['part']), ('unknown', False, '屋顶'))

    def test_routes_walk_the_level_as_whoever_made_it_says(self):
        from miliastra.play.book import Book
        from miliastra.play.routes import play as walk

        report = made(self.tmp, DRAWBRIDGE)
        routes = {r['name']: r for r in read_json(self.tmp / 'out' / 'level' / 'trial.json')['routes']}
        self.assertEqual({n: r['status'] for n, r in routes.items()}, {'等落稳再走': 'passed', '再踩不重放': 'passed'},
                         [r.get('message') for r in routes.values()])
        self.assertTrue(any(line.startswith('路线：') and line.endswith('走通了') for line in report['trial']['found']), report['trial'])
        blocked = routes['等落稳再走']['steps'][2]['state']['movement']
        self.assertEqual(blocked['blocked_by'][0]['name'], '落桥')

        # Walking on before the bridge is down stops at the bridge, and says so.
        raw = (self.tmp / 'out' / 'level' / 'level.gil').read_bytes()
        hasty = {'不等桥': {'steps': [{'walk': '踏灯'}, {'walk': '归岸印'}]}}
        row, = walk(Book(raw), hasty)
        self.assertEqual(row['status'], 'failed')
        self.assertIn('第 2 步：没有走到「归岸印」', row['message'])
        self.assertIn('「落桥」', row['message'])

        # A message that never arrives leaves the screen as it was; one that comes late arrives late.
        faults = {'丢消息': {'faults': [{'signal': 'crossing', 'occurrence': 1, 'action': 'drop'}],
                            'steps': [{'walk': '踏灯', 'expect': {'text': {'航标': '踩亮岸灯，放下折桥'}}}]},
                  '晚到': {'faults': [{'signal': 'crossing', 'occurrence': 1, 'action': 'delay', 'seconds': 1}],
                         'steps': [{'walk': '踏灯', 'expect': {'text': {'航标': '踩亮岸灯，放下折桥'}}},
                                   {'wait': 1.2, 'expect': {'text': {'航标': '桥正在落下，请稍等'}}}]},
                  '没有这条消息': {'faults': [{'signal': 'crossing', 'occurrence': 9, 'action': 'drop'}],
                              'steps': [{'walk': '踏灯'}]}}
        found = {row['name']: row for row in walk(Book(raw), faults)}
        self.assertEqual([found[n]['status'] for n in faults], ['passed', 'passed', 'failed'], found)
        self.assertIn('安排的故障没有发生', found['没有这条消息']['message'])

        # The same routes from the command line, beside the automatic play.
        write_json(self.tmp / 'routes.json', hasty)
        cli = play(self.tmp / 'out' / 'level' / 'level.gil', routes=self.tmp / 'routes.json', budget=10)
        self.assertEqual(cli['status'], 'failed')
        self.assertEqual(cli['problems'][0]['where'], '路线「不等桥」')
        for bad, why in (({str(n): {'steps': [{'wait': 1}]} for n in range(41)}, '1 到 40'), ({'a': {'players': 3, 'steps': [{'wait': 1}]}}, '1 或 2'),
                         ({'a': {'steps': [{'walk': '踏灯', 'wait': 1}]}}, '只做一件事'),
                         ({'a': {'faults': [{'signal': 'x', 'occurrence': 1, 'action': 'delay'}], 'steps': [{'wait': 1}]}}, 'seconds')):
            with self.assertRaisesRegex(ValueError, why):
                play(self.tmp / 'out', routes=bad)

    def test_native_press_uses_visible_hit_area_cooldown_and_player_graph(self):
        from level_inventory import fields, vals
        from miliastra.native.core import get
        from miliastra.play.book import Book
        from miliastra.play.routes import play as walk
        from miliastra.play.screen import controls

        def button(name, x=0, **more):
            return {'name': name, 'button': name, 'offset_px': [x, 0], 'do': [{'add': 'hits'}], **more}

        made(self.tmp, {'schema': 'miliastra-game/v1', 'name': '指针', 'players': {'variables': [{'name': 'hits', 'type': 'integer'}]},
                        'ui': {'fullscreen': True, 'labels': [{'name': '提示', 'text': '点一下', 'size': [250, 30]}],
                               'hud': [button('前', cooldown_seconds=1), button('后'), button('左', -90), button('隐藏', 200, hidden=True),
                                       button('外', 200, anchor='right'), {'name': '空', 'button': '空', 'offset_px': [400, 0]},
                                       button('甲', -400, keyboard_key=23, gamepad_key=3), button('乙', -600, keyboard_key=23, gamepad_key=0)]}})
        level = self.tmp / 'out' / 'level'
        book = Book((level / 'level.gil').read_bytes())
        layout = {row['name']: row for row in controls(book).values() if row['in'] == 1073741825}
        # Built-in HUD widgets use their own display component, distinct from custom controls.
        skill = next(block for block in vals(fields(layout['技能区'].record), 505) if get(block, 502, 0) == 18)
        self.assertEqual(get(get(get(skill, 503), 14), 502, 0), 1)
        self.assertIn('退出按钮', layout)
        self.assertEqual((layout['前']['row']['key'], layout['前']['row']['gamepad_key']), (31, 1))
        self.assertFalse({'key', 'gamepad_key'} & layout['左']['row'].keys())
        self.assertEqual((layout['甲']['row']['key'], layout['甲']['row']['gamepad_key']), (23, 3))
        self.assertNotIn('gamepad_key', layout['乙']['row'])
        trial = read_json(level / 'trial.json')
        self.assertIn('button_key_conflict', {r['kind'] for r in trial['problems']})
        self.assertEqual({r['name'] for r in trial['native_buttons'] if 'blocked' in r}, {'后', '外', '空'})
        cases = {name: {'steps': [{'press': name}]} for name in ('隐藏', '空', '后', '外')}
        cases['冷却'] = {'steps': [{'press': '前'}, {'press': '前'}]}
        cases['点到'] = {'steps': [{'press': '前'}, {'wait': 1}, {'press': '前'}, {'press': '左', 'expect': {'variables': {'hits': 3}}}]}
        rows = {r['name']: r for r in walk(book, cases)}
        for name, reason in [('隐藏', '没有'), ('空', '玩家节点图'), ('后', '遮挡'), ('外', '画面内'), ('冷却', '冷却')]:
            self.assertEqual(rows[name]['status'], 'failed')
            self.assertIn(reason, rows[name]['message'])
        self.assertEqual(rows['点到']['status'], 'passed', rows['点到'])
        hits = [event['hit']['hit_px'] for event in rows['点到']['events'] if event['kind'] == 'press']
        self.assertEqual(hits[0], [800, 450])
        self.assertLess(hits[-1][0], 710)

    def test_a_script_cannot_be_clicked_by_name_through_another_control(self):
        from miliastra.play.book import Book
        from miliastra.play.routes import play as walk

        made(self.tmp, ORDER, {'order.lua': ORDER_SCRIPT.replace('k * 200 - 400', '0')})
        book = Book((self.tmp / 'out' / 'level' / 'level.gil').read_bytes())
        hidden, top = walk(book, {'挡住': {'steps': [{'press': 'B1'}]}, '顶层': {'steps': [{'press': 'B3'}]}})
        self.assertEqual(hidden['status'], 'failed')
        self.assertIn('没有命中', hidden['message'])
        self.assertEqual(top['status'], 'passed', top)

    def test_tap_preserves_the_visible_edge_and_exact_target_in_replay(self):
        from miliastra.play.book import Book
        from miliastra.play.feedback import _validate, replay
        from miliastra.play.live import Session

        script = ORDER_SCRIPT.replace('"B" .. k', 'k == 2 and "cover" or "same"').replace('k * 200 - 400', '({-200, -160, 805})[k]')
        made(self.tmp, ORDER, {'order.lua': script})
        raw = (self.tmp / 'out' / 'level' / 'level.gil').read_bytes()
        session = Session(Book(raw), '边缘', {})
        try:
            frame, = session.handle({'type': 'fresh', 'players': 1, 'record': True})
            seat = frame['seats'][0]
            self.assertIn({'x': 1572.5, 'y': 450, 'w': 55, 'h': 120}, seat['screen']['hot'])
            screen = session.game.world.screens[session.game.world.players[0]]
            edge = screen.hit(1598, 450)['id']
            self.assertFalse(screen.click(edge, (.5, .5))['pressed'])  # explicit centre is outside
            self.assertTrue(screen.click(edge)['pressed'])
            self.assertEqual(session.observed()[0]['text']['Text'], '第1')
            session.handle({'type': 'fresh', 'players': 1, 'record': True})
            frame, = session.handle({'type': 'tap', 'seat': 0, 'x': 550.25, 'y': 450})
            self.assertEqual(frame['seats'][0]['text']['Text'], '没点对')
            session.handle({'type': 'press', 'seat': 0, 'words': 'Again'})
            session.handle({'type': 'step', 'directions': [[0, 0]]})
            frame, = session.handle({'type': 'tap', 'seat': 0, 'x': 1598, 'y': 450})
            self.assertEqual(frame['seats'][0]['text']['Text'], '第1')
            trace = session.handle({'type': 'save'})[0]['value']['trace']
        finally:
            session.game.close()
        self.assertEqual(trace['actions'], [['tap', 1, 550.25, 450], ['press', 1, 'Again'], [1, 0, 0], ['tap', 1, 1598, 450]])
        self.assertEqual(replay(raw, trace, self.tmp)['replay'], 'matched_walk')
        for tap in (['tap', 0, 2, 1], ['tap', 1, True, 1], ['tap', 1, float('nan'), 2], ['tap', 1, -1, 1], ['tap', 1, 0, 900], ['tap', 1, 1600, 2]):
            with self.assertRaisesRegex(ValueError, '点击记录'):
                _validate(dict(trace, actions=[tap]), [1])

    def test_a_screen_is_played_by_pressing_what_it_shows(self):
        from miliastra.play.book import Book
        from miliastra.play.routes import play as walk

        made(self.tmp, ORDER, {'order.lua': ORDER_SCRIPT})
        raw = (self.tmp / 'out' / 'level' / 'level.gil').read_bytes()
        rows = walk(Book(raw), {'按对': {'steps': [{'press': 'B3'}, {'press': 'B1'}, {'press': 'B2', 'expect': {'text': {'Text': '赢啦'}}}]},
                                '按错再来': {'steps': [{'press': 'B1', 'expect': {'text': {'Text': '没点对'}}},
                                                   {'press': 'Again', 'expect': {'text': {'Text': '从小到大点'}}},
                                                   {'reconnect': True, 'expect': {'text': {'Text': '从小到大点'}}}]},
                                '没有的按钮': {'steps': [{'press': 'B9'}]}})
        self.assertEqual([r['status'] for r in rows], ['passed', 'passed', 'failed'], [r.get('message') for r in rows])

    def test_a_walk_on_the_page_is_played_again_the_same_way(self):
        from miliastra.client.feedback import review
        from miliastra.play.book import Book
        from miliastra.play.live import Session

        made(self.tmp, DRAWBRIDGE)
        level = self.tmp / 'out' / 'level'
        version = read_json(level / 'manifest.json')['version']
        session = Session(Book((level / 'level.gil').read_bytes()), '落桥', {k: version[k] for k in ('work_id', 'revision', 'level_sha256')})
        ready, frame = session.handle({'type': 'start'})
        self.assertEqual((ready['type'], frame['seats'][0]['text']), ('ready', {'航标': '踩亮岸灯，放下折桥'}))
        self.assertEqual(session.scene['seats'], [1])
        session.handle({'type': 'fresh', 'players': 1, 'record': True})
        for _ in range(12):                                # onto the lamp
            frame, = session.handle({'type': 'step', 'directions': [[0, 1000]], 'steps': 3})
        self.assertEqual(frame['seats'][0]['text'], {'航标': '桥正在落下，请稍等'})
        frame, = session.handle({'type': 'step', 'directions': [[0, 1000]], 'steps': 3})
        self.assertEqual(frame['movement'], ['obstacle'])  # the bridge is still standing up
        path, = session.handle({'type': 'plan', 'seat': 0, 'goal': [0, 16.9], 'id': 7})
        self.assertEqual((path['id'], path['path'][-1]), (7, [0, 16.9]))
        saved, = session.handle({'type': 'save', 'note': '桥落得太慢'})
        value = saved['value']
        self.assertEqual((value['schema'], value['level_sha256'], value['trace']['ticks']), ('miliastra-feedback/v1', version['level_sha256'], 39))
        session.game.close()

        feedback = self.tmp / '反馈.json'
        write_json(feedback, value)
        again = review(self.tmp / 'out', feedback, self.tmp / '重放')
        self.assertEqual((again['replay'], again['differences']), ('matched_walk', []), again)
        self.assertEqual(again['interruptions'][0]['reason'], 'obstacle')
        value['trace']['observed'][0]['text']['航标'] = '桥已落稳，走到对岸'
        write_json(feedback, value)
        self.assertEqual(review(self.tmp / 'out', feedback, self.tmp / '不同')['differences'], [{'player': 1, 'field': 'text'}])
        for bad in ({'mode': 'tap'}, {'players': 2}, {'ticks': 40}, {'actions': [['press', 2, 'B1']]}):
            write_json(feedback, dict(value, trace=dict(value['trace'], **bad)))
            with self.assertRaises(ValueError):
                review(self.tmp / 'out', feedback, self.tmp / '拒绝')
            self.assertFalse((self.tmp / '拒绝').exists())

    def test_goals_are_checked(self):
        for goals, why in (({'draw': {'text': '平'}}, 'win 和 lose'), ({'win': {'text': '赢', 'variable': 'a'}}, '中的一个'),
                           ({'win': {'variable': '分数'}}, '比较'), ({'win': {'text': []}}, '一段或几段')):
            with self.assertRaisesRegex(ValueError, why):
                checked_goals(goals)
        self.assertEqual(checked_goals({'win': {'variable': '分数', '>=': 3}})['win']['>='], 3)



class SavedLevelTests(unittest.TestCase):
    """What levels made in the editor do that made ones do not."""

    def test_structures_inside_structures_keep_their_field_names(self):
        from level_authoring import integer, msg, text
        from miliastra.play.book import held

        inner_kind = 1077936200
        count = integer(1, 3) + msg(2, integer(1, 3) + msg(2)) + msg(13, integer(1, 5))
        inner = integer(1, 25) + msg(2, integer(1, 25) + msg(2, integer(1, 1) + integer(2, inner_kind))) + msg(35, msg(1, count))
        rows = integer(1, 26) + msg(2, integer(1, 26)) + msg(36, msg(1, inner)) + text(501, '记录')
        outer = integer(1, 25) + msg(2, integer(1, 25)) + msg(35, msg(1, rows))
        self.assertEqual(held(outer, lambda kind: ['数量'] if kind == inner_kind else []), {'记录': [{'数量': 5}]})

    def test_events_inside_a_composite_are_heard(self):
        from editor_levels import editor_levels
        from miliastra.play.book import Book
        from miliastra.play.player import Memory, Play

        path = next(path for path in editor_levels() if '脉搏律动竞速' in path.name)
        book = Book(path.read_bytes())
        Play(book, Memory(), 'plays', seconds=30).run()
        waiting = [plan for plan in book.composites.values() if plan.events]
        self.assertTrue(waiting)
        self.assertTrue(any(site.runs for plan in waiting for sites in plan.events.values() for site in sites))


if __name__ == '__main__':
    unittest.main()
