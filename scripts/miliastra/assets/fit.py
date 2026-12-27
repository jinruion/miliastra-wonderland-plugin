"""Pictures in layers, taken apart into interface controls, with a script that puts them on the screen and moves them."""
import argparse
import heapq
import json
import math
import re
import sys
from fractions import Fraction
from pathlib import Path
from typing import Any

from PIL import Image

from authoring_io import DiagnosticError, finish, output_directory, read_json, sha, sha_file, write_json
from miliastra.assets import shapes
from miliastra.assets.core import ASSET_GENERATOR, EDITOR_GROUP_CONTROLS, open_single_image
from miliastra.assets.pipeline import EXACT_MAX_PIXELS, MAX_GRID_PIXELS, MAX_SOURCE_PIXELS, display_box, lua, region_errors, wrong

FIELDS = ('schema', 'max_controls', 'max_total_controls', 'gia', 'gia_mode', 'mount', 'motion', 'detail')
MOUNT = ('template_index', 'width', 'height'), ('gil', 'sha256', 'template', 'control', 'width', 'height')
GONE = {'budget', 'work', 'seed', 'alpha_min', 'target_error', 'regions', 'anchor', 'shapes'}


def parameters(spec: Any) -> dict[str, Any]:
    """The settings: how many controls, whether to write a GIA, where the script goes and how layers move."""
    if not isinstance(spec, dict) or type(spec.get('schema')) is not int or spec['schema'] != 2:
        raise ValueError('拟合配置须是 schema 2')
    if GONE & set(spec):
        raise ValueError(f"拟合配置不再需要 {'、'.join(sorted(GONE & set(spec)))}，删掉即可；用 max_controls 写最多用多少个控件")
    if set(spec) - set(FIELDS):
        raise ValueError(f"拟合配置不认识 {'、'.join(sorted(set(spec) - set(FIELDS)))}，可以写 {'、'.join(FIELDS)}")
    cfg = {'max_controls': 120, 'gia': False, **spec}
    if 'detail' in cfg:
        cfg['detail'] = shapes.validate_detail(cfg['detail'])
    for key in ('max_controls', 'max_total_controls'):
        if key in cfg and (type(cfg[key]) is not int or not 0 <= cfg[key] <= 10000):
            raise ValueError(f'{key} 须是 0–10000 的整数')
    if type(cfg['gia']) is not bool:
        raise ValueError('gia 写 true 或 false')
    if 'gia_mode' in cfg and (cfg['gia_mode'] not in ('beyond', 'classic') or not cfg['gia']):
        raise ValueError('gia_mode 只能是 beyond 或 classic，且需同时设 gia=true')
    if 'motion' in cfg and ('mount' not in cfg or not isinstance(cfg['motion'], dict)):
        raise ValueError('分层动画需要 motion 对象和 mount 挂载配置。')
    if 'mount' in cfg:
        from miliastra.assets.fit_mount import check_mount_budget

        check_mount_budget(spec.get('max_total_controls', spec.get('max_controls')))
        mount = cfg['mount']
        index = lambda key: type(mount.get(key)) is int and 0 < mount[key] <= 0x7fffffff
        if not isinstance(mount, dict) or set(mount) - {'textbox_template_index', 'max_bytes', 'glyph_advance'} not in map(set, MOUNT) or not index('width') or not index('height'):
            raise ValueError('mount 写 template_index（图片模板索引），或 gil、sha256、template 和 control，再写正整数 width 和 height')
        for key in ('template_index', 'textbox_template_index', 'max_bytes'):
            if key in mount and not index(key):
                raise ValueError(f'mount.{key} 须是正整数')
        if 'glyph_advance' in mount:
            advance = mount['glyph_advance']
            if 'textbox_template_index' not in mount or type(advance) not in (int, float) or not 1 <= advance <= 64:
                raise ValueError('mount.glyph_advance 须是 1–64 的字宽，需提供文本框模板。')
        if 'gil' in mount and (not isinstance(mount['gil'], str) or not mount['gil'].strip() or not isinstance(mount['sha256'], str)
                               or not re.fullmatch('[0-9a-f]{64}', mount['sha256']) or mount['template'] is None):
            raise ValueError('mount.gil 需要关卡文件路径、它的 SHA-256 和已有的图片模板')
    return cfg


def geimg(spec: Any, canvas: Any) -> dict[str, Any]:
    """The turned ellipses of a GEIMG v1 file as interface elements."""
    if not isinstance(canvas, list) or len(canvas) != 2 or any(type(v) is not int or v < 1 for v in canvas):
        raise ValueError('GEIMG 图层的 canvas 需为 [宽, 高]')
    rows = spec.get('shapes')
    if spec.get('format_version') != 1 or spec.get('space') != 'source_image_pixels' or not isinstance(rows, list) or 'count' in spec and spec['count'] != len(rows):
        raise ValueError('需提供 geimg-shapes v1、source_image_pixels 坐标的图元文件，count 应与数量一致')
    made = []
    for n, row in enumerate(rows, 1):
        kind = row.get('t') if isinstance(row, dict) else None
        if kind not in ('circle', 'ellipse', 'line'):
            raise ValueError(f'GEIMG 第 {n} 项需要 circle、ellipse 或 line。')
        x, y, rx, ry, turn = (row.get(k) for k in (('x', 'y', 'r', 'r', None) if kind == 'circle' else ('x', 'y', 'rx', 'ry', 'a')))
        turn, color = turn or 0, row.get('rgba')
        if any(type(v) not in (int, float) or not math.isfinite(v) for v in (x, y, rx, ry, turn)) or min(rx, ry) <= 0 or \
                not isinstance(color, list) or len(color) != 4 or any(type(v) is not int or not 0 <= v <= 255 for v in color):
            raise ValueError(f'GEIMG 第 {n} 项缺少有效的坐标、半轴、弧度或 RGBA。')
        if color[3]:
            made.append({'image': 100002, 'position_px': [x - canvas[0] / 2, canvas[1] / 2 - y], 'size_px': [2 * rx, 2 * ry], 'rotation_deg': -math.degrees(turn),
                         'color': '#%02X%02X%02X' % tuple(color[:3]), 'opacity': color[3] / 255})
    return {'elements': made, 'size': canvas}


def _layers(source: Path, inputs: dict[str, str], detail=None) -> list[dict[str, Any]]:
    """What each layer is made from: an image, or elements that are drawn as they are."""
    from miliastra.native.pictures import read

    listed: list[Any] = [{'name': 'image', 'source': source.name}]
    if source.suffix.lower() == '.json':
        inputs[str(source)] = sha_file(source)
        spec = read_json(source)
        if isinstance(spec, dict) and 'layers' in spec:
            if set(spec) != {'schema', 'layers'} or spec['schema'] != 1 or not isinstance(spec['layers'], list) or not spec['layers']:
                raise ValueError('分层清单写 {"schema": 1, "layers": [{"name": …, "source": …}]}')
            listed = spec['layers']
    names, made = set(), []
    for layer in listed:
        name = layer.get('name') if isinstance(layer, dict) else None
        if not isinstance(name, str) or not re.fullmatch('[A-Za-z0-9_-]+', name) or name in names or not isinstance(layer.get('source'), str) or \
                set(layer) - {'name', 'source', 'canvas', 'render', 'region', 'detail', 'weight', 'columns', 'tolerance'} or 'canvas' in layer and 'render' in layer:
            raise ValueError('每个图层写不重复的 name（字母、数字、_ 或 -）和 source，图片层可加 detail 和 weight，其他层可加 canvas 或 render')
        names.add(name)
        path = (source.parent / layer['source']).resolve()
        if not path.is_relative_to(source.parent):
            raise ValueError('图层文件须在清单所在的目录里')
        inputs[str(path)] = sha_file(path)
        row: dict[str, Any] = {'name': name, 'digest': inputs[str(path)], 'text': 'render' in layer}
        if row['text'] and layer['render'] not in ('rgba-rows', 'indexed-rows'):
            raise ValueError('render 只能写 "rgba-rows" 或 "indexed-rows"')
        if layer.get('render') == 'indexed-rows':
            row['indexed'] = True
            row['columns'] = layer.get('columns', 512)
            row['tolerance'] = layer.get('tolerance', 4)
            if type(row['columns']) is not int or not 1 <= row['columns'] <= 512:
                raise ValueError('indexed-rows 的 columns 应为 1–512 的整数。')
            if type(row['tolerance']) is not int or not 0 <= row['tolerance'] <= 32:
                raise ValueError('indexed-rows 的 tolerance 应为 0–32 的整数。')
        elif {'columns', 'tolerance'} & layer.keys():
            raise ValueError('只有 indexed-rows 可指定 columns 和 tolerance。')
        if path.suffix.lower() == '.json':
            spec = read_json(path)
            if isinstance(spec, dict) and spec.get('format') == 'geimg-shapes':
                if row['text']:
                    raise ValueError('GEIMG 图层请使用图片模板。')
                row['drawing'] = geimg(spec, layer.get('canvas'))
            elif row['text']:
                from miliastra.assets.pipeline import procedural

                row['image'] = procedural(spec, max_pixels=EXACT_MAX_PIXELS)
            else:
                row['drawing'] = read(spec)
                if any('text' in e for e in row['drawing']['elements']) or 'mask' in row['drawing']:
                    raise ValueError(f'图层 {name}：挂载的图形不支持文字和 mask')
        else:
            if 'canvas' in layer:
                raise ValueError('图片图层直接使用图片尺寸，canvas 只用于 GEIMG 图元。')
            with open_single_image(path, MAX_SOURCE_PIXELS) as image:
                row['image'] = image.convert('RGBA')
        row['size'] = row['drawing']['size'] if 'drawing' in row else list(row['image'].size)
        if 'region' in layer:
            region = layer['region']
            if layer.get('render') != 'rgba-rows' or not isinstance(region, list) or len(region) != 4:
                raise ValueError('region 仅用于 rgba-rows，写原图像素 [左, 上, 宽, 高]')
            shapes.validate_detail({'regions': [[*region, 1]]}, row['size'])
            row['region'] = region
        if row.get('indexed') and 'detail' in layer:
            raise ValueError('indexed-rows 按整张图采样，不接受 detail。')
        if (row['text'] and not row.get('indexed')) or 'drawing' in row:
            if 'detail' in layer or 'weight' in layer:
                raise ValueError(f'图层 {name}：只有需要拟合的图片层可以设置 detail 和 weight')
        else:
            if not row['text'] and ('detail' in layer or detail is not None):
                row['detail'] = shapes.validate_detail(layer.get('detail', detail), row['size'])
            weight = layer.get('weight', 1)
            if type(weight) not in (int, float) or not 0 < weight <= sys.float_info.max:
                raise ValueError(f'图层 {name} 的 weight 须是正数')
            row['weight'] = weight
        made.append(row)
    if detail is not None and not any('detail' in row for row in made):
        raise ValueError('detail 需要至少一个可拟合的图片层')
    return made


def _shares(rows, left, limit):
    """Guarantee each visible layer one control, then apportion by weight up to each layer's cap."""
    # Exact ratios keep tiny positive weights from tying at zero when divided.
    weights = [Fraction(row['weight']) for row in rows]
    counts = [1] * len(rows)
    queue = [(-weights[i] / 2, i) for i, row in enumerate(rows) if limit - row['group'] > 1]
    heapq.heapify(queue)
    for _ in range(left - len(rows)):
        if not queue:
            break
        _, i = heapq.heappop(queue)
        counts[i] += 1
        if counts[i] + rows[i]['group'] < limit:
            heapq.heappush(queue, (-weights[i] / (counts[i] + 1), i))
    return counts


def build(source: str | Path, spec_path: str | Path, out: str | Path, *, preview: bool = False) -> dict[str, Any]:
    from miliastra.assets.fit_mount import bind_gil, deliver, layer_motion, render_mounted_asset
    from miliastra.native.ui_gia import image_group_gia
    from miliastra.native.ui_preview import render

    source, spec_path = Path(source).resolve(), Path(spec_path).resolve()
    raw = spec_path.read_bytes()
    cfg = parameters(json.loads(raw.decode('utf-8-sig')))
    mount, motion = cfg.get('mount'), cfg.get('motion')
    if preview and not mount:
        raise DiagnosticError('asset.preview_mount_required', '需要在制作配置中填写 mount 和控件预算，才能运行挂载 Lua 并显示素材。')
    inputs, bound = {str(spec_path): sha(raw)}, None
    if mount and 'gil' in mount:
        mount, bound = bind_gil(mount, spec_path.parent, inputs, (motion or {}).get('container_template_index'))
    layers = _layers(source, inputs, cfg.get('detail'))
    if mount and 'glyph_advance' in mount and len({bool(row.get('indexed')) for row in layers if row['text']}) > 1:
        raise ValueError('不同字号不能共用 glyph_advance，混合彩色文本模式时请保留各自的默认字宽。')
    client = mount is not None and not cfg['gia']
    if not client and cfg['max_controls'] > EDITOR_GROUP_CONTROLS and any('detail' in row for row in layers):
        raise ValueError(f'单组最多 {EDITOR_GROUP_CONTROLS} 个控件，更多图元请设置 mount 并关闭 gia，或调低 max_controls')
    if mount and len({tuple(row['size']) for row in layers}) != 1:
        raise ValueError('挂载的图层须使用同样大小的画布')
    if motion:
        mount['motion'] = layer_motion(motion, [row['name'] for row in layers])
    if mount:
        used = [mount[k] for k in ('template_index', 'textbox_template_index') if k in mount] + [v for k, v in (motion or {}).items() if k == 'container_template_index']
        if len(used) != len(set(used)):
            raise ValueError('图片、文本框和动画空容器须使用各自的模板索引。')

    # What is drawn as it stands is counted first; the images share what is left.
    total = cfg.get('max_total_controls', cfg['max_controls'])
    for row in layers:
        moving = bool(motion) and 'container_template_index' in motion and row['name'] in motion['tracks']
        if row['text']:
            if not mount or 'textbox_template_index' not in mount or cfg['gia']:
                raise ValueError('彩色文本行需要 mount.textbox_template_index，且不能同时输出 GIA。')
            if row.get('indexed') and row['image'].getchannel('A').getbbox():
                row['controls'] = None
            else:
                row['tiles'], row['raster'] = _text_rows(row, mount, 0)
                row['controls'] = len(row['tiles'])
        elif 'drawing' in row:
            row['controls'] = len(row['drawing']['elements'])
            if cfg['gia'] and row['controls'] > EDITOR_GROUP_CONTROLS:
                raise ValueError(f"图层 {row['name']} 超出 GIA 单组 {EDITOR_GROUP_CONTROLS} 个控件的上限")
        else:
            row['controls'] = None if row['image'].getchannel('A').getbbox() else 0
        row['group'] = int(moving and row['controls'] != 0)
    open_rows = [row for row in layers if row['controls'] is None]
    left = total - sum(row['group'] + (row['controls'] or 0) for row in layers)
    if left < len(open_rows) or any((1 if row['controls'] is None else row['controls']) + row['group'] > cfg['max_controls'] for row in layers):
        needed = total - left + len(open_rows)
        raise ValueError(f'素材至少需要 {needed} 个控件（图元、文本框和运动层的容器），超过了预算（max_controls 或 max_total_controls）')
    limit = cfg['max_controls'] if client else min(cfg['max_controls'], EDITOR_GROUP_CONTROLS)
    for row, share in zip(open_rows, _shares(open_rows, left, limit)):
        row['allocated_controls'] = share
        if row.get('indexed'):
            row['tiles'], row['raster'] = _text_rows(row, mount, share)
            row['controls'] = len(row['tiles'])
            continue
        if share > EDITOR_GROUP_CONTROLS and 'detail' not in row:
            row['detail'] = shapes.validate_detail({})
        row['drawing'] = shapes.drawing(row['image'], share, detail=row.get('detail'), client=client)
        row['controls'] = len(row['drawing']['elements'])
        if not row['controls']:
            raise ValueError(f"图层 {row['name']} 拟合后丢失全部可见像素，请检查透明度或提高拟合分辨率")

    with output_directory(out) as stage:
        catalog, pictures = [], []
        for row in layers:
            dest = stage / row['name']
            dest.mkdir()
            size = [math.ceil(v) for v in row['size']]
            entry = {'name': row['name'], 'path': row['name'] + '/asset.json', 'target': 'text' if row['text'] else 'shapes', 'controls': row['controls'], 'container_controls': row['group']}
            if row['text']:
                from miliastra.assets.rich_rows import data_lua, indexed_lua

                text_lua = indexed_lua if row.get('indexed') else data_lua
                payload, picture = text_lua(row['tiles'], source_size=row['size'], grid_size=row['raster'].size), row['raster'].resize(size, Image.Resampling.NEAREST)
                entry['text_utf8_bytes'] = sum(len(tile['text'].encode('utf-8')) for tile in row['tiles'])
                if row.get('indexed'):
                    entry.update(render='indexed-rows', grid_size=list(row['raster'].size), columns=row['columns'],
                                 tolerance=row['tolerance'], weight=row['weight'], allocated_controls=row.get('allocated_controls', 0),
                                 error=wrong(picture, row['image']))
                if 'region' in row:
                    entry['region'] = row['region']
                data: dict[str, Any] = {'tiles': row['tiles']}
            else:
                drawing = row.get('drawing', {'elements': [], 'size': row['size']})
                data = shapes.pack(drawing)
                payload, picture = 'return ' + lua({'w': row['size'][0], 'h': row['size'][1], **data}) + '\n', render(drawing, size)
                if cfg['gia'] and drawing['elements']:
                    (dest / 'asset.gia').write_bytes(image_group_gia(drawing, row['name'], cfg.get('gia_mode', 'beyond'))[0])
            if 'image' in row and not row['text']:
                entry['error'] = wrong(picture, row['image'])
                entry.update(weight=row['weight'], allocated_controls=row.get('allocated_controls', 0))
                if 'detail' in row:
                    entry['detail'] = row['detail']
                    entry['region_errors'] = region_errors(picture, row['image'], row['detail']['regions'])
            (dest / 'data.lua').write_text(payload, encoding='utf-8', newline='\n')
            entry['lua_utf8_bytes'] = len(payload.encode('utf-8'))
            picture.save(dest / 'preview.png')
            asset = {'schema': 1, 'generator': ASSET_GENERATOR, 'target': entry['target'], 'source_sha256': row['digest'],
                     'source_size': row['size'], 'grid_size': list(row['raster'].size) if row['text'] else size,
                     'controls': row['controls'], 'data': data}
            if row['text']:
                asset['parameters'] = {'max_controls': row.get('allocated_controls', min(total, cfg['max_controls']) - row['group']),
                                       'max_bytes': mount.get('max_bytes', 4096)}
            write_json(dest / 'asset.json', asset)
            catalog.append(entry)
            pictures.append(picture)
        summary: dict[str, Any] = {'schema': 2, 'layers': catalog, 'max_total_controls': total, 'total_controls': sum(row['controls'] + row['group'] for row in layers),
                                   'total_lua_utf8_bytes': sum(row['lua_utf8_bytes'] for row in catalog)}
        if len(pictures) > 1 and len({p.size for p in pictures}) == 1:
            whole = Image.new('RGBA', pictures[0].size)
            for picture in pictures:
                whole.alpha_composite(picture)
            whole.save(stage / 'preview.png')
            summary['composite_preview'] = 'preview.png'
        if mount:
            summary['mount'] = deliver(stage, catalog, mount, inputs, control_budget=total, gil_binding=bound)
        if preview:
            actual = render_mounted_asset(stage, summary['mount'])
            summary.update(status=actual['status'], asset_preview=actual)
        write_json(stage / 'catalog.json', summary)
        return finish(stage, inputs, kind='asset-fit', editor='not_checked', host='not_checked',
                      **{k: summary[k] for k in ('layers', 'composite_preview', 'mount', 'status', 'asset_preview', 'total_controls') if k in summary})


def _text_rows(row: dict[str, Any], mount: dict[str, Any], controls=0) -> tuple[list[dict[str, Any]], Image.Image]:
    """A layer drawn with coloured text, a line of pixels to a text box."""
    from miliastra.assets.pipeline import compile_grid

    image = row['image']
    scale = min(mount['width'] / image.width, mount['height'] / image.height)
    grid = tuple(max(1, round(side * scale)) for side in image.size)
    if row.get('indexed'):
        from miliastra.assets.rich_rows import indexed_rows

        return indexed_rows(image, grid, controls, mount.get('max_bytes', 4096), row['columns'], row['tolerance'])
    if math.prod(grid) > MAX_GRID_PIXELS:
        raise ValueError('彩色文本层的整张画布最多 1,048,576 个像素，请减小挂载宽高。')
    # Only encode the requested patch. Keep the full grid for positioning and layer motion.
    x, y, w, h = row.get('region', [0, 0, *image.size])
    left, top, right, bottom = display_box([x, y, w, h, 1], image.size, grid)
    patch_size = (right - left, bottom - top)
    if math.prod(patch_size) > EXACT_MAX_PIXELS:
        raise ValueError('彩色文本行的显示网格最多 65,536 个像素，请缩小 region 或减小挂载宽高。')
    # Sample on the same grid as the full image. Resizing the crop independently
    # shifts strokes when a region boundary falls between display pixels.
    patch = image
    if 'region' in row:
        if grid != image.size:
            patch = image.convert('RGBa').resize(grid, Image.Resampling.BOX).convert('RGBA')
        patch = patch.crop((left, top, right, bottom))
    raster, data, _ = compile_grid(patch, patch_size, 'text', {'text_mode': 'rgba-rows-v1', 'columns': 64, 'max_bytes': mount.get('max_bytes', 4096)})
    if not data['tiles'] and image.getchannel('A').crop((x, y, x + w, y + h)).getbbox():
        raise ValueError(f"图层 {row['name']} 在显示尺寸中丢失全部可见像素，请提高挂载宽高。")
    if 'region' in row:
        for tile in data['tiles']:
            tile['x'] += left
            tile['y'] += top
        canvas = Image.new('RGBA', grid)
        canvas.paste(raster, (left, top))
        raster = canvas
    return data['tiles'], raster


def main(argv=None):
    parser = argparse.ArgumentParser(prog='qianxing.py assets fit', description='把一张或多层图片拆成界面控件，附可以直接挂载的脚本')
    parser.add_argument('source', help='图片、图形 JSON 或分层清单')
    parser.add_argument('--spec', required=True)
    parser.add_argument('--out', required=True)
    parser.add_argument('--preview', action='store_true', help='运行挂载 Lua 并附上画面')
    args = parser.parse_args(argv)
    result = build(args.source, args.spec, args.out, preview=args.preview)
    print(json.dumps(result, ensure_ascii=False))
    return 2 if result.get('status') == 'failed' else 0


if __name__ == '__main__':
    raise SystemExit(main())
