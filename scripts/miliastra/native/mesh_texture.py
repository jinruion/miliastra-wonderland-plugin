"""Bounded PNG/JPEG samplers and opt-in same-directory Wavefront materials."""
import hashlib
import io
import math
import ntpath
import os
from pathlib import Path, PureWindowsPath
import stat


_MAX_BYTES = 8 * 1024 * 1024
_MAX_TOTAL = 32 * 1024 * 1024
_MAX_PIXELS = 16 * 1024 * 1024
_MAX_FILES = 32
_FORMATS = {'.png': 'PNG', '.jpg': 'JPEG', '.jpeg': 'JPEG'}
_LINEAR = tuple(x / 12.92 if x <= .04045 else ((x + .055) / 1.055) ** 2.4
                for x in (i / 255 for i in range(256)))


def srgb(value):
    return round(255 * (12.92 * value if value <= .0031308 else 1.055 * value ** (1/2.4) - .055))


class Images:
    """Decode only referenced images and share their pixels between samplers and instances."""
    def __init__(self, surface_colors=False):
        self.surface_colors = surface_colors
        self.cache = {}
        self.remaining = _MAX_PIXELS
        self.bytes_left = _MAX_TOTAL

    def load(self, key, loader, fmt):
        if key in self.cache:
            return self.cache[key]
        if len(self.cache) >= _MAX_FILES:
            raise ValueError('最多支持 32 张贴图')
        data = loader()
        if not 0 < len(data) <= min(_MAX_BYTES, self.bytes_left):
            raise ValueError('贴图单张不超过 8 MiB，总计不超过 32 MiB')
        from PIL import Image
        try:
            with Image.open(io.BytesIO(data), formats=[fmt]) as image:
                w, h = image.size
                if max(w, h) > 8192 or w * h > self.remaining:
                    raise ValueError('贴图单边不能超过 8192，总像素不能超过 16777216')
                if getattr(image, 'is_animated', False):
                    raise ValueError('请使用静态贴图')
                alpha = None
                if self.surface_colors and ('A' in image.getbands() or 'transparency' in image.info):
                    channel = image.convert('RGBA').getchannel('A')
                    if channel.getextrema()[0] < 255:
                        alpha = channel.tobytes()
                pixels = image.convert('RGB').tobytes()
        except (Image.DecompressionBombError, Image.DecompressionBombWarning, OSError, SyntaxError) as exc:
            raise ValueError('贴图解码失败，请检查 PNG/JPEG 格式、内容及尺寸') from exc
        self.remaining -= w * h
        self.bytes_left -= len(data)
        self.cache[key] = w, h, pixels, alpha
        return self.cache[key]


def _index(value, size, wrap):
    i = math.floor(value * size)
    if wrap == 33071:  # CLAMP_TO_EDGE
        return min(size - 1, max(0, i))
    if wrap == 33648:  # MIRRORED_REPEAT
        i %= 2 * size
        return i if i < size else 2 * size - 1 - i
    return i % size  # REPEAT


class Texture:
    def __init__(self, image, wrap_s=10497, wrap_t=10497, *, flip_v=False, cutoff=None):
        if any(mode not in (10497, 33071, 33648) for mode in (wrap_s, wrap_t)):
            raise ValueError('GLB 贴图只支持重复、镜像重复和边缘钳制')
        self.width, self.height, self.pixels, alpha = image
        self.alpha = alpha if cutoff else None
        self.cutoff = cutoff
        self.wrap_s, self.wrap_t, self.flip_v = wrap_s, wrap_t, flip_v

    def _offset(self, u, v):
        x = _index(u, self.width, self.wrap_s)
        y = _index(v, self.height, self.wrap_t)
        if self.flip_v:  # OBJ's v=0 starts at the bottom, glTF's at the top.
            y = self.height - 1 - y
        return y * self.width + x

    def sample(self, u, v):
        start = 3 * self._offset(u, v)
        return self.pixels[start:start+3]

    def visible(self, u, v):
        return self.alpha is None or self.alpha[self._offset(u, v)] >= self.cutoff * 255


class TextureColor(tuple):
    """Centroid RGB for a panel. Closed meshes sample the same UVs at each ray hit."""

    def sample(self, s, r):
        a, b, c = self.uv
        t = 1 - s - r
        texel = self.texture.sample(t*a[0] + s*b[0] + r*c[0], t*a[1] + s*b[1] + r*c[1])
        x, y, z = self.factors
        return tuple(srgb(_LINEAR[v] * (t*i + s*j + r*k)) for v, i, j, k in zip(texel, x, y, z))


def face_color(texture, uv, factors, *, mirrored=False):
    """Interpolate linear factors; undo the game's winding swap for the barycentric weights."""
    if texture is None:
        return tuple(srgb(sum(channel) / 3) for channel in zip(*factors))
    if not mirrored:
        uv = uv[0], uv[2], uv[1]
        factors = factors[0], factors[2], factors[1]
    u, v = (sum(channel) / 3 for channel in zip(*uv))
    texel = texture.sample(u, v)
    color = TextureColor(srgb(_LINEAR[c] * sum(channel) / 3) for c, channel in zip(texel, zip(*factors)))
    color.texture, color.uv, color.factors = texture, uv, factors
    return color


def _name(text, extensions):
    name = text[1:-1] if text.startswith('"') and text.endswith('"') else text
    # Apply Windows restrictions on every platform, including streams and device names.
    reserved = ntpath.isreserved(name) if hasattr(ntpath, 'isreserved') else PureWindowsPath(name).is_reserved()
    if (reserved or len(name) > 255 or name.startswith(('.', '-')) or name != name.strip()
            or any(c in '/\\:<>"|?*' or ord(c) < 32 for c in name)
            or Path(name).suffix.lower() not in extensions):
        raise ValueError('OBJ 材质和贴图仅允许同目录下的普通 .mtl、.png、.jpg 或 .jpeg 文件名')
    return name


def _link(info):
    return (stat.S_ISLNK(info.st_mode)
            or getattr(info, 'st_file_attributes', 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT)


class ObjMaterials:
    """No filesystem access unless the caller explicitly supplies this OBJ's directory."""

    def __init__(self, directory, hashes, warnings, surface_colors=False):
        self.root = Path(directory).absolute()
        if (self.root.drive.startswith('\\\\') or self.root.anchor == '//'
                or _link(self.root.lstat()) or not self.root.is_dir()):
            raise ValueError('OBJ 材质目录必须为本地普通目录，不能使用符号链接')
        self.files, self.materials, self.textures = set(), {}, {}
        self.images = Images(surface_colors)
        self.remaining = _MAX_TOTAL
        self.hashes, self.warnings = hashes, warnings

    def _read(self, name, max_bytes):
        path = self.root / name
        if len(self.files) >= _MAX_FILES:
            raise ValueError('OBJ 材质和贴图合计最多 32 个文件')
        limit = min(max_bytes, self.remaining)
        try:
            info = path.lstat()
            if _link(info) or not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
                raise ValueError('OBJ 材质和贴图不允许链接或特殊文件')
            if not 0 < info.st_size <= limit:
                raise ValueError('MTL 最大 1 MiB，单张贴图最大 8 MiB，合计最大 32 MiB')
            flags = (os.O_RDONLY | getattr(os, 'O_NOFOLLOW', 0) | getattr(os, 'O_BINARY', 0)
                     | getattr(os, 'O_NONBLOCK', 0))
            with os.fdopen(os.open(path, flags), 'rb') as stream:
                if not os.path.samestat(info, os.fstat(stream.fileno())):
                    raise ValueError('OBJ 材质或贴图在读取前已变更')
                data = stream.read(limit + 1)
        except OSError as exc:
            raise ValueError(f'无法读取同目录的 OBJ 材质或贴图 {name}') from exc
        if len(data) > limit:
            raise ValueError('OBJ 材质或贴图超出大小限制')
        self.remaining -= len(data)
        self.files.add(name)
        if self.hashes is not None:
            self.hashes[str(path)] = hashlib.sha256(data).hexdigest()
        return data

    def library(self, filename):
        filename = _name(filename, ('.mtl',))
        if filename in self.files:
            return
        current = None
        for line in self._read(filename, 1024 * 1024).decode('utf-8-sig').splitlines():
            words = line.partition('#')[0].split(None, 1)
            if not words:
                continue
            if words[0] == 'newmtl':
                if len(words) != 2 or len(self.materials) >= 4096:
                    raise ValueError('MTL 材质名称缺失或材质数超过 4096')
                current = self.materials[words[1].strip()] = {}
            elif words[0] in ('Kd', 'map_Kd'):
                if current is None or len(words) != 2:
                    raise ValueError('MTL 需要在 newmtl 后提供 Kd 或 map_Kd 参数')
                if words[0] == 'map_Kd':
                    current['map'] = _name(words[1].strip(), _FORMATS)
                else:
                    try:
                        kd = tuple(map(float, words[1].split()))
                    except ValueError as exc:
                        raise ValueError('MTL 的 Kd 需要 RGB 数值') from exc
                    if len(kd) != 3 or any(not 0 <= v <= 1 for v in kd):
                        raise ValueError('MTL 的 Kd 需要三个 0–1 数值')
                    current['kd'] = kd
            elif words[0].startswith('map_') or words[0] in ('d', 'Tr'):
                if self.images.surface_colors and words[0] in ('d', 'Tr', 'map_d'):
                    if current is not None and (words[0] == 'map_d' or len(words) < 2
                                                or float(words[1]) != (1 if words[0] == 'd' else 0)):
                        current['unsupported_alpha'] = True
                    continue
                self.warnings.add('MTL 只读取 Kd 和 map_Kd，忽略透明度及其他贴图')

    def color(self, name, uv, colors):
        material = self.materials.get(name)
        if not material:
            self.warnings.add('OBJ 材质缺失或无漫反射信息，使用顶点色或默认色')
            return None
        if material.get('unsupported_alpha'):
            raise ValueError('表层保色需要将 MTL 透明度烘焙到 map_Kd 的 PNG 通道中')
        texture = None
        if 'map' in material:
            if None in uv:
                if self.images.surface_colors:
                    raise ValueError('表层保色需要 OBJ 贴图面提供完整 UV')
                self.warnings.add('OBJ 面缺少纹理坐标，忽略该面的贴图')
                if 'kd' not in material:
                    return None
            else:
                path = material['map']
                if path not in self.textures:
                    fmt = _FORMATS[Path(path).suffix.lower()]
                    image = self.images.load(path, lambda: self._read(path, _MAX_BYTES), fmt)
                    self.textures[path] = Texture(image, flip_v=True, cutoff=.5)
                texture = self.textures[path]
        kd = material.get('kd', (1, 1, 1))
        factors = [tuple(k * _LINEAR[v] for k, v in zip(kd, rgb)) if rgb else kd for rgb in colors]
        return face_color(texture, uv, factors)
