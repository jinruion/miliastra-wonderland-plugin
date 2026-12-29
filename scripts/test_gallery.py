"""The local visual catalogue cannot authorize resource IDs or embed private file paths."""
import json
from pathlib import Path
import tempfile
import unittest

from miliastra.assets.gallery import build


class GalleryTests(unittest.TestCase):
    def test_all(self):
        with tempfile.TemporaryDirectory() as d:
            out = Path(d)/'out'
            report = build(out)
            self.assertGreater(report['counts']['image'], 1000)
            self.assertGreater(report['counts']['model'], 2000)
            self.assertGreater(report['profiles'], 1000)
            page = (out/'gallery.html').read_text(encoding='utf8')
            self.assertNotIn('__ROWS__', page)
            self.assertNotIn(str(out.parent), page)
            self.assertNotIn('https://', page)
            self.assertIn('preview_only', page)

    def test_only_matches(self):
        with tempfile.TemporaryDirectory() as d:
            out = Path(d)/'one'
            report = build(out, 'image', '112043')
            self.assertEqual(report['counts'], {'image': 1})
            page = (out/'gallery.html').read_text(encoding='utf8')
            rows = json.loads(page.split('const rows=')[1].split(';\n')[0])
            from resource_catalogue import search
            source, = search('7.3', '112043', 'image')['resources']
            for field in ('evidence', 'applicability', 'source_version'):
                self.assertEqual(rows[0][field], source[field])
            self.assertEqual(report['scope'], 'preview_only')
            self.assertNotIn('profile', rows[0])
            self.assertEqual(rows[0]['id'], 112043)

    def test_flat_geometry_has_a_surface(self):
        with tempfile.TemporaryDirectory() as d:
            out = Path(d)/'plane'
            report = build(out, 'model', '10009003')
            self.assertEqual(report['profiles'], 1)
            page = (out/'gallery.html').read_text(encoding='utf8')
            plane = json.loads(page.split('const rows=')[1].split(';\n')[0])[0]
            self.assertEqual(len(plane['mesh']), 2)
            self.assertEqual(plane['size'], [1, 0, 1])
            sphere = Path(d)/'sphere'
            build(sphere, 'model', '10009002')
            text = (sphere/'gallery.html').read_text(encoding='utf8')
            self.assertEqual(json.loads(text.split('const rows=')[1].split(';\n')[0])[0]['size'], [1, 1, 1])
