"""Exercise version selection through the shipped CLI and stdio MCP server."""
import asyncio
from collections import Counter
import json
import subprocess
import sys
import unittest

from mcp import Client, StdioServerParameters

from authoring_io import PLUGIN, read_json
from check_platform_sources import COMMITS, compare_body
from platform_profiles import _profile, check, difference, selection, show
from platform_version import DEFAULT_VERSION

CLI = [sys.executable, '-X', 'utf8', '-B', str(PLUGIN / 'scripts/qianxing.py')]


class PlatformConsistencyTests(unittest.TestCase):
    def test_reviewed_guide_coverage(self):
        self.assertEqual(DEFAULT_VERSION, '7.3')
        index, _, records, digest = selection()
        self.assertEqual(len(records), 226)
        self.assertEqual(set(records), set(index['documents']))
        sources = read_json(PLUGIN / 'scripts/knowledge-sources.json')['sources']
        self.assertEqual(digest, sources['platform_catalogue']['sha256'])
        excluded = {item['path']: item['sha256'] for item in
                    read_json(PLUGIN / 'PUBLIC_SOURCES.json')['excluded_unverified_files']}
        for key, row in records.items():
            with self.subTest(article=key):
                self.assertEqual(row['requested_version'], row['source_version'])
                self.assertFalse(row['inherited'])
                self.assertEqual(row['commit'], COMMITS[DEFAULT_VERSION])
                self.assertIn('/' + row['commit'] + '/', row['mirror_url'])
                self.assertIn('/' + key + '_', row['mirror_url'])
                self.assertTrue(row['official_url'].endswith('/' + key))
                self.assertEqual(excluded[row['source_path']], row['source_sha256'])
                self.assertTrue(row['notes'])
                self.assertTrue(all(note.strip() for note in row['notes']))
                review = row['review']
                if review['status'] != 'added':
                    previous = index['documents'][key]['versions']
                    self.assertEqual(review['baseline_version'], '7.2' if '7.2' in previous else '7.1')
                    self.assertRegex(review['baseline_mirror_sha256'], '^[0-9a-f]{64}$')
        self.assertEqual(Counter(row['review']['status'] for row in records.values()),
                         {'same_body': 137, 'media_or_spacing': 14, 'text_changed': 71, 'added': 4})
        self.assertEqual(show('7.3', 'mhlgj60615uw')['knowledge_status'], 'review_required')
        self.assertEqual(show('7.3', 'mhsok60iqlxk')['content_scope'], 'navigation')
        self.assertEqual(show('7.2', 'mh6rh59iil2i')['content_scope'], 'index_only')
        for key in ('mh2crq9jzueq', 'mh65asiyhv2k', 'mholjx05ji8w'):
            self.assertIn('获取类型', show('7.3', key)['content'])
            self.assertEqual(records[key]['review']['status'], 'text_changed')

    def test_document_changes_and_rule_decisions(self):
        self.assertEqual(compare_body('A', 'A'), 'same_body')
        self.assertEqual(compare_body('A ![](x)', 'A ![](y)'), 'media_or_spacing')
        self.assertEqual(compare_body('输入 ![](x)', '输出 ![](y)'), 'text_changed')
        for pair in (('7.2', '7.3'), ('7.3', '7.2')):
            self.assertEqual(difference(*pair, 'mh74ae9fsg8i')['counts']['unchanged'], 1)
            self.assertEqual(difference(*pair, 'mh2crq9jzueq')['counts']['changed'], 1)
        for mode in ('classic', 'beyond'):
            _, rules, _, _, _ = _profile(DEFAULT_VERSION, mode)
            self.assertEqual(set(rules.values()), {'enabled'})
        result = check({'schema': 2, 'mode': 'classic', 'objects': []})
        self.assertEqual(result['profile']['version'], DEFAULT_VERSION)
        self.assertFalse(result['artifact_verified'])

    def test_cli_and_mcp_choose_the_same_version(self):
        async def run():
            server = StdioServerParameters(command=CLI[0], args=[*CLI[1:], 'mcp', 'serve'])
            async with Client(server) as client:
                for operation, inputs, command in (
                    ('docs_search', {'query': '预设按钮控件'}, ['docs', 'search', '预设按钮控件']),
                    ('docs_search', {'query': '怎么做电梯'}, ['docs', 'search', '怎么做电梯']),
                    ('api_lookup', {'symbol': 'ClientUIBaseControl.SetVisible'},
                     ['knowledge', 'api', 'ClientUIBaseControl.SetVisible']),
                    ('nodes_lookup', {'query': '创建实体', 'scope': 'server'},
                     ['nodes', '创建实体', '--scope', 'server']),
                    ('resources_lookup', {'query': '51097', 'resource_type': 'sound'},
                     ['resources', 'search', '51097', '--type', 'sound', '--limit', '20']),
                    ('resources_lookup', {'query': '10000147', 'resource_type': 'character'},
                     ['resources', 'search', '10000147', '--type', 'character', '--limit', '20']),
                ):
                    with self.subTest(operation=operation):
                        result = await client.call_tool(operation, inputs)
                        self.assertFalse(result.is_error, result)
                        actual = result.structured_content['result']
                        if operation == 'docs_search':
                            actual = actual['matches']
                            if inputs['query'] == '怎么做电梯':
                                self.assertEqual(actual['tasks'][0]['id'], 'moving-platform')
                            else:
                                self.assertEqual(actual['documents'][0]['content_scope'], 'rule_notes')
                        expected = json.loads(subprocess.check_output([*CLI, *command], timeout=40))
                        self.assertEqual(actual, expected)
                        self.assertEqual(actual.get('requested_version', actual.get('version')), DEFAULT_VERSION)
                        if operation == 'nodes_lookup':
                            evidence = actual['nodes'][0]['port_evidence']
                        elif operation == 'api_lookup':
                            evidence = actual['matches'][0]['official_rule']
                        elif operation == 'resources_lookup':
                            evidence = actual['resources'][0]
                        else:
                            evidence = actual['documents'][0]
                        self.assertEqual(evidence['source_version'], DEFAULT_VERSION)
                        bad = await client.call_tool(operation, {**inputs, 'version': '9.9'})
                        self.assertEqual(bad.structured_content['status'], 'failed')
                legacy = await client.call_tool('nodes_lookup', {'query': '创建实体', 'version': '7.2'})
                expected = json.loads(subprocess.check_output([*CLI, 'nodes', '创建实体', '--version', '7.2'],
                                                              timeout=40))
                self.assertEqual(legacy.structured_content['result'], expected)
                self.assertEqual(expected['nodes'][0]['port_evidence']['source_version'], '7.1')
                text = json.loads(subprocess.check_output([*CLI, 'api', 'SetVisible', '--version', '7.2'], timeout=40))
                self.assertEqual(text['source_metadata']['related_official_document']['source_version'], '7.1')

        asyncio.run(run())


if __name__ == '__main__':
    unittest.main()
