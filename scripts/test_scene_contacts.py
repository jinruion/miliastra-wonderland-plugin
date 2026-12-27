"""End-to-end seam checks through an independent GIL placement and character walk."""
import json
import unittest

from level_authoring import initial_level, integer, msg
from level_inventory import fields
from miliastra.native import model_gia, prefabs
from miliastra.native.hybrid_fit import fit
from miliastra.play.book import Book
from miliastra.play.routes import Run


class ContactTests(unittest.TestCase):
    def test_cross_partial_seam(self):
        cells = [[x, 10, z, [100, 120, 140]] for x in range(-8, 8)
                 for z in range(-8, 8 if x < 0 else 0)]
        source = json.dumps({'schema': 1, 'cell_m': .125, 'voxels': cells}).encode()
        spec, report, verify = fit(source, '.json', collision='proxy', max_colliders=2)
        self.assertEqual(report['proxy_parts'], 2)
        parts = model_gia.normalize(spec)
        decoded = model_gia.decode(model_gia.encode(parts))
        verify(decoded)
        data, ids = model_gia.add_elements_to_gil(initial_level('test'), parts)
        data, _ = prefabs.author_objects(data, {'op': 'instantiate_object_templates', 'instances': [
            {'key': 'a', 'name': 'deck', 'template_id': ids['fit-1'], 'position_m': [0, 0, 0]}]}, '.')
        run = Run(Book(data))
        player = run.world.players[0]
        run.world.space.teleport(player, (-.5, 1.375, -.5))
        for z in (-.001, 0, .001):
            self.assertEqual(run.ground.stand(-.5, z, 1.375)[1], 'clear')
        self.assertEqual(run.walk(player, [-.5, .5])['reason'], 'clear')
        self.assertNotEqual(run.ground.stand(.5, .5, 1.375)[1], 'clear')

    def test_crossed_strips_stay_inside_the_mask(self):
        cells = [[x, 0, z, [120]*3] for z, row in enumerate((range(6), range(3, 9))) for x in row]
        spec, _, verify = fit(json.dumps({'schema': 1, 'cell_m': .125, 'voxels': cells}).encode(),
                              '.json', collision='proxy', max_colliders=2)
        decoded = model_gia.decode(model_gia.encode(model_gia.normalize(spec)))
        verify(decoded)
        boxes = sorted((p for p in decoded[0]['parts'] if p['solid']), key=lambda p: p['position_m'][2])
        self.assertEqual(len(boxes), 2)
        for box, sign in zip(boxes, (1, -1)):
            self.assertAlmostEqual(box['position_m'][2] + sign * box['scale'][2]/2, .125)
        boxes[0]['position_m'][2] += .125
        with self.assertRaises(ValueError):
            verify(decoded)

    def test_empty_corners_and_distant_float32_contact(self):
        cells = [[x, y, z, [80]*3] for x in range(2) for y in range(2) for z in range(2)
                 if 0 < x+y+z < 3]
        spec, _, verify = fit(json.dumps({'schema': 1, 'cell_m': 1, 'voxels': cells}).encode(),
                              '.json', collision='proxy')
        decoded = model_gia.decode(model_gia.encode(model_gia.normalize(spec)))
        verify(decoded)
        for p in decoded[0]['parts']:
            if p['solid']:
                self.assertTrue(any(x-s/2 >= 1-1e-7 for x, s in zip(p['position_m'], p['scale'])))
                self.assertTrue(any(x+s/2 <= 1+1e-7 for x, s in zip(p['position_m'], p['scale'])))
        cells = [[x, 10, z+2000, [100]*3] for x in range(-8, 8) for z in range(-8, 8 if x < 0 else 0)]
        spec, _, verify = fit(json.dumps({'schema': 1, 'cell_m': .125, 'voxels': cells}).encode(),
                              '.json', collision='proxy')
        decoded = model_gia.decode(model_gia.encode(model_gia.normalize(spec)))
        verify(decoded)
        boxes = sorted((p for p in decoded[0]['parts'] if p['solid']), key=lambda p: p['position_m'][2])
        for box, sign in zip(boxes, (1, -1), strict=True):
            self.assertEqual(box['position_m'][2] + sign * box['scale'][2]/2, 250)

    def test_index_preserves_uniqueness_and_type_checks(self):
        row = msg(1, integer(1, 2))
        choose = prefabs._lookup(fields(row + row))
        for ident in (1, 2, True, -1):
            with self.assertRaises(ValueError):
                choose(ident, 'part')
