"""Recheck the bundled technical index against pinned, external knowledge snapshots."""
import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path, PurePosixPath
import re
from zipfile import ZipFile

from platform_profiles import CATALOGUE
from platform_version import DEFAULT_VERSION

MIRROR = 'https://github.com/1475505/Miliastra-knowledge'
COMMITS = {
    '7.1': 'c1e4a2c7227cfe2fa3fc617d20d269e216d886ef',
    '7.2': 'dd18f256cc7915c531ec80084f3b76df409fe2f2',
    '7.3': '56d264d3f60229379f0c9e29558a68f59d9b8822',
}


def snapshot(directory, version):
    """Read only guide and client entries. Do not extract or redistribute the originals."""
    path = directory / ('knowledge' + version.replace('.', '') + '.zip')
    return read_snapshot(path, COMMITS[version], version)


def read_snapshot(path, revision, version='candidate'):
    if not re.fullmatch('[0-9a-f]{40}', revision):
        raise ValueError('Expected a full knowledge mirror revision')
    prefix = f'Miliastra-knowledge-{revision}/'
    articles = {}
    remaining = 64 * 1024 * 1024
    with ZipFile(path) as archive:
        for entry in archive.infolist():
            if not entry.filename.startswith(prefix):
                continue
            name = PurePosixPath(entry.filename[len(prefix):])
            if name.parent.as_posix() not in ('client', 'official/guide') or name.suffix != '.md':
                continue
            if name.name == 'category.md':
                continue
            key, sep, _ = name.stem.partition('_')
            if not sep or not re.fullmatch('[a-zA-Z0-9_-]+', key):
                raise ValueError('Invalid article path in mirror')
            remaining -= entry.file_size
            if remaining < 0 or entry.file_size > 8 * 1024 * 1024:
                raise ValueError('Mirror exceeds review size limit')
            if key == 'mh47p30a87qo':  # Separate client walkthrough
                continue
            # 7.1 also archived an older title under the same ID. The catalogue
            # uses 语音和文字聊天 and the 7.3 comparison starts with its 7.2 record.
            if version == '7.1' and name.name == 'mhaneb9qnvay_文字聊天.md':
                continue
            text = archive.read(entry).decode('utf-8-sig').replace('\r\n', '\n').strip() + '\n'
            if not text.startswith('---\n') or key in articles:
                raise ValueError(f'{version} malformed or duplicate entry {key}')
            header, body = text[4:].split('\n---\n', 1)
            fields = dict(line.split(': ', 1) for line in header.splitlines() if ': ' in line)
            if fields.get('id') != key or fields.get('url') != f'https://act.mihoyo.com/ys/ugc/tutorial/detail/{key}':
                raise ValueError(f'{version} article identity mismatch {key}')
            articles[key] = {
                'path': name.as_posix(), 'title': fields['title'], 'url': fields['url'],
                'sha256': hashlib.sha256(text.encode()).hexdigest(),
                'body': body.strip(), 'original': text,
            }
    if not articles:
        raise ValueError('Empty guide or unrecognised mirror layout')
    return articles


def compare_body(old, new):
    if old == new:
        return 'same_body'

    def without_media(text):
        return re.sub(r'!\[[^\]]*\]\([^)]+\)|\s+', '', text)

    return 'media_or_spacing' if without_media(old) == without_media(new) else 'text_changed'


def metadata(row, snapshots):
    key = row['id']
    article = snapshots[DEFAULT_VERSION][key]
    if row['official_url'] != article['url'] or row['title'] != article['title']:
        raise ValueError(f'Current title or URL mismatch {key}')
    # The old packaged 7.1 files have different serialization. Compare the two
    # mirror bodies by official ID, never equate their digests with those files.
    previous = next((v for v in ('7.2', '7.1') if v in row['versions']), None)
    review = {'status': 'added'}
    if previous:
        baseline = snapshots[previous][key]
        review = {
            'status': compare_body(baseline['body'], article['body']),
            'baseline_version': previous,
            'baseline_mirror_sha256': baseline['sha256'],
        }
    commit = COMMITS[DEFAULT_VERSION]
    return {
        'source_kind': 'official_mirror_record',
        'mirror_url': f"{MIRROR}/blob/{commit}/{article['path']}",
        'commit': commit,
        'source_path': f"references/platform/{DEFAULT_VERSION}/{PurePosixPath(article['path']).name}",
        'source_sha256': article['sha256'],
        'review': review,
    }


def verify_profile(originals):
    """Check inherited numeric limits against the current guide, not the old defaults."""
    from platform_profiles import MOVERS, profile

    classic = profile(DEFAULT_VERSION, 'classic')['limits']
    beyond = profile(DEFAULT_VERSION, 'beyond')['limits']
    table = originals['mh74ae9fsg8i']
    for key, label in {
        'timers_per_entity': '单个实体定时器最大数量',
        'timer_sequence': '单个定时器序列最大数量',
        'creature_skills': '造物技能数量上限',
        'combat_filter_templates': '战斗文字提示过滤器模板数量上限',
        'combat_filters_per_template': '战斗文字提示过滤器模板内过滤器数量上限',
    }.items():
        rows = [s.split('|') for s in table.splitlines() if label in s]
        if len(rows) != 1 or int(rows[0][2]) != classic[key] or classic[key] != beyond[key]:
            raise ValueError(f'Unconfirmed limit: {key}')
    if f"最小间隔为{classic['timer_interval_seconds']}秒" not in originals['mhufb90zbnts']:
        raise ValueError('Timer interval differs')
    if classic['classic_photo_buttons'] != 2 or '经典模式仅两个自定义按钮' not in originals['mhtpwgitsigc']:
        raise ValueError('Photo button limit differs')
    for key, label in (('level_players', '超限模式可进关人数上限从8调整到'), ('level_factions', '阵营可添加数量提升至'),
                       ('level_spawn_points', '出生点可添加数量提升至'), ('level_revive_points', '复苏点可添加数量提升至')):
        if label + str(beyond[key]) not in originals['mhn9vpia00qc']:
            raise ValueError(f'Level capacity differs: {key}')

    names = ('匀速直线', '匀速旋转', '朝向目标旋转', '路径运动', '定点运动', '关卡路径运动')
    text = originals['mhnmcmipncrg'].replace(' ', '').replace('*', '')
    if '||' + '|'.join(names) + '|' not in text:
        raise ValueError('Mover matrix order changed')
    for name, a in zip(names, MOVERS, strict=True):
        expected = ['可叠加' if 'linear' in (a, b) or {a, b} == {'path', 'point'} else '不可叠加'
                    for b in MOVERS]
        if '|' + name + '|' + '|'.join(expected) + '|' not in text:
            raise ValueError(f'Mover compatibility changed: {name}')
    return {'limits': 11, 'mover_pairs': len(MOVERS) ** 2}


def verify(index, directory):
    from check_contract_sources import verify_contracts
    from check_resource_sources import verify_resources

    snapshots = {v: snapshot(directory, v) for v in COMMITS}
    current = snapshots[DEFAULT_VERSION]
    if current.keys() != index['documents'].keys():
        raise ValueError('Snapshot coverage changed. Review added and missing articles.')
    counts = Counter()
    originals = {}
    for key, row in index['documents'].items():
        source = row['versions'][DEFAULT_VERSION]
        expected = metadata(row, snapshots)
        if row['id'] != key or any(source.get(k) != v for k, v in expected.items()):
            raise ValueError(f'Recheck source and notes for {key}')
        if not source.get('notes') or not all(note.strip() for note in source['notes']):
            raise ValueError(f'Missing summary for {key}')
        counts[source['review']['status']] += 1
        originals[key] = current[key]['original']
    return {'documents': len(current), 'comparison': dict(counts), 'profile': verify_profile(originals),
            'contracts': verify_contracts(index, originals), 'resources': verify_resources(index, originals)}


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--archives', type=Path, required=True, help='Directory with knowledge71/72/73.zip')
    print(json.dumps(verify(json.loads(CATALOGUE.read_bytes()), parser.parse_args().archives), ensure_ascii=False))
