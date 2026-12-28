"""Community assets: elements taken out of a level as a GIA, and a GIA put into another level and read back."""
import re
import shutil
import tempfile
import unittest
from collections import Counter
from pathlib import Path

from editor_levels import editor_level
from level_authoring import compile_spec, integer, msg
from level_inventory import container, fields
from miliastra.native.core import model
from miliastra.native.gia_assets import AssetProblem, free_numbers, put, renumbered, resources, summary, take, varint
from miliastra.native.graph_file import write
from miliastra.native.graph_words import Words


def codes(data):
    """Each graph of a level as code, without the lines that hold its number and with the numbers of records left out:
    a record that comes into a level with numbers of its own is named by its new number."""
    contents = model(data)
    words = Words(contents)
    return Counter((graph['name'], re.sub(r'\b1[0-9]{9}\b', 'N', write(graph, words)[0].split('\n', 6)[-1])) for graph in contents['graphs'])


def rows(data):
    found = set()
    for number, wire, value, raw in container(data)[1]:
        if number in (6, 10):          # the library and the graph section grow in place
            continue
        try:
            found |= {(number, row[3]) for row in fields(value)}
        except (TypeError, ValueError):     # a number or a text of the level itself
            found.add(raw)
    return found


class NumberTests(unittest.TestCase):
    def test_numbers_change_in_fields_and_packed_lists(self):
        old, new = 0x40400001, 0x40400009
        record = integer(1, old) + msg(4, integer(1, 40) + msg(50, msg(501, varint(old) + varint(0x40400002))))
        changed = renumbered(record, {old: new})
        self.assertNotIn(varint(old), changed)
        self.assertEqual(changed.count(varint(new)), 2)
        self.assertEqual(renumbered(record, {}), record)

    def test_new_numbers_stay_in_their_block(self):
        level = varint(0x40400001) + varint(0x40000001)
        numbers = free_numbers(level, b'', {0x40400001, 0x40000001, 0x40400005})
        self.assertEqual(set(numbers), {0x40400001, 0x40000001})
        self.assertEqual({n >> 20 for n in numbers.values()}, {0x404, 0x400})
        self.assertFalse(any(varint(n) in level for n in numbers.values()))


class AssetTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.source = editor_level('structures').read_bytes()
        cls.target = editor_level('signals').read_bytes()
        cls.tmp = Path(tempfile.mkdtemp())
        from game_read import contents
        found = contents(cls.source)
        names = Counter(e['name'] for e in found['elements'])
        cls.names = [e['name'] for e in found['elements'] if names[e['name']] == 1 and not e.get('creature')][:6]
        cls.asset, cls.report = take(cls.source, cls.names)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def test_taken_elements_come_back_with_their_graphs(self):
        self.assertTrue(self.names)
        self.assertGreaterEqual(summary(self.asset)['held']['element'], len(self.names))
        level, report = put(self.target, self.asset, name='素材')
        exported = {item.name for item in resources(self.asset) if item.what == 'graph'}
        before, after = codes(self.source), codes(level)
        self.assertTrue(all(after[key] for key in before if key[0] in exported))
        self.assertEqual(rows(self.target) - rows(level), set())     # the level's own records stay as they were
        again, second = put(level, self.asset, name='素材')
        self.assertEqual(second['signals'], [])
        if any(item.what == 'structure' for item in resources(self.asset)):
            self.assertGreater(second['reused'], 0)

    def test_read_with_an_asset_lists_its_elements(self):
        from game_read import read
        (self.tmp / '素材.gia').write_bytes(self.asset)
        (self.tmp / 'level.gil').write_bytes(self.target)
        report = read(self.tmp / 'level.gil', self.tmp / 'read', assets=[self.tmp / '素材.gia'])
        self.assertEqual(report['assets'][0]['file'], '素材.gia')
        alone = read(self.tmp / '素材.gia', self.tmp / 'alone')
        self.assertGreaterEqual(alone['elements'], len(self.names))
        self.assertEqual(alone['assets'][0]['host'], 'empty_level')

    def test_an_empty_asset_is_refused(self):
        from level_authoring import pack, text
        empty = pack(text(3, 'x.gia') + text(5, '7.3.0'), (1, 806, 3))
        with self.assertRaises(AssetProblem):
            put(compile_spec({'schema': 'miliastra-level-spec/v1'}, '.')[0], empty)


if __name__ == '__main__':
    unittest.main()
