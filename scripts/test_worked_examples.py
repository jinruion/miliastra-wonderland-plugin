"""Build the public examples from their actual files and inspect the resulting GILs."""
import tempfile
import unittest
from pathlib import Path

from authoring_io import PLUGIN, read_json, sha
from game_read import read
from miliastra.native.scene_edits import read_path_movers
from miliastra.play.world import World
from production_core import produce


class WorkedExamples(unittest.TestCase):
    def build(self, key):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        spec = PLUGIN / 'samples/worked-examples' / key / 'game.json'
        report = produce(spec, root / 'build')
        self.assertEqual(report['status'], 'passed')
        self.assertEqual(report['trial']['errors'], 0, report['trial'])
        self.level = root / 'build/level'
        path = self.level / 'level.gil'
        self.data = path.read_bytes()
        opened = read(path, root / 'read')
        self.assertEqual(opened['platform_version'], '7.3')
        self.assertEqual((root / 'read/level/level.gil').read_bytes(), self.data)
        self.records = root / 'read/source/records'
        return read_json(self.level / 'trial.json')

    def test_multiplayer(self):
        self.build('multiplayer')
        settings = read_json(self.records / 'settings.json')
        self.assertEqual(settings['groups'][0]['most_players'], 16)
        self.assertEqual([row['name'] for row in settings['respawns']], ['营地', '前哨'])
        world = World(self.data, players=16, scripts=False)
        self.assertEqual([player.faction for player in world.players], [1, 4] * 8)
        self.assertEqual([player.character.home[0][0] for player in world.players], [8, -8] * 8)

    def test_moving_platform(self):
        route, = self.build('moving-platform')['routes']
        self.assertEqual(route['status'], 'passed')
        self.assertEqual([row['state']['objects']['升降台']['position_m'][1] for row in route['steps']], [0.1, 3.1, 0.1])
        deck = read_json(self.level / 'scene/motion-readback.json')['models']['deck']
        self.assertEqual((deck['active'], deck['loop'], deck['waypoints']), (True, 'bounce', 3))
        movers = read_path_movers(self.data, deck['entity_ids'][0])
        self.assertEqual(movers, read_path_movers(self.data, deck['template_id'], 4))
        self.assertTrue(movers)

    def test_timed_trigger(self):
        routes = self.build('timed-trigger')['routes']
        self.assertEqual([r['status'] for r in routes], ['passed', 'passed'])
        self.assertEqual({r['steps'][-1]['state']['result'] for r in routes}, {'win', 'lose'})

    def test_client_button(self):
        self.build('client-button')
        screen = read_json(self.level / 'screen/screen.json')
        self.assertEqual(screen['gil_binding']['sha256'], sha(self.data))
        self.assertEqual(screen['checks']['assertions'], {'executed': 4, 'status': 'passed'})
