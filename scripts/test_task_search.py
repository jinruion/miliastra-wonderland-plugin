"""Exercise linked guide results using the ordinary CLI/MCP search backend."""
import unittest

from authoring_io import PLUGIN
from platform_profiles import documents, search
from task_search import EXAMPLES, TASKS


class TaskSearchTests(unittest.TestCase):
    def test_elevator_without_an_article_named_elevator(self):
        result = search('7.3', '怎么做能载人的电梯？', 4)
        self.assertEqual([row['id'] for row in result['documents']],
                         ['mhnmcmipncrg', 'mhuqbn9yn5bu', 'mhn9vpia00qc', 'mho2hirgodxi'])
        task, = result['tasks']
        self.assertEqual([r['topic'] for r in task['steps']], ['平台运动', '踏面碰撞', '角色搭乘', '性能限制'])
        self.assertIn('编辑器试玩', task['steps'][2]['suggestion'])
        self.assertTrue((PLUGIN / task['example']).is_file())

    def test_links_resolve_and_limits_are_shared(self):
        guide = documents('7.3')
        for key, (_, _, links) in TASKS.items():
            self.assertTrue(all(ident in guide for ident, _, _ in links), key)
        for key in EXAMPLES:
            self.assertTrue((PLUGIN / 'samples' / 'worked-examples' / key / 'game.json').is_file())
        result = search('7.3', '多人分队和限时挑战的倒计时', 3)
        self.assertEqual(len(result['tasks']), 2)
        visible = {row['id'] for row in result['documents']}
        self.assertEqual(len(visible), 3)
        for task in result['tasks']:
            self.assertTrue(all(s['document'] in visible for s in task['steps']))

    def test_explicit_lookups_and_old_versions(self):
        self.assertNotIn('tasks', search('7.2', '电梯'))
        for query in ('mhb4giryqciu', 'https://act.mihoyo.com/ys/ugc/tutorial/detail/mhb4giryqciu'):
            self.assertEqual(search('7.3', query)['matches'], 1)
        for title in ('玩家通知', '镜像存档'):
            result = search('7.3', title)
            self.assertEqual(result['documents'][0]['title'], title)
            self.assertIn('tasks', result)
