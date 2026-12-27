"""Generate marketplace entries, the DeepSeek Harness Bundle, and Skill discovery files."""

import argparse
import json
import re

from check_repository import REPO, ROOT, SEMVER
from package_release import distribution_exclusions

DSH_PACKAGE = 'dsh-miliastra-wonderland'
# Only the oldest DSH that loads this bundle. No upper bound: DSH refuses any version outside
# the range, so a ceiling blocks new DSH releases that still work. CI runs the bundle in DSH
# latest and next instead, which shows a real break before users meet it.
DSH_ENGINE = '>=0.2.2-rc.5'
DSH_ICON = 'assets/icon.png'
DSH_KEYWORDS = [
    'miliastra-wonderland', '千星奇域', '原神', 'genshin-impact', 'genshin-ugc', 'dsh', 'dsh-plugin',
    'deepseek-harness', 'mcp', 'lua', 'node-graph', 'gil', 'gia', 'ai-assisted-development',
]
DSH_DETAILS = {lang: f'docs/dsh/overview.{lang}.md' for lang in ('en', 'zh')}
GITHUB = f'https://github.com/{REPO}'
# Claude Code, Codex and Copilot CLI all read this marketplace file.
MARKETPLACE = '.claude-plugin/marketplace.json'
ZH_TITLE = '千星奇域开发插件'
# MiniMax Code reads its manifest from .minimax-plugin/ and MCP servers from *.mcp.json files.
MINIMAX = '.minimax-plugin/plugin.json'
MINIMAX_MCP = 'minimax.mcp.json'
MINIMAX_CATEGORY = 'Studio'
MCP_DESCRIPTION = '千星奇域关卡的制作、检查和试玩工具'


def read_json(root, relative):
    return json.loads((root / relative).read_text(encoding='utf-8-sig'))


def json_text(data):
    return json.dumps(data, ensure_ascii=False, indent=2) + '\n'


def marketplace_files(root):
    core = read_json(root, 'plugin.json')
    version, identity = core['version'], core['name']
    if not re.fullmatch(SEMVER, version):
        raise ValueError('Invalid public plugin version')
    display_name = core['extensions']['com.openai']['interface']['displayName']
    claude = read_json(root, '.claude-plugin/plugin.json')
    if 'displayName' in claude:
        raise ValueError('Claude Code 2.1.62 does not accept displayName in its plugin manifest')
    description = claude['description']
    english_description = "Describe a game for Genshin Impact’s Miliastra Wonderland. Have AI build and test a prototype, then revise it while keeping your original."
    excluded_prefixes, excluded_files = distribution_exclusions(root, required=True)
    for path in excluded_prefixes + excluded_files:
        if path.startswith(('!', '#')) or any(char in path for char in '*?[]{}()'):
            raise ValueError(f'Cordis distribution exclusions must use literal paths: {path!r}')
    exclusions = [f'!{prefix}**' for prefix in excluded_prefixes]
    exclusions.extend(f'!{path}' for path in excluded_files)
    bundle = {
        'name': DSH_PACKAGE,
        'version': version,
        'description': english_description,
        'keywords': DSH_KEYWORDS,
        'icon': './' + DSH_ICON,
        'license': core['license'],
        'repository': {'type': 'git', 'url': f'git+{GITHUB}.git'},
        'publishConfig': {'access': 'public'},
        'engines': {'dsh': DSH_ENGINE},
        'files': [
            'cordis.patch.yml', 'plugin.json', 'locale/', 'assets/', 'docs/', 'references/',
            'skills/', 'scripts/', 'samples/', 'vendor/', 'pyproject.toml', 'uv.lock',
            'LICENSE', 'THIRD_PARTY_NOTICES.md', 'PUBLIC_SOURCES.json', 'VISION.md',
            'public-files.txt', 'distribution.json',
        ] + exclusions,
        'dsh': {'bundle': {'patch': './cordis.patch.yml'}},
        'exports': {'./locale/*.json': './locale/*.json', './package.json': './package.json'},
    }
    catalog = {
        'name': identity,
        'owner': core['author'],
        'metadata': {'description': description},
        'plugins': [{'name': identity, 'source': './', 'description': description,
                     'category': 'productivity', 'tags': claude.get('keywords', [])}],
    }
    skill_files = {}
    minimax_files = {}
    if (root / 'scripts/capability_index.py').is_file():
        from capability_index import DOMAINS, SKILL_DESCRIPTIONS, SKILL_RULES

        if set(DOMAINS.values()) != SKILL_DESCRIPTIONS.keys():
            raise ValueError('Skill discovery metadata must cover exactly the registered domains')
        if not SKILL_RULES.keys() <= SKILL_DESCRIPTIONS.keys():
            raise ValueError('Skill rules must belong to a registered Skill')

        def skill_text(name, summary):
            text = f'---\nname: {name}\ndescription: {json.dumps(summary, ensure_ascii=False)}\n---\n'
            rules = SKILL_RULES.get(name, ())
            if rules:
                text += '\n' + ''.join(f'- {rule}\n' for rule in rules)
            return text

        skill_files = {
            f'skills/{name}/SKILL.md': skill_text(name, summary)
            for name, summary in SKILL_DESCRIPTIONS.items()
        }
        minimax_files = minimax_plugin(root, core, ZH_TITLE, sorted(skill_files))
    return {MARKETPLACE: json_text(catalog), 'package.json': json_text(bundle),
            'locale/en.json': json_text({'meta': {
                'title': display_name, 'description': english_description, 'detail': DSH_DETAILS['en'],
            }}),
            'locale/zh.json': json_text({'meta': {
                'title': ZH_TITLE,
                'description': description,
                'detail': DSH_DETAILS['zh'],
            }}), **skill_files, **minimax_files}


def minimax_plugin(root, core, title, skills):
    """MiniMax Code takes the same server as mcp.json, started from the package root."""
    server, = read_json(root, 'mcp.json')['mcpServers'].values()
    launcher, = server['args']
    timeout = re.search(r'toolCallTimeoutMs: (\d+)', (root / 'cordis.patch.yml').read_text(encoding='utf-8'))
    manifest = {
        'schemaVersion': 1,
        'name': core['name'],
        'displayName': title,
        'version': core['version'],
        'description': core['description'],
        'author': core['author']['name'],
        'icon': DSH_ICON,
        'category': MINIMAX_CATEGORY,
        'exampleQueries': core['extensions']['com.openai']['interface']['defaultPrompt'],
        'apps': [],
        'mcpServers': [MINIMAX_MCP],
        'skills': skills,
    }
    mcp = {'schemaVersion': 1, 'mcpServers': {core['name']: {
        'type': 'stdio', 'command': server['command'],
        'args': [launcher.removeprefix('${PLUGIN_ROOT}/')],
        'description': MCP_DESCRIPTION, 'timeout': int(timeout[1]),
    }}}
    return {MINIMAX: json_text(manifest), MINIMAX_MCP: json_text(mcp)}


# MiniMax Code refuses a package (the ZIP, or the GitHub directory) that breaks these limits.
MINIMAX_LIMITS = {'files': 1024, 'entries': 2048, 'file_bytes': 16 << 20, 'total_bytes': 64 << 20,
                  'path_bytes': 512, 'segment_bytes': 128, 'depth': 16}
MINIMAX_NAME = re.compile(r'[A-Za-z0-9._-]+')
NATIVE_SUFFIXES = ('.exe', '.dll', '.node', '.so', '.dylib', '.pyd')
# Windows PowerShell 5.1 reads Chinese text correctly only from UTF-8 with a BOM.
BOM_ALLOWED = ('.ps1',)


def minimax_errors(root, names):
    """Check the files of the package against MiniMax Code's submission rules."""
    limits, errors, total = MINIMAX_LIMITS, [], 0
    folders = {'/'.join(name.split('/')[:i]) for name in names for i in range(1, name.count('/') + 1)}
    if len(names) > limits['files'] or len(names) + len(folders) > limits['entries']:
        errors.append(f'{len(names)} files and {len(folders)} folders exceed the MiniMax limits')
    for name in sorted(names):
        parts, path = name.split('/'), root / name
        if (len(name.encode()) > limits['path_bytes'] or len(parts) > limits['depth']
                or any(len(part.encode()) > limits['segment_bytes'] or not MINIMAX_NAME.fullmatch(part)
                       for part in parts)):
            errors.append(f'{name}: MiniMax accepts only short ASCII names of letters, digits and ._-')
            continue
        if path.is_symlink():
            errors.append(f'{name}: MiniMax refuses symlinks')
            continue
        data = path.read_bytes()
        total += len(data)
        if len(data) > limits['file_bytes']:
            errors.append(f'{name}: larger than the MiniMax per-file limit')
        if name.endswith(NATIVE_SUFFIXES):
            errors.append(f'{name}: MiniMax refuses native binaries')
        if data.startswith(b'\xef\xbb\xbf') and not name.endswith(BOM_ALLOWED):
            errors.append(f'{name}: MiniMax wants UTF-8 text without a BOM')
        if name.endswith('.json'):
            def unique(pairs):
                keys = [key for key, _ in pairs]
                if len(keys) != len(set(keys)):
                    raise ValueError('duplicate keys')
                return dict(pairs)
            try:
                value = json.loads(data.decode('utf-8-sig'), object_pairs_hook=unique)
            except ValueError as error:
                errors.append(f'{name}: {error}')
                continue
            if not isinstance(value, dict):
                errors.append(f'{name}: MiniMax accepts only JSON objects')
            elif name == 'package.json' and {'preinstall', 'install', 'postinstall'} & value.get('scripts', {}).keys():
                errors.append('package.json: MiniMax refuses install scripts')
    if total > limits['total_bytes']:
        errors.append('The package is larger than the MiniMax total size limit')
    if MINIMAX in names:
        manifest = read_json(root, MINIMAX)
        listed = set(manifest['mcpServers']) | set(manifest['skills']) | set(manifest['apps'])
        present = {name for name in names if name.startswith('skills/') and name.endswith('/SKILL.md')
                   or name.endswith('.mcp.json') and not name.startswith('.')}
        errors.extend(f'{MINIMAX}: lists missing {name}' for name in sorted(listed - set(names)))
        errors.extend(f'{name}: not listed in {MINIMAX}' for name in sorted(present - listed))
    return errors


def check_marketplace(root):
    errors = []
    for relative, expected in marketplace_files(root).items():
        path = root / relative
        if not path.is_file() or path.read_text(encoding='utf-8-sig') != expected:
            errors.append(f'{relative}: regenerate with scripts/marketplace_release.py')
    for relative in (
        'cordis.patch.yml', 'scripts/dsh-paths.mjs', 'scripts/dsh-runtime-check.mjs',
        'scripts/mcp_launcher.cjs',
    ):
        if not (root / relative).is_file():
            errors.append(f'{relative}: missing plugin entry')
    for relative in (DSH_ICON, *DSH_DETAILS.values()):
        if not (root / relative).is_file():
            errors.append(f'{relative}: missing DeepSeek Harness display resource')
    policy = root / 'public-files.txt'
    if policy.is_file():
        # MiniMax takes the repository root as the plugin, so every public file is in the package.
        from check_public_scope import read_policy

        names = {name for name in read_policy(policy.read_bytes()) if (root / name).is_file()}
        errors.extend(minimax_errors(root, names))
    return errors


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.parse_args()
    try:
        for relative, contents in marketplace_files(ROOT).items():
            target = ROOT / relative
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(contents, encoding='utf-8', newline='\n')
    except (OSError, ValueError, KeyError) as error:
        parser.exit(1, f'Marketplace preparation failed: {error}\n')


if __name__ == '__main__':
    main()
