"""Offline, part-addressable editing. The browser exports authoring input, never a patched save."""
import base64
import json
import math
from pathlib import Path

from authoring_io import finish, output_directory, sha, write_json
from miliastra.native import surface
from miliastra.native.model_gia import decode, normalize
from model_preview import tinted
from model_web import RUNTIME, _linear, _official_note, _primitives, pack_glb


def quaternion(rotation):
    # Reflect game Z, then compose Y * X * Z in the glTF basis.
    x, y, z = (math.radians(a) * k / 2 for a, k in zip(rotation, (-1, -1, 1)))
    a, b, c = map(math.sin, (x, y, z))
    u, v, w = map(math.cos, (x, y, z))
    return [a*v*w + u*b*c, u*b*w - a*v*c, u*v*c - a*b*w, u*v*w + a*b*c]


def layered_glb(elements, sizes):
    binary = bytearray()
    views, accessors, materials, meshes, nodes, roots = [], [], [], [], [], []
    shapes, variants, palette = {}, {}, {}
    for index, element in enumerate(elements):
        roots.append(len(nodes))
        children = []
        nodes.append(dict(name=element['name'], children=children,
                          extras=dict(elementIndex=index, hostSolid=element['host_solid'])))
        for i, part in enumerate(element['parts']):
            ident = part['template_id']
            if ident not in shapes:
                local = dict(template_id=ident, position_m=[0]*3, rotation_deg=[0]*3, scale=[1]*3)
                bases = []
                groups = _primitives([local], sizes, binary, views, accessors, [], base_colors=bases)
                if not groups:
                    raise ValueError(f'模型 {ident} 没有可用的预览三角形')
                shapes[ident] = [(g['attributes'], rgb) for g, rgb in zip(groups, bases)]
            primitives = []
            finish = surface.resolved(element.get('host_surface'), part.get('surface')) or {}
            metal = finish.get('metallic', 0)/100
            rough = .78
            if 'smoothness' in finish:
                rough = max(0, (rough if finish['mode'] == 'add' else 1) - finish['smoothness']/100)
            for attributes, base in shapes[ident]:
                rgb = tinted(base, part['colour'])
                key = base, rgb, metal, rough
                if key not in palette:
                    palette[key] = len(materials)
                    materials.append(dict(doubleSided=True, extras={'baseRGB': base},
                        pbrMetallicRoughness=dict(baseColorFactor=[*map(_linear, rgb), 1],
                                                  metallicFactor=metal, roughnessFactor=rough)))
                primitives.append(dict(attributes=attributes, material=palette[key]))
            key = (ident, tuple(p['material'] for p in primitives))
            if key not in variants:
                variants[key] = len(meshes)
                meshes.append(dict(primitives=primitives))
            x, y, z = part['position_m']
            children.append(len(nodes))
            nodes.append(dict(name=part['name'], mesh=variants[key], translation=[x, y, -z],
                              scale=part['scale'], rotation=quaternion(part['rotation_deg']),
                              extras=dict(elementIndex=index, partIndex=i, templateId=ident, solid=part['solid'])))
    return pack_glb(binary, views, accessors, materials, meshes, nodes, roots)


def build(path, out, template_id=None):
    from scene_authoring import _gil_elements, _listed_sizes, editable_spec

    path = Path(path).resolve()
    ext = path.suffix.lower()
    if template_id is not None and ext != '.gil':
        raise ValueError('--template-id 只用于 .gil')
    raw = path.read_bytes()
    bound = None
    if ext == '.gil':
        from miliastra.native.studio_gil import binding
        original = _gil_elements(raw, template_id, strict_scale=True)
        bound = binding(raw, original, template_id)
        elements = normalize(editable_spec(original))
    elif ext == '.gia':
        elements = normalize(editable_spec(decode(raw, strict_scale=True)))
    elif ext == '.json':
        elements = normalize(json.loads(raw.decode('utf-8-sig')))
    else:
        raise ValueError('studio 只读取模型 JSON、元件 GIA 或关卡 GIL')
    spec = editable_spec(elements)
    sizes = _listed_sizes()
    parts = [p for e in elements for p in e['parts']]
    notes = _official_note(parts, sizes)
    data = layered_glb(elements, sizes)
    page = Path(__file__).with_suffix('.html').read_text(encoding='utf-8')
    payload = json.dumps(dict(spec=spec, notes=notes, bound=bound), separators=(',', ':'), allow_nan=False)
    page = (page.replace('__LICENSE__', (RUNTIME / 'LICENSE').read_text(encoding='utf-8').replace('*/', '* /'))
            .replace('__RUNTIME__', (RUNTIME / 'viewer.min.js').read_text(encoding='utf-8'))
            .replace('__TOOLS__', Path(__file__).with_name('studio_tools.js').read_text(encoding='utf-8'))
            .replace('__BINARY__', base64.b64encode(data).decode('ascii'))
            .replace('__INPUT__', payload.replace('<', r'\u003c')))
    with output_directory(out) as stage:
        (stage / 'studio.html').write_text(page, encoding='utf-8', newline='\n')
        (stage / 'model.glb').write_bytes(data)
        write_json(stage / 'model.json', spec)
        return finish(stage, {str(path): sha(raw)}, kind='element-studio', source=str(path),
                      elements=len(elements), parts=len(parts), notes=notes,
                      checks={'editor': 'not_checked', 'host': 'not_checked'})
