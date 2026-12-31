"""Preserve the scope and version of independent observations during resource lookup."""
import unittest
from collections import Counter
from unittest.mock import patch

from resource_catalogue import catalogue, enrich_media, search


class ResourceEvidenceTests(unittest.TestCase):
    def test_sound_identity_does_not_relabel_historical_measurements(self):
        result = search(resource_type='sound', limit=1)
        self.assertEqual((result['matched_identities_73'], result['matches']), (2047, 2047))
        old, = search('7.3', '10002', 'sound')['resources']
        self.assertEqual((old['source_version'], old['identity_evidence']['source_version']), ('7.1', '7.3'))
        new = [r for r in search(resource_type='sound')['resources'] if r['source_version'] == '7.3']
        self.assertEqual([r['id'] for r in new], list(range(51097, 51147)))
        self.assertTrue(all(r['name_basis'] == 'generated_action_label' and 'description' not in r for r in new))
        previous = search('7.2', resource_type='sound')
        self.assertEqual(previous['matches'], 1997)
        self.assertFalse(any('identity_evidence' in r for r in previous['resources']))

    def test_mixed_search_keeps_distinct_bindings_before_pagination(self):
        icons = search(query='１００００６', limit=1)
        self.assertEqual(icons['matches_by_type'], {'icon': 1, 'image': 1})
        self.assertEqual(icons['matches_by_source_version'], {'7.1': 1, '7.3': 1})
        self.assertEqual([row['type'] for row in icons['resources']], ['icon'])
        self.assertEqual(search('7.2', '100006')['matches_by_type'], {'image': 1})
        effects = search(query='10001003')
        self.assertEqual(effects['matches_by_type'], {'effect': 1, 'ui_effect': 1})
        self.assertEqual(effects['matches_by_source_version'], {'7.1': 1, 'unknown': 1})
        sound, = search(query='51097')['resources']
        self.assertEqual(sound['identity_evidence']['source_version'], '7.3')
        model, = search(query='20001035')['resources']
        self.assertEqual(model['bounds']['size_m'], [10.5754, 6.9319, 10.584])

    def test_project_image_override_keeps_the_same_numbered_icon(self):
        from pathlib import Path
        from tempfile import TemporaryDirectory
        from authoring_io import sha_file, write_json
        from project_target import discover, resolve_target

        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            source = root / 'source.txt'
            source.write_bytes(b'local')
            row = {'type': 'image', 'id': 100006, 'name': '自制面板', 'mode': 'classic',
                   'dimensions': [20, 30], 'dependencies': [],
                   'source': {'path': source.name, 'sha256': sha_file(source), 'line': 1}}
            write_json(root / 'extra.json', {'schema': 2, 'version': '7.3', 'resources': [row]})
            write_json(root / 'scene.json', {'schema': 1, 'version': '7.3', 'mode': 'classic',
                                             'catalogues': ['extra.json']})
            project = discover(root)
            result = search(query='100006', **resolve_target(project))
            by_type = {row['type']: row for row in result['resources']}
            self.assertEqual(result['matches_by_type'], {'image': 1, 'icon': 1})
            self.assertEqual(by_type['image']['name'], '自制面板')
            self.assertNotIn('layout_advice', by_type['image'])
            self.assertEqual(by_type['icon']['applicability'], 'field_binding_only')
            previous = search(query='100006', **resolve_target(project, version='7.2'))
            self.assertEqual(previous['matches_by_type'], {'image': 1})
            self.assertEqual(previous['resources'][0]['source_version'], '7.1')

    def test_changed_sources_require_reverification(self):
        rows = search('7.2', resource_type='sound')['resources']
        rows[0]['name'] += '!'
        with self.assertRaisesRegex(ValueError, 'sound ID'):
            enrich_media(rows, 'sound', '7.3', {})
        with patch('resource_catalogue.RESOURCE_EVIDENCE_SHA256', '0' * 64):
            with self.assertRaisesRegex(ValueError, 'evidence changed'):
                search(resource_type='ui_effect')

    def test_scene_and_ui_effect_identifiers_can_overlap(self):
        scene = {r['id']: r for r in search(resource_type='effect')['resources']}
        ui = {r['id']: r for r in search(resource_type='ui_effect')['resources']}
        self.assertEqual(len(scene.keys() & ui.keys()), 145)
        observed = {i for i, r in scene.items() if r['evidence'] == 'third_party_editor_observation'}
        self.assertEqual(len(observed & ui.keys()), 42)
        self.assertNotEqual(scene[10001003]['name'], ui[10001003]['name'])
        self.assertEqual(Counter(r['scope'] for r in ui.values()), {'ui': 159, 'screen': 37})
        self.assertEqual(ui[10001003]['dimensions'], [174, 182])
        self.assertTrue(all(r['source_version'] is None and r['host'] == 'not_checked' for r in ui.values()))
        self.assertTrue(all(r['source_version'] in ('7.1', '7.2') for r in scene.values()))

    def test_icons_are_observed_fields_and_do_not_upgrade_image_evidence(self):
        icons = {r['id']: r for r in search(resource_type='icon')['resources']}
        self.assertEqual(len(icons), 8)
        self.assertEqual(icons[100006]['kind'], 'currency')
        self.assertEqual(icons[110001]['field'], 'groups[0][0].icon_id')
        self.assertTrue(all(len(r['source']['samples_sha256']) == 3 and r['applicability'] == 'field_binding_only'
                            and r['native_write_evidence'] == 'none' for r in icons.values()))
        self.assertEqual(search('7.2', resource_type='icon')['matches'], 0)
        images = {r['id']: r for r in search(resource_type='image')['resources']}
        self.assertEqual(images[100006]['source_version'], '7.1')
        advised = [r for r in images.values() if 'layout_advice' in r]
        self.assertEqual(len(advised), 1543)
        self.assertEqual(sum(bool(r['layout_advice']['review_required']) for r in advised), 22)
        self.assertEqual(search(query='实心正方形基础图元', resource_type='image')['resources'][0]['id'], 100001)
        self.assertFalse(any(r['type'] in ('icon', 'ui_effect', 'image', 'sound') for r in catalogue()['resources']))

    def test_image_id_alone_does_not_supply_layout_advice(self):
        images = search(resource_type='image')['resources']
        self.assertFalse(any('layout_advice' in r for r in images if r['source_version'] == '7.3'))

    def test_bounds_collision_and_attachment_evidence_are_distinct(self):
        result = search(resource_type='model')
        self.assertIsNone(result['attachment_rules']['model_specific_points'])
        self.assertEqual(result['attachment_rules']['local_offset_m'], [0, 0, 0])
        self.assertNotIn('attachment_rules', search('7.2', resource_type='effect'))
        self.assertEqual(search(resource_type='effect')['attachment_rules']['scope'], 'effect_playback_component')
        rows = {r['id']: r for r in result['resources']}
        boxes = [r['bounds'] for r in rows.values() if 'bounds' in r]
        self.assertEqual(len(boxes), 185)
        deltas = [b['delta_from_catalogue_m'] for b in boxes if b['delta_from_catalogue_m'] is not None]
        self.assertEqual(len(deltas), 168)
        self.assertEqual(sum(max(map(abs, d)) > 0.001 for d in deltas), 16)
        self.assertEqual(rows[20001035]['bounds']['size_m'], [10.5754, 6.9319, 10.584])
        self.assertFalse(rows[20001035]['dimensions_verified'])
        collision = rows[20001028]['collision']
        self.assertTrue(collision['instance_observation']['solid'])
        for field in ('shape', 'template_default_solid', 'climbable'):
            self.assertIsNone(collision[field])
        old, = search('7.2', '20001028', 'model')['resources']
        self.assertNotIn('instance_observation', old['collision'])


if __name__ == '__main__':
    unittest.main()
