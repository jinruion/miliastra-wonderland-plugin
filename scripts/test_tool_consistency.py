"""Cross-check public adapters, current knowledge, generation budgets and offline evidence."""
import asyncio
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

from mcp import Client, StdioServerParameters

from authoring_io import PLUGIN, read_json, sha_file, write_json
from project_target import discover, resolve_target

CLI = [sys.executable, '-X', 'utf8', '-B', str(PLUGIN / 'scripts/qianxing.py')]


class ToolConsistency(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)

    def test_bound_project_cli_and_stdio(self):
        scene = self.root / 'map'
        scene.mkdir()
        write_json(self.root / 'game.json', {'schema': 'miliastra-game/v1', 'scene': 'map/layout.json'})
        write_json(scene / 'layout.json', {'version': '7.2', 'mode': 'classic', 'catalogues': ['extra.json']})
        source = scene / 'source.txt'
        source.write_bytes(b'local')
        row = {'type': 'item', 'id': 32345, 'name': '自制', 'mode': 'classic', 'dimensions': None,
               'dependencies': [], 'source': {'path': source.name, 'sha256': sha_file(source), 'line': 1}}
        write_json(scene / 'extra.json', {'schema': 2, 'version': '7.2', 'resources': [row]})

        def cli(*args):
            return json.loads(subprocess.check_output([*CLI, *args, '--project', str(self.root)]))

        async def run():
            server = StdioServerParameters(command=CLI[0], args=[*CLI[1:], 'mcp', 'serve', '--project', str(self.root)])
            async with Client(server) as client:
                async def lookup(operation, **args):
                    reply = await client.call_tool(operation, args)
                    self.assertFalse(reply.is_error, reply)
                    self.assertEqual(reply.structured_content['status'], 'passed', reply)
                    return reply.structured_content['result']

                for name in ('自制', '金币', '１００００００２'):
                    result = await lookup('resources_lookup', query=name)
                    self.assertEqual(result, cli('resources', 'search', name))
                    self.assertGreater(result['matches'], 0)
                self.assertEqual((await lookup('capabilities'))['platform_target_version'], '7.2')
                nodes = await lookup('nodes_lookup', query='请求玩家昵称')
                self.assertEqual(nodes, cli('nodes', '请求玩家昵称'))
                self.assertEqual(nodes['requested_version'], '7.2')
                self.assertEqual((await lookup('api_lookup', symbol='SetVisible'))['requested_version'], '7.2')
                docs = await lookup('docs_search', query='预设按钮控件')
                self.assertEqual(docs['matches'], cli('docs', 'search', '预设按钮控件'))
                result = await lookup('resources_lookup', version='7.3', query='达妮卡')
                self.assertEqual(result['matches_by_type'], {'character': 1})

        asyncio.run(run())
        from resource_catalogue import stage_catalogues, search
        output = self.root / 'portable'
        output.mkdir()
        names = stage_catalogues('7.2', scene, ['extra.json'], output)
        shutil.rmtree(scene)
        self.assertEqual(search('7.2', '自制', catalogues=[output / names[0]])['matches'], 1)

    def test_legacy_and_unknown_targets_do_not_switch_builds(self):
        staged = self.root / 'source'
        staged.mkdir()
        write_json(staged / 'game.json', {'schema': 'miliastra-game/v1'})
        write_json(staged / 'scene.json', {'version': '7.2', 'mode': 'beyond'})
        self.assertEqual(discover(self.root)['version'], '7.2')
        write_json(staged / 'game.json', {'schema': 'miliastra-game/v1', 'scene': {'version': '7.3'}})
        with self.assertRaisesRegex(ValueError, '不一致'):
            discover(self.root)
        write_json(staged / 'scene.json', {'version': None})
        write_json(staged / 'game.json', {'schema': 'miliastra-game/v1'})
        with self.assertRaisesRegex(ValueError, '版本未知'):
            resolve_target(discover(self.root))
        write_json(staged / 'game.json', {'schema': 'miliastra-game/v1', 'scene': '../../outside.json'})
        with self.assertRaises(ValueError):
            discover(self.root)

    def test_untyped_search_keeps_provenance_and_counts_before_limit(self):
        from resource_catalogue import search
        for word, kind in [('金币', 'image'), ('20001038', 'model'), ('达妮卡', 'character')]:
            result = search(query=word, limit=1)
            self.assertIn(kind, result['matches_by_type'])
            self.assertEqual(result['matches'], sum(result['matches_by_type'].values()))
            self.assertEqual(len(result['resources']), 1)
        self.assertEqual(search(query='界面音效 按钮点击')['resources'][0]['source_version'], '7.1')

    def test_limits_and_registered_actions(self):
        from capabilities import CAPABILITIES, capabilities_summary
        from miliastra.native.model_gia import MAX_PARTS
        from miliastra.native.terrain_layout import CELL_BUDGET
        from platform_limits import check_usage
        from platform_profiles import profile
        table = profile('7.3', 'beyond')['limit_registry']
        actions = capabilities_summary()['actions']
        self.assertEqual(set(actions), set(CAPABILITIES))
        self.assertNotIn('host', set().union(*actions.values()))
        self.assertIn('modify', actions['native_changes'])
        self.assertEqual(actions['knowledge'], ['query'])
        rows = check_usage(table, {'controls_per_group': 1001, 'parts_per_element': MAX_PARTS,
                                   'terrain_cells': CELL_BUDGET, 'unreported': 1})
        self.assertEqual([(r['kind'], r['status']) for r in rows[:2]],
                         [('official', 'failed'), ('plugin_budget', 'passed')])
        self.assertEqual([r.get('remaining') for r in rows[2:]], [0, 0, None])
        self.assertEqual(rows[-1]['status'], 'not_checked')
        self.assertNotIn('controls_on_screen', profile('7.2', 'classic')['limit_registry']['official'])

    def test_table_only_nodes_are_not_compiler_signatures(self):
        from node_contracts import catalog, library
        from node_table import nodes
        from platform_version import SERVER_ADDED_73
        self.assertEqual(catalog()['matches'], len(nodes()))
        compiled = {row['id'] for row in library()}
        for ident in SERVER_ADDED_73:
            title = nodes()[ident]['zh']
            current = catalog(title, 'server')['nodes'][0]
            self.assertEqual(current['type_id'], ident)
            self.assertEqual('generate' in current['actions'], ident in compiled)
            for old in ('7.1', '7.2'):
                self.assertNotIn(ident, {n['type_id'] for n in catalog(title, version=old)['nodes']})
        for ident in (833, 200236):
            node = catalog(str(ident))['nodes'][0]
            self.assertEqual(node['actions'], ['query'])
            self.assertIsNone(node['signature'])
            self.assertIn('raw_ports', node)
        for ident in (4553, 4556, 4560):
            node = catalog(str(ident))['nodes'][0]
            self.assertEqual(node['actions'], ['query', 'generate'])
            self.assertTrue(node['signature'])
            self.assertEqual(node['introduced_in'], '7.3')
            self.assertIn('启用的镜像存档结构体' if ident == 4560 else '已绑定同一普通结构体', node['description'])
            for old in ('7.1', '7.2'):
                self.assertNotIn(ident, {r['type_id'] for r in catalog(str(ident), version=old)['nodes']})

    def test_named_click_requires_a_hit_on_the_visible_part(self):
        from client_preview import run
        folder = self.root / 'button'
        shutil.copytree(PLUGIN / 'samples/screen-button', folder)
        project = read_json(folder / 'project.json')
        spec = read_json(folder / 'preview.json')
        spec['case']['events'] = [{'kind': 'click', 'name': 'Action', 't': 0}]
        path = folder / 'preview.json'
        write_json(path, spec)
        controls = project['root']['children']
        controls[0]['anchoredPositionX'] = 810
        write_json(folder / 'project.json', project)
        self.assertEqual(run(path, None)['validation']['lua_model'], 'passed')
        controls.append({'name': 'Cover', 'kind': 'button', 'sizeDeltaX': 200, 'sizeDeltaY': 100,
                         'anchoredPositionX': 760})
        write_json(folder / 'project.json', project)
        with self.assertRaisesRegex(ValueError, '不可点击'):
            run(path, None)

    def test_delivery_evidence_rejects_another_level_or_case(self):
        from verification import game_validation, replay_digest, validation
        from client_preview import runtime_digest
        digest = 'a' * 64
        legacy = validation({'editor_tested': True, 'playable_level_verified': True, 'host': 'passed'})
        self.assertEqual((legacy['editor'], legacy['host']), ('not_checked', 'not_checked'))
        self.assertEqual(len(legacy['unverified_claims']), 3)
        play = {'case': {'events': []}, 'scripts': [], 'gil': {'sha256': digest}}
        write_json(self.root / 'play.json', play)
        (self.root / 'screen').mkdir()
        write_json(self.root / 'screen/screen.json', {'gil_binding': play['gil'], 'runtime_sha256': runtime_digest(),
                   'status': 'passed', 'checks': {'assertions': {'executed': 1, 'status': 'passed'}},
                   'replay_sha256': replay_digest(play)})
        write_json(self.root / 'trial.json', {'level_sha256': digest, 'plays': [1]})
        status = game_validation(self.root, digest, {})
        self.assertEqual((status['native_graph_model'], status['lua_model']), ('passed', 'passed'))
        self.assertEqual((status['browser'], status['host']), ('not_checked', 'not_checked'))
        with self.assertRaisesRegex(ValueError, '原生试玩'):
            game_validation(self.root, 'b' * 64, {})
        play['case']['duration'] = 1
        write_json(self.root / 'play.json', play)
        with self.assertRaisesRegex(ValueError, '用例'):
            game_validation(self.root, digest, {})

    def test_new_source_deltas_and_legacy_snapshot(self):
        from knowledge import difference, snapshot
        old = self.root / 'before.json'
        new = self.root / 'after.json'
        data = snapshot()
        write_json(old, data)
        self.assertTrue({'models', 'media', 'node_ports', 'native_format'} <= data['sources'].keys())
        del data['records']['native_nodes']['4553']
        data['records']['models']['new'] = ['abc']
        write_json(new, data)
        result = difference(old, new)
        self.assertEqual(result['record_changes']['native_nodes']['removed'], ['4553'])
        self.assertEqual(result['record_changes']['models']['added'], ['new'])
        self.assertIn('simulation', result['affected_capabilities'])
        self.assertFalse(result['checks_executed'])
        del data['records']
        write_json(old, data)
        self.assertEqual(difference(old, new)['record_changes']['media']['status'], 'no_common_baseline')
