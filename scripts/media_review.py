"""Reconcile metadata only. No media retrieval, native write approval or runtime claims."""
import argparse
from collections import Counter
import json
from pathlib import Path

from authoring_io import read_json, sha


REVIEW = Path(__file__).with_name('media-review.json')
REVIEW_SHA256 = '294ca1f0aaa6ee314c533099774c04ae44559af832fe65c1281f8b6d075bf970'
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
    if source['latestGiVersion'] not in ('7.2', '7.3'):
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
    return {'source_version': source['latestGiVersion'], 'ids': len(table), 'previous': len(previous), 'matched': same,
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
    return {'source_version': source.get('latestGiVersion'), 'ids': len(table), 'previous': len(previous),
            'matched': len(previous)-len(changed)-len(missing), 'changed': sorted(changed),
            'missing': sorted(missing), 'gi_version_tags': dict(Counter(r['giVersion'] for r in table.values()))}


def effect_index(scene, ui, labels):
    """Keep numeric observations and short search facets, never media URLs or asset descriptions."""
    from math import isfinite

    def tags(row, known):
        values = row['tagList']
        if (not all(type(n) is int and str(n) in known for n in values)
                or len(values) != len(set(values))):
            raise ValueError('Unknown or duplicate effect tag')
        return sorted(values)

    scene_tags = scene['sourceTagData']
    ui_tags = {str(t['id']): labels[t['nameI18nKey']] for t in ui['tags']}
    if len(ui_tags) != len(ui['tags']) or not all(isinstance(v, str) and v.strip()
                                               for v in (*scene_tags.values(), *ui_tags.values())):
        raise ValueError('Invalid effect tags')
    rows = []
    for key, row in scene['effectData'].items():
        seconds = row['duration']
        if (str(int(key)) != key or int(key) <= 0 or type(row['isLoop']) is not bool
                or type(seconds) not in (int, float) or not isfinite(seconds)
                or (seconds != -1 if row['isLoop'] else seconds < 0)):
            raise ValueError('Inconsistent effect duration or ID')
        rows.append([int(key), row['giVersion'], None if row['isLoop'] else seconds, tags(row, scene_tags)])
    controls = [[int(row['id']), row['giVersion'], row['scope'], tags(row, ui_tags)] for row in ui['data']]
    if any(row[2] not in ('screen', 'ui') for row in controls):
        raise ValueError('Invalid UI effect scope')
    return {'effect': {'tags': scene_tags, 'rows': sorted(rows)},
            'ui_effect': {'tags': ui_tags, 'rows': sorted(controls)}}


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
    return {'schema': 2, 'sources': sources, 'baseline_sha256': _baseline(),
            'facets': effect_index(files['effects.json'], files['ui-effects.json'], files['ui-labels.json']),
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
    data = pinned()
    scene = {row[0] for row in data['facets']['effect']['rows']}
    ui = data['facets']['ui_effect']['rows']
    return {**data['summary'], 'ui_effect_observed_ids_73': [10002015],
            'ui_effect_pending_ids_73': [r[0] for r in ui if r[0] != 10002015],
            'ui_scopes': dict(Counter(r[2] for r in ui)),
            'overlapping_effect_ids': len(scene.intersection(r[0] for r in ui)),
            'host': 'not_checked'}


def changes(baseline, current):
    """A version bump in one domain is not evidence for the other."""
    result = {}
    for kind in ('effect', 'ui_effect'):
        before, after = (doc['facets'][kind] for doc in (baseline, current))
        old, new = ({row[0]: row[1:] for row in table['rows']} for table in (before, after))
        # Historical labels and UI dimensions are in the baseline comparison,
        # independent of the searchable tag, scope and duration fields.
        revised = set()
        for key in ('changed', 'truncated_prefix'):
            revised.update(set(baseline['summary'][kind].get(key, ())) ^
                           set(current['summary'][kind].get(key, ())))
        result[kind] = {
            'source_version': current['summary'][kind]['source_version'],
            'added': sorted(new.keys() - old.keys()), 'removed': sorted(old.keys() - new.keys()),
            'changed': sorted(i for i in old.keys() & new.keys() if old[i] != new[i] or i in revised),
            'tags_changed': before['tags'] != after['tags'],
        }
    return result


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
        index = data['facets']['effect']
        source = {**sources['effects.json'], 'source_version': diff['source_version']}
        for ident, tag, seconds, tags in index['rows']:
            row = selected.get(('effect', ident))
            terms = [index['tags'][str(t)] for t in tags]
            if row is None:
                category = '循环特效' if seconds is None else '限时特效'
                row = {'type': 'effect', 'id': ident, 'name': f'{category} · {ident}', 'category': category,
                       'name_basis': 'generated_category_label', 'requested_version': '7.3',
                       'version': source['source_version'], 'source_version': source['source_version'],
                       'applicability': 'historical_candidate', 'evidence': 'third_party_index',
                       'native_write_evidence': 'none', 'mode': None, 'dependencies': None, 'dimensions': None,
                       'host': 'not_checked', 'source': source, 'reported_duration_s': seconds,
                       'loop': seconds is None}
                rows.append(row)
                match = 'catalogue_only'
            elif row['evidence'] == 'third_party_editor_observation':
                match = next((k for k in ('truncated_prefix', 'changed') if ident in diff[k]), 'exact')
            else:
                continue
            row.update(keywords=terms, catalogue_comparison={**source, 'match': match, 'gi_version_tag': tag})
        for ident in diff['missing']:
            row = selected.get(('effect', ident))
            if row and row['evidence'] == 'third_party_editor_observation':
                row['catalogue_comparison'] = {**source, 'match': 'missing'}
    if kind in (None, 'ui_effect'):
        index = data['facets']['ui_effect']
        for ident, tag, scope, tags in index['rows']:
            row = selected.get(('ui_effect', ident))
            if row is None or row['evidence'] != 'third_party_index' or row['scope'] != scope:
                continue
            row['keywords'] = [index['tags'][str(t)] for t in tags]
            row['catalogue_comparison'] = {**sources['ui-effects.json'], 'source_version': None,
                                           'labels': sources['ui-labels.json'], 'gi_version_tag': tag,
                                           'match': 'scope_name_size_loop'}
            if ident == 10002015 and scope == 'screen':
                row['identity_evidence'] = SCREEN_WITNESS.copy()


def animation_references(records, client):
    """Read animation slots only. The same number may also describe a scene effect."""
    from level_inventory import fields, unique
    from miliastra.client.ui_tree import details

    slots = ((86, 501, 'ui'), (87, 501, 'screen')) if client else ((32, 502, 'ui'), (49, 501, 'screen'))
    references = []
    for guid, obj in records:
        components = details(obj)
        for tag, key, scope in slots:
            if tag in components:
                ident = unique(fields(components[tag]), key, 0)
                if ident:
                    references.append((guid, scope, ident))
    if not references:
        return []
    known = {i: scope for i, _, scope, _ in pinned()['facets']['ui_effect']['rows']}
    return [{'control_guid': guid, 'id': ident, 'scope': scope,
             'catalogue': ('unlisted' if ident not in known else
                           'matching_scope' if known[ident] == scope else 'scope_mismatch'),
             'observed_73': ident == 10002015 and scope == 'screen', 'host': 'not_checked'}
            for guid, scope, ident in references]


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
        result = {'matches': baseline == current, 'changed_files': changed,
                  'effect_changes': changes(baseline, current), 'comparison': current['summary']}
    else:
        result = summary()
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return int(result.get('matches') is False)


if __name__ == '__main__':
    raise SystemExit(main())
