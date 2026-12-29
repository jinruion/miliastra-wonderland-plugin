"""Generate a separate distant asset from co-located, rigid whitebox elements."""
import json
from pathlib import Path
import subprocess

from authoring_io import finish, output_directory, sha, write_json
from .hybrid_fit import _elements
from .model_gia import comparable, decode, encode, normalize


def _choose(parts, budget, keep):
    from lua_host import node_command
    from model_preview import triangles
    from model_web import _smooth_meshes

    n = len(parts)
    if type(budget) is not int or not 1 <= budget <= n <= 5000:
        raise ValueError('远景预算须在 1 和原件数之间，最多处理 5000 件')
    if any(type(i) is not int or not 1 <= i <= n for i in keep):
        raise ValueError('--keep 使用从 1 开始的原零件序号')
    locked = {i for i, part in enumerate(parts, 1) if part['solid']} | set(keep)
    if len(locked) > budget:
        raise ValueError('碰撞和指定保留件数已超过远景预算')
    data, faces = [], 0
    with _smooth_meshes():
        for i, p in enumerate(parts, 1):
            colour = p['colour']
            if (p['template_id'] not in (10009001, 10009002, 10009008, 10009009, 20001925)
                    or colour and (colour['opacity'] != 100 or colour['blend'] != 'cover')):
                raise ValueError('远景仅支持不透明的方块、球、圆柱、圆锥和薄板')
            mesh = [tri for tri, _ in triangles([p])]
            faces += len(mesh)
            if not mesh or faces > 150000:
                raise ValueError('远景预览网格为空或超过 150000 面')
            data.append({'t': mesh, 'rgb': colour['rgb'] if colour else None, 'locked': i in locked})
    try:
        result = subprocess.run([node_command(), str(Path(__file__).with_name('lod_depth.mjs'))],
                                input=json.dumps({'parts': data, 'target': budget}, allow_nan=False).encode(),
                                capture_output=True, timeout=180, check=True)
    except (subprocess.TimeoutExpired, subprocess.CalledProcessError) as exc:
        raise ValueError('远景深度分析超时或失败，请拆小模型') from exc
    answer = json.loads(result.stdout)
    chosen = answer['ids']
    if (len(chosen) != budget or sorted(set(chosen)) != chosen or min(chosen) < 0 or max(chosen) >= n
            or any(i-1 not in chosen for i in locked)):
        raise ValueError('远景分析未保留指定零件')
    rows = answer['rows']
    if len(rows) != 24:
        raise ValueError('模型在部分独立视角没有可测像素，请调整比例或分开处理')
    pixels = sum(r['total'] for r in rows)
    quality = {k + '_pct': 100 * sum(r[k] for r in rows) / pixels for k in ('lost', 'changed', 'depthError')}
    quality['worst_pct'] = max(100 * r['lost'] / r['total'] for r in rows)
    return chosen, {'protected': sorted(locked), 'removed': sorted(set(range(1, n+1)) - {i+1 for i in chosen}),
                    'quality': quality, 'holdout': rows, 'training_views': 26}


def _tier_scene(stage, spec, extra, distances):
    """Far is a subset of near. Store common pieces once and toggle only the difference."""
    from .region_switch import validate_regions
    from platform_version import DEFAULT_VERSION
    from scene_authoring import _part_spec

    if not extra or any(p['solid'] for p in extra):
        raise ValueError('自动分区须至少精简一个无碰撞的装饰件')
    detail = _elements('近景细节', [dict(_part_spec(p), solid=False) for p in extra])
    all_elements = []
    objects, near = [], []
    for prefix, group in [('base', spec), ('detail', detail)]:
        for index, element in enumerate(group['elements'], 1):
            key = f'{prefix}-{index}'
            all_elements.append(dict(element, key=key))
            objects.append({'key': key, 'name': element['name'], 'model': key, 'position_m': [0]*3})
            if prefix == 'detail':
                near.append(key)
    regions = [{'key': 'detail', 'center_m': [0]*3, 'enter_m': distances[0], 'leave_m': distances[1],
                'near': near, 'far': []}]
    validate_regions(regions)
    write_json(stage / 'tiers.json', {'schema': 1, 'elements': all_elements})
    write_json(stage / 'scene.json', {'schema': 1, 'version': DEFAULT_VERSION, 'mode': 'beyond',
                                      'models': 'tiers.json', 'objects': objects, 'regions': regions})
    write_json(stage / 'game.json', {'schema': 'miliastra-game/v1', 'name': '远近景', 'scene': 'scene.json'})


def distant_model(path, out, budget, keep=(), max_loss=None, distances=None):
    """Always emit a new model. Never edit the source or write over an existing directory."""
    from model_web import write_html
    from scene_authoring import _part_spec

    path = Path(path).resolve()
    if max_loss is not None and (type(max_loss) not in (int, float) or not 0 <= max_loss <= 100):
        raise ValueError('--max-loss 需要 0–100 的百分比')
    if path.suffix.lower() not in ('.json', '.gia') or path.stat().st_size > 32*1024*1024:
        raise ValueError('请提供不超过 32 MiB 的模型 JSON 或元件 GIA')
    raw = path.read_bytes()
    elements = decode(raw) if path.suffix.lower() == '.gia' else normalize(json.loads(raw.decode('utf-8-sig')))
    if any(e['host_solid'] != any(p['solid'] for p in e['parts']) for e in elements):
        raise ValueError('主体和零件的碰撞配置不同，不能自动重组')
    parts = [p for e in elements for p in e['parts']]
    chosen, report = _choose(parts, budget, keep)
    if max_loss is not None and report['quality']['worst_pct'] > max_loss:
        raise ValueError(f"最差视角丢失 {report['quality']['worst_pct']:.4f}%，请增加预算或指定保留件")
    selected = [parts[i] for i in chosen]
    spec = _elements('远景', [dict(_part_spec(p), solid=p['solid']) for p in selected])
    reduced = normalize(spec)
    gia = encode(reduced)
    check = decode(gia)
    recovered = [p for e in check for p in e['parts']]
    if comparable(check) != comparable(reduced) or any(
            a[key] != b[key] for a, b in zip(selected, recovered, strict=True)
            for key in ('name', 'template_id', 'position_m', 'rotation_deg', 'scale', 'colour', 'solid')):
        raise ValueError('远景回读不一致')
    with output_directory(out) as stage:
        (stage / 'model.gia').write_bytes(gia)
        write_json(stage / 'model.json', spec)
        report.update(source_parts=len(parts), parts=len(chosen), elements=len(reduced), gia_bytes=len(gia))
        write_json(stage / 'lod.json', report)
        extra = [parts[i-1] for i in report['removed']]
        if distances is not None:
            _tier_scene(stage, spec, extra, distances)
        write_html(recovered, stage / 'preview.html', title='远景', meta=[f'{len(chosen)} / {len(parts)} 件'])
        if extra:
            write_html(extra, stage / 'removed.html', title='移除的装饰件')
        return finish(stage, {str(path): sha(raw)}, kind='distant-element-gia', part_count=len(chosen),
                      quality=report['quality'], checks={'readback': 'passed', 'editor': 'not_checked',
                                                         'host': 'not_checked'})
