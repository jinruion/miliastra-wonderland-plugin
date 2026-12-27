"""Encode display pixels as bounded runs in native rich-text controls."""
from itertools import groupby
import math
import re


def encode_rows(image, columns, max_bytes, *, limit=None, font_size=32):
    pixels = image.load()
    tiles = []
    glyph = '█'
    for y in range(image.height):
        # Drop outside margins. Internal transparent cells keep the following runs aligned.
        visible = [x for x in range(image.width) if pixels[x, y][3]]
        if not visible:
            continue
        x, end = visible[0], visible[-1] + 1
        while x < end:
            if not pixels[x, y][3]:
                x += 1
                continue
            start = x
            remaining = max_bytes
            runs = []
            for rgba, values in groupby((pixels[i, y] if pixels[i, y][3] else (0, 0, 0, 0)
                                         for i in range(x, min(x + columns, end)))):
                shade = bytes(rgba if rgba[3] < 255 else rgba[:3]).hex()
                tag = f'<color=#{shade}>'
                overhead = len(tag) + len('</color>')
                length = sum(1 for _ in values)
                take = min(length, (remaining - overhead) // 3)  # █ is three UTF-8 bytes
                if take <= 0:
                    if not runs:
                        raise ValueError('每个文本框的字节预算不足以保存一个带颜色的像素。')
                    break
                runs.append(tag + glyph * take + '</color>')
                x += take
                remaining -= overhead + 3 * take
                if take < length:
                    break
            tiles.append({'x': start, 'y': y, 'width': x - start, 'height': 1,
                          'font_size': font_size, 'text': ''.join(runs)})
            if limit is not None and len(tiles) > limit:
                return None
    return {'tiles': tiles}


def _merge_runs(raster, tolerance):
    """Merge adjacent near-colours without changing alpha or letting the error drift."""
    if not tolerance:
        return
    levels = [min(255, round(i / tolerance) * tolerance) for i in range(256)]
    pixels = raster.load()
    for y in range(raster.height):
        previous = (0, 0, 0, -1)
        for x in range(raster.width):
            r, g, b, a = pixels[x, y]
            if (a != previous[3] or abs(r - previous[0]) > tolerance
                    or abs(g - previous[1]) > tolerance or abs(b - previous[2]) > tolerance):
                previous = (levels[r], levels[g], levels[b], a)
            pixels[x, y] = previous


def indexed_rows(image, grid, controls, max_bytes, columns=512, tolerance=4):
    """Try the display grid first. Count actual tagged rows before accepting a smaller grid."""
    from miliastra.assets.core import display_raster
    from miliastra.assets.pipeline import MAX_GRID_PIXELS

    # Search the long edge in pixels. Splitting depends on the colours, so hold
    # on to the best successful trial, not an estimated characters-per-row ratio.
    longest = max(grid)
    low, high = 1, min(longest, MAX_GRID_PIXELS)
    if image.getchannel('A').getextrema()[0] == 255:
        # Even a solid opaque row needs one tag, and every row must be visible.
        capacity = min(columns, (max_bytes - 23) // 3)
        if capacity < 1:
            raise ValueError('每个文本框的字节预算不足以保存一个带颜色的像素。')
        left, right = 1, high
        while left <= right:
            mid = (left + right) // 2
            w, h = (max(1, round(mid * v / longest)) for v in grid)
            if w * h <= MAX_GRID_PIXELS and h * math.ceil(w / capacity) <= controls:
                left = mid + 1
            else:
                right = mid - 1
        high = right
    side = high
    best = None
    while low <= high:
        size = tuple(max(1, round(side * v / longest)) for v in grid)
        if math.prod(size) > MAX_GRID_PIXELS:
            high = side - 1
            side = (low + high) // 2
            continue
        raster = display_raster(image, size)
        if raster is image:
            raster = image.copy()
        _merge_runs(raster, tolerance)
        data = encode_rows(raster, columns, max_bytes, limit=controls, font_size=28)
        if data is None:
            high = side - 1
        elif not data['tiles'] and image.getchannel('A').getbbox():
            low = side + 1
        else:
            best = data['tiles'], raster
            low = side + 1
        if best and high - low < high // 64:
            break
        side = (low + high) // 2
    if best is None:
        raise ValueError('索引色文本行无法保留可见像素，请增加控件或文本字节预算。')
    return best


def indexed_lua(tiles, *, source_size, grid_size):
    """Store repeated colour runs only once, with short printable keys in the script."""
    from miliastra.assets.pipeline import lua

    alphabet = 'ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-_'
    dictionary, rows = {}, []
    for tile in tiles:
        indices = []
        for color, glyphs in re.findall(r'<color=#([0-9a-f]+)>(█+)</color>', tile['text']):
            indices.append(dictionary.setdefault((color, len(glyphs)), len(dictionary)))
            if len(dictionary) > 65536:
                dictionary.clear()
                rows.clear()
                return data_lua(tiles, source_size=source_size, grid_size=grid_size)
        rows.append([tile['x'], tile['y'], tile['width'], indices])
    # A dictionary is counterproductive for noisy images with few repeated spans.
    if len(dictionary) > sum(len(row[3]) for row in rows) // 3:
        dictionary.clear()
        rows.clear()
        return data_lua(tiles, source_size=source_size, grid_size=grid_size)
    digits = max(1, ((len(dictionary) - 1).bit_length() + 5) // 6)
    keys = [''.join(alphabet[(i >> (6 * j)) & 63] for j in range(digits)) for i in range(len(dictionary))]
    codes = ''.join(f'{key}{color}:{length};' for key, (color, length) in zip(keys, dictionary))
    for row in rows:
        row[3] = ''.join(keys[i] for i in row[3])
    return ('local codes = ' + lua(codes) + '\nlocal rows = ' + lua(rows) +
            '\nlocal pattern = "' + '.' * digits + '"\n' + '''local spans, tiles = {}, {}
for key, color, length in codes:gmatch("(" .. pattern .. ")(%x+):(%d+);") do
    spans[key] = "<color=#" .. color .. ">" .. string.rep("█", tonumber(length)) .. "</color>"
end
for i, row in ipairs(rows) do
    local text = row[4]:gsub(pattern, spans)
    tiles[i] = {x=row[1], y=row[2], width=row[3], height=1, fontSize=28, text=text}
end
''' + f'return {{w={source_size[0]},h={source_size[1]},grid_width={grid_size[0]},grid_height={grid_size[1]},tiles=tiles}}\n')


def data_lua(tiles, *, source_size=None, grid_size=None):
    """Keep markup out of the Lua source, expanding each native text run once at load."""
    from miliastra.assets.pipeline import lua

    rows = []
    for tile in tiles:
        runs = re.findall(r'<color=#([0-9a-f]+)>(█+)</color>', tile['text'])
        packed = ''.join(f'{color}:{len(glyphs)};' for color, glyphs in runs)
        rows.append([tile['x'], tile['y'], tile['width'], packed])
    dimensions = ''
    if source_size is not None:
        dimensions = (f'w={source_size[0]},h={source_size[1]},'
                      f'grid_width={grid_size[0]},grid_height={grid_size[1]},')
    return ('local rows = ' + lua(rows) + '\n' + '''local tiles = {}
for i, row in ipairs(rows) do
    local runs = {}
    for color, count in row[4]:gmatch("(%x+):(%d+);") do
        runs[#runs + 1] = "<color=#" .. color .. ">" .. string.rep("█", tonumber(count)) .. "</color>"
    end
    tiles[i] = {x=row[1], y=row[2], width=row[3], height=1, fontSize=''' + str(tiles[0]['font_size'] if tiles else 32) + ''', text=table.concat(runs)}
end
''' + 'return {' + dimensions + 'tiles=tiles}\n')


def deliver_rows(stage, mount, asset, budget):
    from authoring_io import PLUGIN, sha_file
    from miliastra.assets.fit_mount import write_mount_preview
    from miliastra.assets.pipeline import lua

    mount = {**mount, 'grid_width': asset['grid_size'][0], 'grid_height': asset['grid_size'][1]}
    runtime = ((PLUGIN / 'scripts/runtime_text_row_layout.lua').read_text(encoding='utf-8') + '\n'
               + (PLUGIN / 'scripts/runtime_text_rows.lua').read_text(encoding='utf-8'))
    data = (stage / 'data.lua').read_text(encoding='utf-8')
    script = stage / 'mounted.lua'
    script.write_text('local MOUNT = ' + lua(mount) + '\nlocal DATA = (function()\n' + data +
                      'end)()\n' + runtime, encoding='utf-8', newline='\n')
    digest = sha_file(script)
    count = asset['controls']
    write_mount_preview(stage, mount, digest, 'textbox', f'已创建 {count} 个图元文本框。')
    return {'script': script.name, 'sha256': digest, **mount, 'controls': count,
            'control_budget': budget, 'template_kind': 'textbox', 'preview_spec': 'preview.json',
            'lua_utf8_bytes': script.stat().st_size, 'preview_binding': 'explicit_software_template',
            'font_calibration': 'beyond-windows-32'}
