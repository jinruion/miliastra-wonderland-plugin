"""Bounded, in-memory OBJ and GLB readers for static model fitting.

Inputs are right-handed, Y-up, in metres. As in model_web.glb, the game frame mirrors Z.
Face RGB can also sample an embedded texture. Local OBJ sidecars require explicit opt-in.
"""
import base64
import binascii
import io
import json
import math
import struct

from .mesh_texture import Images, ObjMaterials, Texture, face_color, srgb


MAX_BYTES = 32 * 1024 * 1024
MAX_TRIANGLES = 100_000
_DEFAULT = (190, 194, 200)


def _vector(values, size, limit=1e6):
    if (not isinstance(values, (list, tuple)) or len(values) != size
            or any(type(v) not in (int, float) or not -limit <= v <= limit for v in values)):
        raise ValueError(f'网格需要 {size} 个有限数值，绝对值不能超过 {limit:g}')
    return tuple(float(v) for v in values)


def _cross(a, b, c):
    x, y, z = (v - u for u, v in zip(a, b))
    i, j, k = (v - u for u, v in zip(a, c))
    return y * k - z * j, z * i - x * k, x * j - y * i


def _convex(points):
    # Project onto the plane with the greatest signed area and check every edge's inner half-plane.
    normals = [_cross(points[0], b, c) for b, c in zip(points[1:], points[2:])]
    area = tuple(map(sum, zip(*normals)))
    axis = max(range(3), key=lambda i: abs(area[i]))
    if not area[axis] or len(set(points)) != len(points):
        return False
    i, j = (axis + 1) % 3, (axis + 2) % 3
    for a, b in zip(points, points[1:] + points[:1]):
        x, y = b[i] - a[i], b[j] - a[j]
        for p in points:
            if (x * (p[j] - a[j]) - y * (p[i] - a[i])) / area[axis] < -1e-10:
                return False
    return True


def _obj_index(text, count, number):
    try:
        i = int(text)
    except ValueError as exc:
        raise ValueError(f'OBJ 第 {number} 行索引无效') from exc
    if not i or abs(i) > count:
        raise ValueError(f'OBJ 第 {number} 行索引越界')
    return i - 1 if i > 0 else count + i


def _obj(data, warnings, materials):
    positions, colours, coords = [], [], []
    material = None
    stream = io.TextIOWrapper(io.BytesIO(data), encoding='utf-8-sig')
    for number, line in enumerate(iter(lambda: stream.readline(65537), ''), 1):
        if len(line) > 65536:
            raise ValueError(f'OBJ 第 {number} 行过长')
        words = line.partition('#')[0].split()
        if not words:
            continue
        tag, *fields = words
        if tag == 'v':
            if len(positions) >= MAX_TRIANGLES * 3 or len(fields) not in (3, 4, 6, 7):
                raise ValueError(f'OBJ 第 {number} 行顶点数量或格式不支持')
            try:
                values = [float(v) for v in fields]
            except ValueError as exc:
                raise ValueError(f'OBJ 第 {number} 行顶点数值无效') from exc
            if len(values) == 4 and values[3] != 1:
                raise ValueError(f'OBJ 第 {number} 行不支持非单位齐次坐标')
            positions.append(_vector(values[:3], 3))
            rgb = None
            if len(values) >= 6:
                colour = _vector(values[3:], len(values) - 3, 255)
                if min(colour) < 0:
                    raise ValueError(f'OBJ 第 {number} 行顶点颜色不能为负数')
                factor = 255 if max(colour[:3]) <= 1 else 1
                rgb = tuple(round(v * factor) for v in colour[:3])
                if len(colour) == 4:
                    warnings.add('OBJ 顶点只读取 RGB，忽略透明度')
            colours.append(rgb)
        elif tag == 'vt' and materials:
            if len(coords) >= MAX_TRIANGLES * 3 or len(fields) not in (1, 2, 3):
                raise ValueError(f'OBJ 第 {number} 行纹理坐标数量或格式不支持')
            try:
                values = [float(v) for v in fields]
            except ValueError as exc:
                raise ValueError(f'OBJ 第 {number} 行纹理坐标无效') from exc
            coords.append(_vector((values + [0])[:2], 2))
        elif tag == 'f':
            if not 3 <= len(fields) <= 256:
                raise ValueError(f'OBJ 第 {number} 行需要 3–256 个顶点，请先三角化')
            indices, uv = [], []
            for field in fields:
                vertex, _, rest = field.partition('/')
                indices.append(_obj_index(vertex, len(positions), number))
                tex = rest.partition('/')[0]
                uv.append(coords[_obj_index(tex, len(coords), number)] if materials and tex else None)
            if len(indices) > 3 and not _convex([positions[i] for i in indices]):
                raise ValueError(f'OBJ 第 {number} 行不是凸面，请先三角化')
            for k in range(1, len(indices) - 1):
                ids = indices[0], indices[k], indices[k+1]
                rgb = None
                if materials and material:
                    rgb = materials.color(material, (uv[0], uv[k], uv[k+1]), [colours[i] for i in ids])
                if rgb is None:
                    rgb = tuple(round(sum((colours[i] or _DEFAULT)[j] for i in ids) / 3) for j in range(3))
                yield (*(positions[i] for i in ids), rgb, False)
        elif tag in ('mtllib', 'usemtl'):
            if not materials:
                warnings.add('OBJ 不读取外部材质或贴图，只采用顶点色或默认色')
            elif tag == 'mtllib':
                materials.library(' '.join(fields))
            else:
                material = ' '.join(fields)
        elif tag not in ('vn', 'vt', 'o', 'g', 's'):
            warnings.add('OBJ 只读取顶点和多边形面，已忽略其他指令')


def _uint(value, what):
    if type(value) is not int or value < 0:
        raise ValueError(f'GLB 的 {what} 必须是非负整数')
    return value


def _list(obj, key):
    value = obj.get(key, [])
    if not isinstance(value, list):
        raise ValueError(f'GLB 的 {key} 应为数组')
    return value


def _ref(doc, key, i):
    rows = _list(doc, key)
    if _uint(i, key) >= len(rows) or not isinstance(rows[i], dict):
        raise ValueError(f'GLB 的 {key} 索引或记录无效')
    return rows[i]


def _extensions(item):
    extensions = item.get('extensions', {})
    if not isinstance(extensions, dict):
        raise ValueError('GLB 扩展字段应为对象')
    return extensions


class _Accessor:
    """Validate the view once. Fetch only referenced vertices, even for repeated mesh instances."""
    def __init__(self, doc, binary, index, semantic):
        item = _ref(doc, 'accessors', index)
        if 'sparse' in item:
            raise ValueError('请先将 GLB 稀疏访问器展开')
        view = _ref(doc, 'bufferViews', item['bufferView'])
        if _uint(view['buffer'], 'buffer') != 0 or 'EXT_meshopt_compression' in _extensions(view):
            raise ValueError('GLB 只支持未压缩的内嵌缓冲区')
        kind, code = item['type'], _uint(item['componentType'], 'componentType')
        normalized = item.get('normalized', False)
        if semantic == 'POSITION':
            supported = kind == 'VEC3' and code == 5126 and not normalized
        elif semantic == 'indices':
            supported = kind == 'SCALAR' and code in (5121, 5123, 5125) and not normalized
        else:
            supported = (kind == 'VEC2' if semantic.startswith('TEXCOORD') else kind in ('VEC3', 'VEC4')) and (
                code == 5126 and not normalized or code in (5121, 5123) and normalized is True)
        if type(normalized) is not bool or not supported:
            raise ValueError(f'GLB 不支持此 {semantic} 数据格式')
        count = {'SCALAR': 1, 'VEC2': 2, 'VEC3': 3, 'VEC4': 4}[kind]
        fmt = {5121: 'B', 5123: 'H', 5125: 'I', 5126: 'f'}[code]
        self.row = struct.Struct('<' + fmt * count)
        self.divisor = {5121: 255, 5123: 65535}[code] if normalized else 1
        self.count = _uint(item['count'], 'count')
        self.stride = _uint(view.get('byteStride', self.row.size), 'byteStride')
        base = _uint(view.get('byteOffset', 0), 'byteOffset')
        end = base + _uint(view['byteLength'], 'byteLength')
        self.start = base + _uint(item.get('byteOffset', 0), 'byteOffset')
        if (not 1 <= self.count <= MAX_TRIANGLES * 3 or end > len(binary)
                or not self.row.size <= self.stride <= 252
                or self.start + (self.count - 1) * self.stride + self.row.size > end):
            raise ValueError('GLB 数据数量、步长或缓冲区范围无效')
        self.binary = binary

    def __getitem__(self, index):
        if not 0 <= index < self.count:
            raise ValueError('GLB 顶点索引越界')
        return self.row.unpack_from(self.binary, self.start + index * self.stride)


def _matrix(node):
    if 'matrix' in node:
        m = _vector(node['matrix'], 16)
        if m[3::4] != (0, 0, 0, 1) or any(k in node for k in ('translation', 'rotation', 'scale')):
            raise ValueError('GLB 节点矩阵不是仿射变换或与 TRS 并用')
        return tuple(m[i::4] for i in range(4))  # column-major in glTF
    translation = _vector(node.get('translation', [0, 0, 0]), 3)
    scale = _vector(node.get('scale', [1, 1, 1]), 3)
    quat = _vector(node.get('rotation', [0, 0, 0, 1]), 4)
    length = math.hypot(*quat)
    if abs(length - 1) > 1e-3:
        raise ValueError('GLB 旋转需要单位四元数')
    x, y, z, w = (v / length for v in quat)
    rotation = ((1 - 2*(y*y + z*z), 2*(x*y - z*w), 2*(x*z + y*w)),
                (2*(x*y + z*w), 1 - 2*(x*x + z*z), 2*(y*z - x*w)),
                (2*(x*z - y*w), 2*(y*z + x*w), 1 - 2*(x*x + y*y)))
    return tuple(tuple(v * s for v, s in zip(row, scale)) + (t,)
                 for row, t in zip(rotation, translation)) + ((0, 0, 0, 1),)


def _instances(doc):
    identity = _matrix({})
    nodes = _list(doc, 'nodes')
    if len(nodes) > 16384:
        raise ValueError('GLB 最多支持 16384 个节点')
    if 'scenes' in doc or 'scene' in doc:
        roots = _list(_ref(doc, 'scenes', doc.get('scene', 0)), 'nodes')
    elif nodes:
        children = {_uint(i, 'children') for node in nodes for i in _list(node, 'children')}
        roots = [i for i in range(len(nodes)) if i not in children]
    else:
        for mesh in _list(doc, 'meshes'):
            yield mesh, identity
        return
    seen = set()

    def visit(index, parent, depth):
        node = _ref(doc, 'nodes', index)
        if depth > 64 or index in seen:
            raise ValueError('GLB 节点重复引用、成环或超过 64 层')
        seen.add(index)
        if 'skin' in node or 'EXT_mesh_gpu_instancing' in _extensions(node):
            raise ValueError('请先烘焙 GLB 蒙皮或 GPU 实例')
        columns = tuple(zip(*_matrix(node)))
        world = tuple(_vector([sum(a * b for a, b in zip(row, col)) for col in columns], 4)
                      for row in parent)
        if 'mesh' in node:
            yield _ref(doc, 'meshes', node['mesh']), world
        for child in _list(node, 'children'):
            yield from visit(child, world, depth + 1)

    for root in roots:
        yield from visit(root, identity, 1)
    if 'scenes' not in doc and len(seen) != len(nodes):
        raise ValueError('GLB 节点缺少根节点或存在循环引用')


def _rgba(values, warnings, *, mask=False):
    if not isinstance(values, (list, tuple)) or len(values) not in (3, 4):
        raise ValueError('GLB 颜色必须为 RGB 或 RGBA')
    values = _vector(values, len(values), 1)
    if min(values) < 0:
        raise ValueError('GLB 颜色不能为负')
    if len(values) == 4 and values[3] != 1:
        if mask:
            raise ValueError('表层保色需要先将 GLB 材质和顶点透明度烘焙到贴图')
        warnings.add('GLB 忽略透明度')
    return values[:3]


def _texture(doc, binary, info, attrs, count, images, warnings, cutoff):
    transform = _extensions(info).get('KHR_texture_transform', {})
    index = _uint(transform.get('texCoord', info.get('texCoord', 0)), 'texCoord')
    key = f'TEXCOORD_{index}'
    if key not in attrs:
        warnings.add(f'GLB 缺少 {key}，忽略该图元贴图')
        return None, None
    tex = _ref(doc, 'textures', info['index'])
    source = tex['source']
    image = _ref(doc, 'images', source)
    if 'uri' in image:
        uri = image['uri']
        if not uri.startswith(('data:image/png;base64,', 'data:image/jpeg;base64,')):
            warnings.add('GLB 不读取外部贴图，只使用基色、顶点色或默认色')
            return None, None
        fmt = 'PNG' if uri.startswith('data:image/png;') else 'JPEG'

        def load():
            try:
                return base64.b64decode(uri.split(',', 1)[1], validate=True)
            except (ValueError, binascii.Error) as exc:
                raise ValueError('GLB 内嵌贴图的 base64 数据无效') from exc
    else:
        fmt = {'image/png': 'PNG', 'image/jpeg': 'JPEG'}.get(image.get('mimeType'))
        if not fmt:
            raise ValueError('GLB 内嵌贴图只支持 PNG、JPEG')
        view = _ref(doc, 'bufferViews', image['bufferView'])
        offset = _uint(view.get('byteOffset', 0), 'byteOffset')
        end = offset + _uint(view['byteLength'], 'byteLength')
        if _uint(view['buffer'], 'buffer') != 0 or end > len(binary):
            raise ValueError('GLB 内嵌贴图范围无效')

        def load():
            return binary[offset:end]

    uv = _Accessor(doc, binary, attrs[key], key)
    if uv.count != count:
        raise ValueError('GLB 顶点与纹理坐标数量不匹配')
    sampler = _ref(doc, 'samplers', tex['sampler']) if 'sampler' in tex else {}
    texture = Texture(images.load(source, load, fmt), sampler.get('wrapS', 10497),
                      sampler.get('wrapT', 10497), cutoff=cutoff)
    dx, dy = _vector(transform.get('offset', (0, 0)), 2)
    sx, sy = _vector(transform.get('scale', (1, 1)), 2)
    angle, = _vector([transform.get('rotation', 0)], 1)
    co, si = math.cos(angle), math.sin(angle)

    def coords(i):
        x, y = _vector(uv[i], 2)
        x, y = x * sx / uv.divisor, y * sy / uv.divisor
        return dx + co*x - si*y, dy + si*x + co*y

    return texture, coords


def _primitive(doc, binary, prim, world, warnings, images):
    if (_uint(prim.get('mode', 4), 'mode') != 4 or prim.get('targets')
            or 'KHR_draco_mesh_compression' in _extensions(prim)):
        raise ValueError('GLB 只支持未压缩、无形变的静态三角面')
    attrs = prim['attributes']
    points = _Accessor(doc, binary, attrs['POSITION'], 'POSITION')
    indices = _Accessor(doc, binary, prim['indices'], 'indices') if 'indices' in prim else None
    colours = _Accessor(doc, binary, attrs['COLOR_0'], 'COLOR_0') if 'COLOR_0' in attrs else None
    count = indices.count if indices else points.count
    if count % 3 or (colours and colours.count != points.count):
        raise ValueError('GLB 三角面索引数或颜色数量不匹配')
    mat = _ref(doc, 'materials', prim['material']) if 'material' in prim else {}
    pbr = mat.get('pbrMetallicRoughness', {})
    mode = mat.get('alphaMode', 'OPAQUE')
    cutoff = None
    if mode != 'OPAQUE':
        if not images.surface_colors:
            warnings.add('GLB 忽略透明度')
        elif mode == 'MASK':
            cutoff, = _vector([mat.get('alphaCutoff', .5)], 1, 1)
            if cutoff < 0:
                raise ValueError('表层保色的 alphaCutoff 需在 0–1 之间')
        else:
            raise ValueError('表层保色支持 OPAQUE 和 MASK，请先将半透明材质烘焙成遮罩')
    texture = None
    if 'baseColorTexture' in pbr:
        texture, coords = _texture(doc, binary, pbr['baseColorTexture'], attrs, points.count,
                                   images, warnings, cutoff)
        if images.surface_colors and texture is None:
            raise ValueError('表层保色需要有效 UV 和内嵌贴图')
    if ('metallicRoughnessTexture' in pbr or any(k in mat for k in (
            'normalTexture', 'occlusionTexture', 'emissiveTexture'))):
        warnings.add('GLB 只采样基础色贴图，忽略其他贴图')
    if _extensions(mat):
        warnings.add('GLB 只读取基础材质色，忽略材质扩展')
    base = _rgba(pbr.get('baseColorFactor', [1, 1, 1, 1]), warnings, mask=cutoff is not None)
    rgb = tuple(map(srgb, base)) if 'baseColorFactor' in pbr else _DEFAULT
    a, b, c = (row[:3] for row in world[:3])
    mirrored = sum(x * y for x, y in zip(a, _cross((0, 0, 0), b, c))) < 0

    def vertex(i):
        x, y, z = points[i]
        return _vector([r[0] * x + r[1] * y + r[2] * z + r[3] for r in world[:3]], 3)

    for start in range(0, count, 3):
        ids = range(start, start + 3)
        if indices:
            ids = [indices[i][0] for i in ids]
        if texture or colours:
            factors = (base,) * 3
            if colours:
                values = [_rgba(tuple(v / colours.divisor for v in colours[i]), warnings,
                                mask=cutoff is not None) for i in ids]
                factors = [tuple(f * v for f, v in zip(base, color)) for color in values]
            rgb = face_color(texture, [coords(i) for i in ids] if texture else None, factors, mirrored=mirrored)
        yield (*(vertex(i) for i in ids), rgb, mirrored)


def _glb(data, warnings, surface_colors):
    magic, version, length, size, tag = struct.unpack_from('<4sIII4s', data)
    if (magic != b'glTF' or version != 2 or length != len(data) or tag != b'JSON'
            or size % 4 or size > 4 * 1024 * 1024):
        raise ValueError('请提供有效的 GLB 2.0 文件，JSON 不超过 4 MiB')
    n, tag = struct.unpack_from('<I4s', data, 20 + size)
    if tag != b'BIN\0' or n % 4 or 28 + size + n != length:
        raise ValueError('GLB 必须有且仅有一个内嵌 BIN 块')
    try:
        doc = json.loads(data[20:20+size].decode('utf-8'))
    except ValueError as exc:
        raise ValueError('GLB 的 JSON 数据无效') from exc
    if doc['asset']['version'] != '2.0' or len(_list(doc, 'buffers')) != 1 or 'uri' in doc['buffers'][0]:
        raise ValueError('只支持单个内嵌缓冲区的 GLB 2.0 文件')
    if set(_list(doc, 'extensionsRequired')) - {'KHR_materials_unlit', 'KHR_texture_transform'}:
        raise ValueError('请先移除 GLB 必需的扩展或导出为标准三角网格')
    if doc.get('animations'):
        warnings.add('GLB 只读取静态初始姿态，忽略动画')
    limit = _uint(doc['buffers'][0]['byteLength'], 'byteLength')
    if not 0 <= n - limit <= 3:
        raise ValueError('GLB 缓冲区长度无效')
    binary = memoryview(data)[28+size:28+size+limit]
    images = Images(surface_colors)
    for mesh, world in _instances(doc):
        primitives = _list(mesh, 'primitives')
        if not primitives:
            raise ValueError('GLB 网格缺少图元')
        for prim in primitives:
            yield from _primitive(doc, binary, prim, world, warnings, images)


def read_mesh(data: bytes, suffix: str, *, obj_dir=None, asset_hashes=None, surface_colors=False):
    """Return a list of (a, b, c, rgb) in game space and a list of diagnostic strings."""
    suffix = suffix.lower()
    if suffix not in ('.obj', '.glb'):
        raise ValueError('网格格式只支持 .obj 或 .glb')
    if obj_dir is not None and suffix != '.obj':
        raise ValueError('外部材质目录只适用于 OBJ')
    if not data or len(data) > MAX_BYTES:
        raise ValueError('网格文件不能为空且不能超过 32 MiB')
    triangles, warnings = [], set()
    try:
        materials = (ObjMaterials(obj_dir, asset_hashes, warnings, surface_colors)
                     if obj_dir is not None else None)
        faces = _obj(data, warnings, materials) if suffix == '.obj' else _glb(data, warnings, surface_colors)
        for i, (a, b, c, rgb, mirrored) in enumerate(faces, 1):
            if i > MAX_TRIANGLES:
                raise ValueError(f'网格展开实例后最多支持 {MAX_TRIANGLES} 个三角面')
            if math.hypot(*_cross(a, b, c)) <= 1e-12:
                warnings.add('已跳过退化三角面')
                continue
            # Mirroring Z reverses winding unless the instance already has a negative determinant.
            if not mirrored:
                b, c = c, b
            triangles.append((*((x, y, -z) for x, y, z in (a, b, c)), rgb))
    except (KeyError, IndexError, TypeError, AttributeError, OverflowError, RecursionError,
            UnicodeError, struct.error) as exc:
        raise ValueError('网格格式无效，请检查 UTF-8 文本或 GLB 结构') from exc
    if not triangles:
        raise ValueError('网格中没有有效三角面')
    return triangles, sorted(warnings)
