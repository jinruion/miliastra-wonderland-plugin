"""Reconcile metadata only. No media retrieval, native write approval or runtime claims."""
import argparse
from collections import Counter
import json
from pathlib import Path

from authoring_io import read_json, sha


REVIEW = Path(__file__).with_name('media-review.json')
REVIEW_SHA256 = '62d23f3fc8f0b219ffca0c21d314aec6af85aa3155cc0dadea9f12d5993f06f1'
BASE = 'https://oss.xiaomol444.xyz/ugc-tool-data/'
SOURCES = {
    'images.json': BASE + 'Public/CustomUIImage/data.json',
    'image-sizes.json': 'https://oss.070077.xyz/images/data.json',
    'effects.json': BASE + 'EffectPlayer/data.json',
    'ui-effects.json': BASE + 'Public/UIVfx/data.json',
    'ui-labels.json': BASE + 'Public/UIVfx/i18n/zh-cn.json',
}
SCREEN_WITNESS = {
    'source_version': '7.3', 'scope': 'third_party_windows_visibility_observation',
    'url': ('https://github.com/duduk233/miliastra-beyond-simulator/blob/'
            'eb1cf19bbcaaae6a20fafa8bb6e274f9c3a9a5d8/studio/docs/ui-vfx-playback.md'),
    'blob_sha': '5422f23275d5fda36377b79b9996dbd60e0cfc23',
}
# Local search labels for additional category IDs. No per-image descriptions are inferred.
GROUPS = {3: '单色功能图标', 9: '道具', 12: '造物', 19: '手柄提示', 20: '人物'}


def _baseline():
    from resource_catalogue import MEDIA_OBSERVATIONS, RESOURCE_EVIDENCE
    return {file.name: sha(file.read_bytes()) for file in (MEDIA_OBSERVATIONS, RESOURCE_EVIDENCE)}


def _images(source, sizes, previous):
    if source['latestGiVersion'] != 'v7.3' or sizes['latestGiVersion'] != 'v7.3':
        raise ValueError('Expected the 7.3 image catalogue')
    if source['category'] != sizes['category'] or source['imageData'].keys() != sizes['imageData'].keys():
        raise ValueError('Image catalogue ID or category mismatch')
    groups = {}
    for key, item in source['category'].items():
        for ident in item['images']:
            if str(item['id']) != key or ident in groups:
                raise ValueError('Ambiguous image category')
            groups[ident] = item['id']
    if set(map(str, groups)) != source['imageData'].keys():
        raise ValueError('Unclassified image ID')
    # Store only contiguous runs of identical numeric facts. Never infer missing IDs within a category.
    spans, versions = [], Counter()
    for ident, group in sorted(groups.items()):
        a, b = (table['imageData'][str(ident)] for table in (source, sizes))
        if a['id'] != ident or b['id'] != ident or a['giVersion'] != b['giVersion']:
            raise ValueError(f'Mismatched image identity {ident}')
        tag = a['giVersion'].removeprefix('v')
        width, height = b['width'], b['height']
        if any(type(d) is not int or d <= 0 for d in (width, height)):
            raise ValueError(f'Invalid image dimensions {ident}')
        facts = [group, tag, width, height]
        if spans and spans[-1][1] == ident-1 and spans[-1][2:] == facts:
            spans[-1][1] = ident
        else:
            spans.append([ident, ident, *facts])
        versions[tag] += 1
    return {'source_version': '7.3', 'ids': len(groups), 'previous': len(previous),
            'matched': len(groups.keys() & previous), 'added': len(groups.keys()-previous),
            'missing': sorted(previous-groups.keys()), 'gi_version_tags': dict(versions)}, spans


def _effects(source, previous):
    # The search service's release marker can be newer than its individual effect catalogue.
    if source['latestGiVersion'] != '7.2':
        raise ValueError('Reassess the scene effect catalogue version')
    table = source['effectData']
    if any(row['id'] != key for key, row in table.items()):
        raise ValueError('Mismatched scene effect identity')
    same, prefix, changed, missing = 0, [], [], []
    for ident, name, kind, *fields in previous:
        row = table.get(str(ident))
        if not row:
            missing.append(ident)
            continue
        loop = kind == '循环特效'
        if row['isLoop'] is not loop or not loop and row['duration'] != fields[0]:
            changed.append(ident)
        elif row['sourceTitle'] == name:
            same += 1
        elif len(fields) == 3 and fields[1] and name.endswith('…') and row['sourceTitle'].startswith(name[:-1]):
            prefix.append(ident)
        else:
            changed.append(ident)
    return {'source_version': '7.2', 'ids': len(table), 'previous': len(previous), 'matched': same,
            'truncated_prefix': sorted(prefix), 'changed': sorted(changed), 'missing': sorted(missing),
            'outside_baseline': len(table)-len(previous)+len(missing)}


def _ui_effects(source, labels, previous):
    table = {int(row['id']): row for row in source['data']}
    if len(table) != len(source['data']):
        raise ValueError('Duplicate UI effect ID')
    changed, missing = [], []
    for ident, scope, name, width, height, loop, _ in previous:
        row = table.get(ident)
        if not row:
            missing.append(ident)
        elif (row['scope'], labels[row['nameI18nKey']], row['width'], row['height'], row['isLoop']) != (
                scope, name, width, height, loop):
            changed.append(ident)
    return {'source_version': None, 'ids': len(table), 'previous': len(previous),
            'matched': len(previous)-len(changed)-len(missing), 'changed': sorted(changed),
            'missing': sorted(missing), 'gi_version_tags': dict(Counter(r['giVersion'] for r in table.values()))}


def compare(directory):
    """Reproduce the review from public JSON files supplied locally, never their referenced assets."""
    from resource_catalogue import MEDIA_OBSERVATIONS, RESOURCE_EVIDENCE
    files, sources = {}, {}
    for name, url in SOURCES.items():
        raw = (Path(directory) / name).read_bytes()
        files[name], sources[name] = json.loads(raw), {'url': url, 'sha256': sha(raw)}
    old = read_json(RESOURCE_EVIDENCE)
    previous = [row for batch in read_json(MEDIA_OBSERVATIONS)['batches']
                if batch['type'] == 'effect' for row in batch['rows']]
    image, spans = _images(files['images.json'], files['image-sizes.json'], {r[0] for r in old['image']['rows']})
    effect = _effects(files['effects.json'], previous)
    ui = _ui_effects(files['ui-effects.json'], files['ui-labels.json'], old['ui_effect']['rows'])
    return {'schema': 1, 'sources': sources, 'baseline_sha256': _baseline(),
            'summary': {'image': image, 'effect': effect, 'ui_effect': ui}, 'image_spans': spans}


def pinned(inputs=None):
    raw = REVIEW.read_bytes()
    data = json.loads(raw)
    if sha(raw) != REVIEW_SHA256 or data['baseline_sha256'] != _baseline():
        raise ValueError('Recheck the media comparison against the bundled indexes')
    if inputs is not None:
        inputs[str(REVIEW)] = REVIEW_SHA256
    return data


def summary():
    return {**pinned()['summary'], 'ui_effect_observed_ids_73': [10002015], 'host': 'not_checked'}


def enrich(rows, kind, inputs):
    """Keep project overrides, historical descriptions and component icons independent of this review."""
    data = pinned(inputs)
    sources = data['sources']
    selected = {(r['type'], r['id']): r for r in rows}
    if kind in (None, 'image'):
        for start, end, group, tag, width, height in data['image_spans']:
            evidence = {**sources['images.json'], 'source_version': '7.3', 'scope': 'static_reference_id',
                        'gi_version_tag': tag, 'category_id': group}
            for ident in range(start, end+1):
                row = selected.get(('image', ident))
                if row is None:
                    category = GROUPS[group]
                    row = {'type': 'image', 'id': ident, 'name': f'{category} · {ident}', 'category': category,
                           'name_basis': 'generated_category_label', 'requested_version': '7.3', 'version': '7.3',
                           'source_version': '7.3', 'applicability': 'id_for_requested_version',
                           'evidence': 'third_party_id', 'native_write_evidence': 'none', 'mode': None,
                           'dependencies': None, 'host': 'not_checked', 'source': evidence}
                    rows.append(row)
                elif row['evidence'] != 'third_party_index':
                    continue
                row.update(identity_evidence=evidence, dimensions=[width, height], dimensions_unit='px',
                           dimensions_source=sources['image-sizes.json'])
    if kind in (None, 'effect'):
        diff = data['summary']['effect']
        for (typ, ident), row in selected.items():
            if typ != 'effect' or row['evidence'] != 'third_party_editor_observation':
                continue
            match = next((k for k in ('truncated_prefix', 'missing', 'changed') if ident in diff[k]), 'exact')
            row['catalogue_comparison'] = {**sources['effects.json'], 'source_version': '7.2', 'match': match}
    if kind in (None, 'ui_effect'):
        for (typ, ident), row in selected.items():
            if typ != 'ui_effect':
                continue
            row['catalogue_comparison'] = {**sources['ui-effects.json'], 'source_version': None,
                                           'labels': sources['ui-labels.json'], 'gi_version_tag': '6.5',
                                           'match': 'scope_name_size_loop'}
            if ident == 10002015 and row['scope'] == 'screen':
                row['identity_evidence'] = SCREEN_WITNESS.copy()


def main(argv=None):
    parser = argparse.ArgumentParser(description='离线核对静态图片、场景特效和界面动效目录')
    options = parser.add_mutually_exclusive_group()
    options.add_argument('--sources', action='store_true', help='列出所需 JSON、来源和摘要')
    options.add_argument('--verify', type=Path, help='使用指定目录里的 JSON 重算逐项比对')
    args = parser.parse_args(argv)
    if args.sources:
        result = pinned()['sources']
    elif args.verify:
        baseline, current = pinned(), compare(args.verify)
        changed = [k for k in SOURCES if baseline['sources'][k] != current['sources'][k]]
        result = {'matches': baseline == current, 'changed_files': changed, 'comparison': current['summary']}
    else:
        result = summary()
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return int(result.get('matches') is False)


if __name__ == '__main__':
    raise SystemExit(main())
