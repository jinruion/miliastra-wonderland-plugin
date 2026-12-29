"""Exercise library edits through the same field guard as a user plan."""
from pathlib import Path
import unittest

from authoring_io import sha
from level_authoring import initial_level
from miliastra.native.changes import apply_plan, plan, protected_bytes
from miliastra.native.core import apply
from miliastra.native.model_gia import add_elements_to_gil, normalize
from miliastra.native.scene_edits import _library, append_library_entries, prefab_library, prefab_tab


class PrefabTabsTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        elements = normalize({'schema': 1, 'elements': [
            {'key': k, 'parts': [{'shape': 'cube'}]} for k in ['first', 'second']]})
        cls.before, cls.ids = add_elements_to_gil(initial_level('分类'), elements)

    def test_move_rename_restore(self):
        item = self.ids['first']
        after, report = apply(self.before, {'schema': 2, 'base_sha256': sha(self.before),
            'allowed_top_level_fields': [6], 'operations': [
                {'op': 'prefab_tab', 'name': '建筑', 'template_ids': [item]},
                {'op': 'prefab_tab', 'tab_id': 3, 'name': '房屋'}]}, Path('.'))
        pages = prefab_library(after)['tabs']
        self.assertEqual(pages[-1], dict(name='房屋', tab_id=3, template_ids=[item]))
        self.assertEqual(pages[0]['template_ids'], [self.ids['second']])
        self.assertTrue(protected_bytes(self.before, after, [6])['unchanged'])
        section = _library(after)[0]
        self.assertEqual(append_library_entries(section, 6, 100, [item]), section)
        restored, _ = prefab_tab(after, {'op': 'prefab_tab', 'tab_id': 2, 'template_ids': [item]})
        self.assertEqual(prefab_library(restored)['tabs'][-1]['template_ids'], [])
        self.assertEqual(set(prefab_library(restored)['tabs'][0]['template_ids']), set(self.ids.values()))

    def test_reviewed_plan(self):
        operation = dict(op='prefab_tab', name='指示牌', template_ids=[self.ids['second']])
        record = plan(self.before, dict(schema=2, base_sha256=sha(self.before),
                      allowed_top_level_fields=[6], operations=[operation]), Path('.'), Path('.'))
        after, report = apply_plan(self.before, record, Path('.'))
        self.assertEqual(record['result_sha256'], sha(after))
        self.assertEqual(record['plan_sha256'], report['plan_sha256'])
        self.assertEqual(prefab_library(after)['tabs'][-1]['template_ids'], [self.ids['second']])

    def test_invalid(self):
        for options in [dict(tab_id=2, name='改名'), dict(tab_id=999, name='不存在'),
                        dict(name=' '), dict(name='A', template_ids=[1, 1]),
                        dict(name='A', template_ids=[12345]), dict(template_ids=[self.ids['first']])]:
            with self.subTest(options=options), self.assertRaises(ValueError):
                prefab_tab(self.before, {'op': 'prefab_tab', **options})
