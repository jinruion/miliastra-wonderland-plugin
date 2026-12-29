"""Player seats and point links from a new GIL through game read and offline play."""
import tempfile
import unittest
from pathlib import Path

from authoring_io import read_json, write_json
from game_read import read
from level_authoring import initial_level, integer, set_section, stream
from level_inventory import container, fields, unique, vals
from miliastra.native.core import audit, get, replace_message
from miliastra.native.gameplay import add_respawn_points, set_native_faction_relations, set_native_player_group
from miliastra.native.level_rules import set_level_settings, set_native_teams
from miliastra.native.readback import Level
from miliastra.native.scene import typed_record
from miliastra.native.scene_edits import patch_fields
from miliastra.play.world import World
from production_core import produce


def points(n):
    return [{'name': f'点{i}', 'position_m': [i, 0, 4]} for i in range(1, n + 1)]


def seats(data):
    _, root = container(data)
    mapping = vals(fields(unique(root, 14)), 1)
    taken = vals(fields(get(unique(root, 11), 6)), 1)
    return len(mapping), list(stream(get(taken[0], 4)))


class PlayerLayoutTests(unittest.TestCase):
    def test_reserve_capacity_without_changing_default_participants(self):
        old = initial_level('old', platform_version='7.2')
        current = initial_level('new')
        self.assertEqual(seats(old), (8, list(range(1, 9))))
        self.assertEqual(seats(current), (16, list(range(1, 9))))
        # A pre-upgrade 7.3 file with 8 actual slots must not gain dangling players.
        partial = set_section(current, 14, unique(container(old)[1], 14))
        for source, upper in ((old, 9), (partial, 9), (current, 17)):
            with self.assertRaises(ValueError):
                set_native_player_group(source, {'min_players': 1, 'max_players': upper})
        with self.assertRaises(ValueError):
            set_native_player_group(current, {'min_players': 14, 'max_players': 13})

    def test_group_members_follow_both_slot_numbering_conventions(self):
        data = initial_level('players')
        for count in (16, 3, 9):
            data, _ = set_native_player_group(data, {'min_players': count, 'max_players': count})
            self.assertEqual(seats(data), (16, list(range(1, count + 1))))
            _, root = container(data)
            factions = vals(fields(get(unique(root, 11), 2)), 1)
            self.assertEqual(list(stream(get(factions[0], 4))), list(range(1, count + 1)))
            for section, carrier in ((4, 6), (5, 5)):
                units = [r for r in vals(fields(unique(root, section)), 1) if get(r, 2 if section == 4 else 8, 0) == 1000000]
                self.assertEqual(len(units), 1 if section == 4 else 17)
                for unit in units:
                    settings = get(typed_record(unit, carrier, 3), 12)
                    self.assertEqual(list(stream(get(settings, 4))), list(range(count)))

    def test_resize_rechecks_exclusive_points_and_existing_files_are_audited(self):
        data, _ = set_level_settings(initial_level('points'), {'spawns': points(8), 'shared_spawns': False})
        size = {'min_players': 1, 'max_players': 16}
        with self.assertRaisesRegex(ValueError, '独立出生点'):
            set_native_player_group(data, size)
        shared, _ = set_level_settings(data, {'shared_spawns': True})
        larger, _ = set_native_player_group(shared, size)
        with self.assertRaisesRegex(ValueError, '独立出生点'):
            set_level_settings(larger, {'shared_spawns': False})
        level = unique(container(larger)[1], 11)
        starts = get(level, 3)
        invalid = set_section(larger, 11, replace_message(level, 3, starts, patch_fields(starts, {1: (0, None)})))
        self.assertIn('独立出生点', str(audit(invalid)['issues']))
        self.assertEqual(audit(larger)['status'], 'passed')

    def test_settings_readback_synchronizes_seats_and_respects_capacity(self):
        for version in ('7.2', '7.3'):
            source = initial_level('read', platform_version=version)
            level = Level(source)
            was = level.read('settings', '')
            with self.assertRaisesRegex(ValueError, '独立出生点'):
                level.write('settings', '', was, dict(was, shared_spawns=False))
            want = dict(was, groups=[dict(was['groups'][0], most_players=16, players=list(range(1, 17)))])
            if version == '7.2':
                with self.assertRaises(ValueError):
                    level.write('settings', '', was, want)
                self.assertEqual(level.result(), source)
                continue
            level.write('settings', '', was, want)
            expected, _ = set_native_player_group(source, {'min_players': 1, 'max_players': 16})
            self.assertEqual(level.result(), expected)
            current = level.read('settings', '')
            level.write('settings', '', current, dict(current, groups=[dict(current['groups'][0], most_players=4)]))
            expected, _ = set_native_player_group(expected, {'min_players': 1, 'max_players': 4})
            self.assertEqual(level.result(), expected)

    def test_resize_preserves_local_component_fields_and_rejects_conflicts(self):
        data = initial_level('local')
        units = unique(container(data)[1], 5)
        player = [row for row in vals(fields(units), 1) if get(row, 8, 0) == 1000000][1]
        component = typed_record(player, 5, 3)

        def with_override(block):
            changed = replace_message(player, 5, component, block)
            return set_section(data, 5, replace_message(units, 1, player, changed))

        size = {'min_players': 1, 'max_players': 16}
        synced, _ = set_native_player_group(with_override(component + integer(777, 1)), size)
        records = vals(fields(unique(container(synced)[1], 5)), 1)
        updated, = [r for r in records if get(r, 1, 0) == get(player, 1, 0)]
        block = typed_record(updated, 5, 3)
        self.assertEqual(get(block, 777, 0), 1)
        self.assertEqual(stream(get(get(block, 12), 4)), list(range(16)))
        config = get(component, 12)
        with self.assertRaisesRegex(ValueError, '席位不一致'):
            set_native_player_group(with_override(replace_message(component, 12, config,
                                                                   patch_fields(config, {4: (2, b'\x00')}))), size)

    def test_add_factions_keeps_existing_friendships(self):
        data, _ = set_native_faction_relations(initial_level('relations'), {'faction_id': 1, 'hostile_to': [3]})
        for options in ({}, {'teams': [{'name': '队', 'players': [1, 2]}]}):
            changed, _ = set_native_teams(data, {'factions': ['守卫'], **options})
            factions = vals(fields(get(unique(container(changed)[1], 11), 2)), 1)
            self.assertEqual(stream(get(factions[0], 12)), [2])
            self.assertEqual(stream(get(factions[0], 13)), [3, 4])
            self.assertEqual(stream(get(factions[-1], 13)), [1, 2, 3])

    def test_sixteen_players_thirty_factions_and_points_read_back(self):
        players = {
            'count': {'min': 2, 'max': 16},
            'teams': [{'name': f'队{i}', 'players': [i]} for i in range(1, 17)],
            'shared_spawns': False, 'spawns': points(30),
            'respawns': [dict(p, priority=i, initially_active=i < 2) for i, p in enumerate(points(30))],
        }
        game = {'schema': 'miliastra-game/v1', 'name': '多人', 'players': players,
                'level': {'factions': [f'额外{i}' for i in range(12)]}}
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            write_json(folder / 'game.json', game)
            produce(folder / 'game.json', folder / 'out')
            level = folder / 'out/level/level.gil'
            data = level.read_bytes()
            read(level, folder / 'read')
            settings = read_json(folder / 'read/source/records/settings.json')
            self.assertEqual((folder / 'read/level/level.gil').read_bytes(), data)
        self.assertEqual([len(settings[k]) for k in ('factions', 'spawns', 'respawns')], [30] * 3)
        self.assertFalse(settings.get('shared_spawns', False))
        group, = settings['groups']
        self.assertEqual((group['least_players'], group['most_players']), (2, 16))
        self.assertEqual(group['players'], list(range(1, 17)))
        self.assertEqual(settings['respawns'][-1]['priority'], 29)
        names = {point['name'] for point in settings['points']}
        self.assertTrue(all(row['point'] in names for row in settings['spawns'] + settings['respawns']))
        for section, carrier in ((4, 6), (5, 5)):
            for unit in vals(fields(unique(container(data)[1], section)), 1):
                if get(unit, 2 if section == 4 else 8, 0) == 1000000:
                    revive = get(typed_record(unit, carrier, 5), 14)
                    self.assertEqual(list(stream(get(revive, 10))), [1, 2])
        with self.assertRaisesRegex(ValueError, '30'):
            add_respawn_points(data, {'player_template_id': 0x40C00001, 'points': [{'name': '31', 'point_id': 1}]})
        world = World(data, players=16, scripts=False)
        self.assertEqual(len(world.players), 16)
        self.assertEqual(len({p.faction for p in world.players}), 16)
        self.assertEqual(world.players[-1].character.home[0], (16, 0, 4))

    def test_validate_before_writing(self):
        data = initial_level('limits')
        for op in ({'spawns': points(31)}, {'respawns': points(31)},
                   {'respawns': [dict(points(1)[0], priority=-1)]},
                   {'spawns': points(7), 'shared_spawns': False}, {'spawns': points(1) * 2}):
            with self.subTest(op=op), self.assertRaises(ValueError):
                set_level_settings(data, op)
        for op in ({'teams': [{'name': '超出当前席位', 'players': [9]}]},
                   {'teams': [{'name': '甲', 'players': [1]}, {'name': '乙', 'players': [1]}]},
                   {'teams': [{'name': '甲', 'players': [1]}, {'name': '乙', 'players': [2]}],
                    'factions': [str(i) for i in range(27)]}):
            with self.subTest(op=op), self.assertRaises(ValueError):
                set_native_teams(data, op)
