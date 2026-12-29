"""Cross-check the complete action index and guard ambiguous animation requests."""
import unittest

from person_actions import presets
from platform_profiles import check
from resource_catalogue import search


class PersonActionTests(unittest.TestCase):
    def check_rules(self, body, action, version='7.3', **settings):
        report = check({'schema': 2, 'version': version, 'mode': 'beyond', 'objects': [
            {'id': 'actor', 'kind': 'person_model', 'body': body, 'action': action, 'settings': settings}]})
        return {r['rule'].split('.')[-1]: r['status'] for r in report['checks']}

    def test_body_specific_and_versioned(self):
        rows = list(presets())
        self.assertEqual((len(rows), len({r['body'] for r in rows}), len({r['line'] for r in rows})), (632, 9, 437))
        item, = search(query='孩童 跑动', resource_type='person_action')['resources']
        self.assertEqual((item['state'], item['cycle_seconds'], item['source']['line']), (1, 0.8, 420))
        self.assertIsNone(item['id'])
        self.assertEqual(search('7.2', resource_type='person_action')['matches'], 0)
        self.assertEqual(self.check_rules('老人', '点头', '7.2'), {'person_model': 'not_checked'})

    def test_unknown_and_ambiguous_do_not_supply_unique_preset(self):
        self.assertEqual(self.check_rules('少年女子', '前倾')['state'], 'not_checked')
        self.assertEqual(self.check_rules('成年男子', '行走')['state'], 'not_checked')
        self.assertEqual(self.check_rules('老人', '点头', state=8)['state'], 'passed')
        self.assertEqual(self.check_rules('孩童', '行走')['action'], 'failed')
        self.assertEqual(self.check_rules('老人', '点头', state=7)['action'], 'failed')
        with self.assertRaises(ValueError):
            self.check_rules('老人', '点头', state=True)

    def test_outfit_and_mover(self):
        checks = self.check_rules('孩童', '跑动', outfit_body='老人', decoration=True,
                                  scale_change=True, requires_motion=True, has_mover=False)
        self.assertEqual([checks[k] for k in ('body', 'motion', 'editing')], ['failed'] * 3)
        self.assertEqual(self.check_rules('孩童', '跑动', requires_motion=True)['motion'], 'not_checked')
        self.assertEqual(self.check_rules('孩童', '跑动', requires_motion=True, has_mover=True)['motion'], 'passed')
