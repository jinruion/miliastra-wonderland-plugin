"""Offline visual index. IDs and locally supplied thumbnails are never binding evidence."""
import argparse
from collections import Counter
import json
from pathlib import Path

from authoring_io import PLUGIN, finish, output_directory, sha_file
from model_looks import LOOKS
from model_preview import MESHES
from model_web import SMOOTH
from resource_catalogue import search
from scene_authoring import _listed_sizes


def gallery_rows(kind, query, inputs):
    sizes = {}
    if kind == 'model':
        for path in (LOOKS, PLUGIN/'vendor/genshin-miliastra-mcp-models/asset-catalog.json',
                     PLUGIN/'vendor/miliastra-crazyworld/data/measured_bounds_seed.json'):
            if path.is_file():
                inputs[str(path)] = sha_file(path)
        sizes = _listed_sizes()
    result = search('7.3', query, kind)
    inputs.update(result['inputs'])
    for row in result['resources']:
        if type(row['id']) is not int:
            continue  # A whitebox recipe without a resource ID cannot be joined to a thumbnail.
        item = {k: row.get(k) for k in ('type', 'id', 'name', 'category', 'source_version', 'evidence',
                                         'selection', 'keywords', 'applicability', 'description', 'subject')}
        bounds = sizes.get(item['id'])
        if kind == 'model' and item['id'] in MESHES:
            # Use the same round primitives as the interactive studio. In particular,
            # sampling all four cardinal points avoids shrinking a sphere's Z span.
            ident = item['id']
            mesh = SMOOTH[ident]() if ident in SMOOTH else MESHES[ident]
            item['mesh'] = mesh
            axes = zip(*(v for face in mesh for v in face))
            item['size'] = [max(axis)-min(axis) for axis in axes]
        elif bounds and bounds.get('look'):
            item['profile'] = bounds['look']
            item['size'] = [b-a for a, b in zip(bounds['lo'], bounds['hi'])]
        yield item


def build(out, kind=None, query=''):
    inputs = {}
    rows = [r for t in ([kind] if kind else ['model', 'image']) for r in gallery_rows(t, query, inputs)]
    page = Path(__file__).with_suffix('.html').read_text(encoding='utf8')
    data = json.dumps(rows, ensure_ascii=False, separators=(',', ':'), allow_nan=False).replace('<', r'\u003c')
    with output_directory(out) as stage:
        (stage/'gallery.html').write_text(page.replace('__ROWS__', data), encoding='utf8', newline='\n')
        return finish(stage, inputs, kind='resource-gallery', target='7.3', query=query,
                      counts=dict(Counter(row['type'] for row in rows)),
                      profiles=sum('profile' in r or 'mesh' in r for r in rows),
                      scope='preview_only', checks={'editor': 'not_checked', 'host': 'not_checked'})


def main(argv=None):
    parser = argparse.ArgumentParser(prog='qianxing.py assets gallery')
    parser.add_argument('--type', choices=('image', 'model'))
    parser.add_argument('--query', default='')
    parser.add_argument('--out', required=True)
    args = parser.parse_args(argv)
    print(json.dumps(build(args.out, args.type, args.query), ensure_ascii=False, indent=2))
    return 0
