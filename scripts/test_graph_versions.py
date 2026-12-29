"""Use the same node in two target versions, including standalone GIA checks."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from graph_validation import check
from level_authoring import initial_level, set_section
from level_inventory import container, unique
from miliastra.native.core import audit
from miliastra.native.new_graph import add_graph
from node_build import build
from node_contracts import catalog
from platform_version import SERVER_ADDED_73, node_version_error

NICKNAME = '''"""
graph_id: demo
graph_name: 昵称
graph_type: server
"""
class Demo:
    def on_玩家昵称获取时(self, 昵称请求事件名称: "字符串"):
        打印字符串(self.game, 字符串=昵称请求事件名称)
'''


class VersionCheck(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.source, self.job, self.out = (self.root / f for f in ('code.py', 'job.json', 'out'))
        self.source.write_text(NICKNAME, encoding='utf-8')

    def spec(self, **extra):
        job = {'schema': 1, 'graphs': [{'source': self.source.name}], **extra}
        self.job.write_text(json.dumps(job), encoding='utf-8')

    def test_same_node_in_both_versions(self):
        for version in ('7.2', '7.3'):
            with self.subTest(version=version):
                base = initial_level('demo', platform_version=version)
                (self.root / 'base.gil').write_bytes(base)
                self.spec(base_gil='base.gil')
                allowed = version == '7.3'
                self.assertEqual(bool(catalog('4549', version=version)['matches']), allowed)
                self.assertEqual(check(self.source, job_path=self.job)['status'], 'passed' if allowed else 'failed')
                if allowed:
                    build(self.job, self.out)
                    self.assertEqual(audit((self.out / 'level.gil').read_bytes())['status'], 'passed')
                else:
                    with self.assertRaisesRegex(ValueError, '4549'):
                        build(self.job, self.out)
                    self.assertFalse(self.out.exists())
                    self.spec(base_gil='base.gil', platform_version='7.3')
                    with self.assertRaisesRegex(ValueError, 'base_gil'):
                        build(self.job, self.out)

    def test_imported_and_unstamped(self):
        fresh, _ = add_graph(initial_level('demo'), NICKNAME)
        old = initial_level('demo', platform_version='7.2')
        for key in (29, 43):
            fresh = set_section(fresh, key, unique(container(old)[1], key))
        issue, = audit(fresh, strict=False)['issues']
        self.assertEqual(issue['code'], 'node.platform_version')
        self.assertEqual(issue['native_locator'][-1], 4549)
        with self.assertRaises(ValueError):
            audit(fresh, platform_version='7.3')
        self.spec(platform_version='7.1')
        self.assertEqual(check(self.source, job_path=self.job)['status'], 'failed')
        with self.assertRaisesRegex(ValueError, '4549'):
            build(self.job, self.out)
        self.assertFalse(self.out.exists())
        self.spec(platform_version='7.3')
        build(self.job, self.out)
        gia, = self.out.rglob('*.gia')
        self.assertEqual(audit(gia.read_bytes())['node_version_check'], 'not_checked')
        self.assertEqual(audit(gia.read_bytes(), platform_version='7.2')['status'], 'failed')

    def test_production_context_and_independent_scene(self):
        graph = self.root / 'graphs.json'
        graph.write_text(json.dumps({'schema': 1, 'graphs': [{'source': self.source.name}]}))
        job = {'schema': 2, 'level': {'spec': 'level.json'}, 'graphs': {'spec': graph.name}}
        self.job.write_text(json.dumps(job))
        base = self.root / 'level.json'
        base.write_text(json.dumps({'platform_version': '7.2'}))
        self.assertEqual(check(self.source, job_path=self.job)['status'], 'failed')
        base.write_text('{}')
        (self.root / 'map.json').write_text(json.dumps({'version': '7.2'}))
        job['scene'] = {'spec': 'map.json'}
        self.job.write_text(json.dumps(job))
        self.assertEqual(check(self.source, job_path=self.job)['status'], 'failed')
        job['scene']['into_level'] = False
        self.job.write_text(json.dumps(job))
        self.assertEqual(check(self.source, job_path=self.job)['status'], 'passed')

    def test_unrecognized_editor_is_still_readable(self):
        base = initial_level('demo', platform_version='7.2').replace(b'7.2.0', b'7.0.0')
        (self.root / 'old.gil').write_bytes(base)
        self.spec(base_gil='old.gil')
        self.source.write_text(NICKNAME.split('    def on_')[0] +
                               '    def on_实体创建时(self):\n        打印字符串(self.game, 字符串="ok")\n',
                               encoding='utf-8')
        build(self.job, self.out)
        self.assertEqual(audit((self.out / 'level.gil').read_bytes())['node_version_check'], 'not_checked')

    def test_existing_incompatible_graph_is_not_attributed_to_new_source(self):
        raw, _ = add_graph(initial_level('demo'), NICKNAME)
        (self.root / 'old.gil').write_bytes(raw.replace(b'7.3.0', b'7.2.0'))
        self.spec(base_gil='old.gil', platform_version='7.2')
        self.source.write_text(NICKNAME.split('    def on_')[0].replace('昵称', '另一张图') +
                               '    def on_实体创建时(self):\n        打印字符串(self.game, 字符串="ok")\n',
                               encoding='utf-8')
        self.assertEqual(check(self.source, job_path=self.job)['status'], 'passed')
        build(self.job, self.out)
        self.assertEqual(audit((self.out / 'level.gil').read_bytes())['status'], 'failed')

    def test_known_deltas(self):
        for ident in SERVER_ADDED_73:
            for target in ('7.1', '7.2'):
                self.assertTrue(node_version_error(ident, target))
            for target in ('7.3', None, 'future'):
                self.assertIsNone(node_version_error(ident, target))
