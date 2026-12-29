"""Version, domain, evidence and comparison regressions. No remote media required."""
from collections import Counter
from contextlib import redirect_stdout
from io import StringIO
import json
import unittest
from unittest.mock import patch

import media_review as review
from resource_catalogue import search


class MediaReviewTests(unittest.TestCase):
    def test_image_ids_have_separate_description_and_identity_sources(self):
        candidates = search(resource_type='image')
        self.assertEqual(candidates['matches'], candidates['matched_identities_73'])
        current = {r['id']: r for r in candidates['resources']}
        old = {r['id']: r for r in search('7.2', resource_type='image')['resources']}
        self.assertEqual((len(old), len(current)), (1543, 1730))
        self.assertLess(old.keys(), current.keys())
        for ident, previous in old.items():
            self.assertEqual(current[ident]['name'], previous['name'])
            self.assertEqual(current[ident]['source_version'], '7.1')
            self.assertNotIn('identity_evidence', previous)
        additions = [current[k] for k in current.keys()-old.keys()]
        versions = Counter(r['identity_evidence']['gi_version_tag'] for r in additions)
        self.assertEqual(versions, {'7.1': 35, '7.2': 7, '7.3': 145})
        self.assertTrue(all('layout_advice' not in r and r['name_basis'] == 'generated_category_label'
                            for r in additions))
        self.assertTrue(all(r['identity_evidence']['source_version'] == '7.3' and
                            r['native_write_evidence'] == 'none' and r['host'] == 'not_checked'
                            for r in current.values()))
        self.assertEqual(current[114009]['dimensions'], [256, 256])
        self.assertEqual(search(query='手柄提示', resource_type='image')['matches'], 2)
        self.assertEqual(search(query='107025', resource_type='image')['matches'], 0)

    def test_effects_only_claim_the_matching_domain_and_revision(self):
        scene = search(resource_type='effect')
        self.assertEqual(scene['matched_identities_73'], 0)
        records = {r['id']: r['catalogue_comparison'] for r in scene['resources']}
        self.assertEqual(Counter(v['match'] for v in records.values()),
                         {'exact': 405, 'truncated_prefix': 25, 'missing': 1})
        self.assertEqual(records[10013136]['match'], 'missing')
        self.assertTrue(all(r['source_version'] == '7.2' for r in records.values()))
        result = search(resource_type='ui_effect')
        self.assertEqual((result['matched_identities_73'], result['matches']), (1, 196))
        visible, = [r for r in result['resources'] if 'identity_evidence' in r]
        self.assertEqual((visible['id'], visible['scope']), (10002015, 'screen'))
        self.assertEqual(visible['catalogue_comparison']['gi_version_tag'], '6.5')
        self.assertIsNone(visible['source_version'])
        self.assertEqual(visible['host'], 'not_checked')
        self.assertFalse(any('identity_evidence' in r for r in search('7.2', '10002015')['resources']))

    def test_comparison_checks_sparse_ids_and_source_changes(self):
        snapshot = {'latestGiVersion': 'v7.3', 'category': {'8': {'id': 8, 'images': [1, 2, 4]}},
                    'imageData': {str(i): {'id': i, 'giVersion': 'v7.0', 'width': 32, 'height': 16}
                                  for i in (1, 2, 4)}}
        summary, spans = review._images(snapshot, snapshot, {1, 3})
        self.assertEqual((summary['added'], summary['missing']), (2, [3]))
        self.assertEqual([r[:2] for r in spans], [[1, 2], [4, 4]])
        changed = json.loads(json.dumps(snapshot))
        changed['imageData']['1']['giVersion'] = 'v7.3'
        with self.assertRaisesRegex(ValueError, 'identity'):
            review._images(snapshot, changed, {1})
        effects = {'latestGiVersion': '7.2', 'effectData': {
            '1': {'id': '1', 'sourceTitle': 'item', 'duration': 2, 'isLoop': False},
            '2': {'id': '2', 'sourceTitle': 'item', 'duration': 2, 'isLoop': False}}}
        result = review._effects(effects, [[1, 'item', '限时特效', 3], [2, 'item', '循环特效']])
        self.assertEqual(result['changed'], [1, 2])
        with self.assertRaisesRegex(ValueError, 'catalogue version'):
            review._effects(dict(effects, latestGiVersion='7.3'), [])

    def test_pinned_review_and_command(self):
        output = StringIO()
        with redirect_stdout(output):
            self.assertEqual(review.main(['--sources']), 0)
        self.assertEqual(set(json.loads(output.getvalue())), set(review.SOURCES))
        self.assertEqual(review.summary()['effect']['missing'], [10013136])
        self.assertEqual(review.summary()['image']['matched'], 1543)
        with patch.object(review, 'REVIEW_SHA256', '0'*64):
            with self.assertRaisesRegex(ValueError, 'media comparison'):
                search(resource_type='image')
            self.assertEqual(search('7.2', resource_type='image')['matches'], 1543)
