"""Stable technical ownership of tasks, workflows and capabilities."""
DOMAINS = ('editor', 'graph', 'client', 'gil', 'assets')
DOMAIN_TOOLS={
    'editor':['docs','platform','project','resources','ids','ui','scene'],
    'graph':['nodes','graph','build'],'client':['client','simulate'],
    'gil':['native','level','inspect','verify'],'assets':['assets']}
CLIENT_ASSEMBLY_CLI = (
    'client assemble SPEC.json --out DIR',
    'client check DIR/client.lua --source-map DIR/source-map.json',
)
TASK_ENTRYPOINTS = {
    'game': {
        'domain': 'editor',
        'label': '制作一局、测试、续改或修复玩法',
        'steps': [
            '要整关可玩的游戏时，写一份游戏描述（场景、物件行为与规则、敌人、技能、商店、队伍、信号、界面）交给 produce，一次出 GIL',
            '只做屏幕上的玩法时游戏描述只写 ui；规则动作写不出的逻辑再手写节点和协议，挂进游戏描述',
            '用 produce 装配关卡，看结果里 trial 的自动试玩报告，先改掉错误和走不到的结局，再试玩交付关卡',
            '在隔离副本中修改 source/game.json，用 game update 写进关卡；接入已有 GIL 时先生成并审阅修改计划',
            '改进已有关卡时，先把它读回成游戏描述，改完再写回',
        ],
        'cli': ['produce GAME_DESCRIPTION.json --out NEW_DIR', 'game read LEVEL.gil [--asset ASSET.gia] --out NEW_DIR', 'game export LEVEL.gil --element NAME --out ASSET.gia',
                'game update GAME_DESCRIPTION.json --from READ_OR_BUILD_DIR [--review EXPORT.json] --out NEW_DIR',
                'game play LEVEL.gil --out REPORT.json', 'game play BUILD_DIR --open',
                'project components', 'ids plan INPUT SPEC.json --out DIR', 'produce JOB.json --out DIR'],
        'mcp': ['test_creation', 'create_game', 'produce', 'native_plan', 'native_apply', 'simulate', 'verify'],
    },
    'editor': {
        'domain': 'editor',
        'label': '定位作品里的目标和限制',
        'steps': ['核对本次作品和版本', '按行为、位置与引用确认目标。需要时再查平台约束'],
        'cli': [
            'project search INPUT QUERY',
            'docs search QUERY [--version VERSION]',
            'platform profile --mode MODE [--version VERSION]',
        ],
        'mcp': ['project_inspect', 'docs_search'],
    },
    'nodes': {
        'domain': 'graph',
        'label': '制作、检查与接入关卡规则',
        'steps': [
            '查询时返回作用域、签名与端口依据',
            '需制作图时检查源码并编译 GIA',
            '需装入已有工程时再审阅挂载',
        ],
        'cli': [
            'nodes QUERY',
            'graph check SOURCE.py',
            'build SOURCE.py --out DIR',
            'build GRAPHS.json --out DIR',
        ],
        'mcp': ['nodes_lookup', 'graph_check', 'graph_build'],
    },
    'lua': {
        'domain': 'client',
        'label': '定位并复检界面脚本故障',
        'steps': [
            '查询正式 API 或检查选定的脚本',
            '根据源码行和诊断修改后复检',
            '需要观察实际交互时运行软件预览',
        ],
        'cli': [
            'knowledge api SYMBOL',
            'knowledge api PREFIX --complete',
            'client check INPUT --check-api',
            'client check INPUT --check-types',
            *CLIENT_ASSEMBLY_CLI,
        ],
        'mcp': ['api_lookup', 'client_check', 'simulate'],
    },
    'gil': {
        'domain': 'gil',
        'label': '检查、比较或审阅并另存关卡',
        'steps': [
            '读取对象、引用或两份文件的差异',
            '要修改时先审阅针对原文件的计划',
            '确认后另存并核对读回结果',
        ],
        'cli': [
            'project search INPUT QUERY',
            'native audit INPUT',
            'native plan INPUT --spec PATCH.json --out PLAN.json',
            'native apply INPUT --plan PLAN.json --out EDITED.gil',
            'native diff INPUT EDITED.gil',
            'native library LEVEL.gil',
            'native diff INPUT EDITED.gil --allow-fields N --reference REFERENCE.gil',
            'level scripts INPUT --out DIR',
            'level graphs INPUT',
        ],
        'mcp': [
            'project_inspect',
            'level_inspect',
            'native_audit',
            'native_diff',
            'native_plan',
            'native_apply',
        ],
    },
    'assets': {
        'domain': 'assets',
        'label': '按预算制作图标与素材',
        'steps': [
            '按显示尺寸和同屏额度比较候选',
            '生成选中的图元与可挂载脚本',
            '需要看成品时运行交付脚本并报告成本',
        ],
        'cli': [
            'assets preview INPUT --out DIR',
            'assets generate --from-preview REPORT.json --candidate NAME --out DIR',
            'assets fit SOURCE.png --spec SPEC.json --out DIR',
            'assets check INPUT',
            'assets diff BEFORE AFTER',
            'assets import-gia INPUT --spec SPEC.json --out DIR',
            'assets ui-gia PICTURE.png --shapes N --out DIR',
            'assets ui-check INPUT.gia --after CONVERTED.gia',
            'assets ui-convert INPUT.gia --to client-control --out DIR',
            'assets gallery --out DIR',
            'assets gia-mode INPUT.gia --to classic --out DIR',
        ],
        'mcp': ['resources_lookup', 'asset_preview', 'asset_generate', 'asset_fit'],
    },
    'animation': {
        'domain': 'client',
        'label': '制作图层动画并检查播放',
        'steps': [
            '确认活动图层与同屏预算',
            '用拟合生成挂载 Lua 或装配已有脚本',
            '在指定时刻观察动作和控件变化',
        ],
        'cli': [
            'assets fit LAYERS.json --spec FIT.json --out DIR --preview',
            *CLIENT_ASSEMBLY_CLI,
            'simulate preview SPEC.json --out DIR',
        ],
        'mcp': ['asset_fit', 'client_check', 'simulate'],
    },
    'scene': {
        'domain': 'editor',
        'label': '查物件、用白盒建模、搭布景，单独出 GIA 或直接写进完整关卡',
        'steps': ['查物件目录或从当前版本样本取模板', '用白盒零件建模、摆布景，看四视图草图',
                  '单独导出 GIA，或与关卡一起 produce 成一个 GIL'],
        'cli': [
            'resources search QUERY --type model [--version VERSION]',
            'scene catalogue SAMPLE --version VERSION --mode MODE --out MODELS.json',
            'scene model MODEL.json|BUILD.py --out DIR',
            'scene studio MODEL.json|MODEL.gia|LEVEL.gil --out DIR',
            'scene model MODEL.json --split --out DIR',
            'scene navigation LEVEL.gil --to X Y Z --out DIR',
            'scene fit MODEL.obj|MODEL.glb|VOXELS.json --out DIR',
            'scene lod MODEL.gia --budget N --out DIR',
            'scene regions SPEC.json --frames PLAYERS.json --out DIR',
            'scene unpack LEVEL.gil|MODEL.gia --out DIR',
            'scene preview INPUT --out DIR',
            'scene build SPEC.json --out DIR',
            'scene pixel-art IMAGE --blocks whitebox --out DIR',
        ],
        'mcp': ['resources_lookup', 'scene_catalogue', 'scene_preview', 'scene_build'],
    },
    'simulation': {
        'domain': 'client',
        'label': '自动试玩关卡、检查界面交互或联合场景',
        'steps': ['自动试玩检查关卡能否从头玩到尾', '用实际挂载和玩家身份联测，tap 从画面位置点击，expect 检查文字', '先修首处失败。区分交互试玩、关键画面回放与真实环境验证'],
        'cli': [
            'game play LEVEL.gil --out REPORT.json',
            'simulate check SOURCE.lua',
            'simulate preview SPEC.json --out DIR',
            'game play BUILD_DIR --open',
            'game feedback BUILD_DIR FEEDBACK.json --out DIR [--compare]',
            'simulate run SCENE.json',
            'simulate replay REPORT.json',
        ],
        'mcp': ['simulate', 'logs_diagnose'],
    },
    'experiment': {
        'domain': 'client',
        'label': '运行离线实验、比较两组结果',
        'steps': ['已有观察报告时直接配对比较', '尚无观测时先按相同种子、指标与策略运行'],
        'cli': [
            'experiment run SPEC.json --out DIR',
            'experiment compare BEFORE.json AFTER.json --out REPORT.json',
        ],
        'mcp': ['experiment_run', 'experiment_compare'],
    },
    'diagnosis': {
        'domain': 'editor',
        'label': '定位工程故障、分析已有日志',
        'steps': ['按现有日志或诊断配置选择入口', '将异常或证据缺口定位到具体文件和对象'],
        'cli': ['diagnose SPEC.json', 'logs diagnose SPEC.json'],
        'mcp': ['diagnose', 'logs_diagnose'],
    },
    'storage': {
        'domain': 'editor',
        'label': '保护老玩家进度，制作并验证存档',
        'steps': ['自行定位原版制作清单，核对实际存档布局', '在副本制作时传 storage.previous', '检查旧版进度、断线重试和异常记录。真实重进需另验'],
        'cli': [
            'storage inspect INPUT',
            'storage compare PREVIOUS CANDIDATE',
            'storage build SPEC.json --out DIR [--previous MANIFEST]',
            'produce JOB.json --out DIR',
        ],
        'mcp': ['project_inspect', 'native_diff', 'produce'],
    },
    'protocol': {
        'domain': 'graph',
        'label': '连接客户端与服务端信号',
        'steps': [
            '读取工程两端现有信号定义',
            '按名称、方向和类型装配',
            '用声明的场景检查收发行为',
        ],
        'cli': ['project search INPUT QUERY', 'client check INPUT --contract CONTRACT.json',
                'produce JOB.json --out DIR', 'simulate run SCENE.json'],
        'mcp': ['project_inspect', 'client_check', 'produce', 'simulate'],
    },
    'delivery': {
        'domain': 'gil',
        'label': '核验交付、从可信输入重建',
        'steps': ['检查指定交付清单', '请求重建时确认可信输入并比较产物'],
        'cli': ['verify DIR', 'verify DIR --portable', 'verify DIR --portable --rebuild --trusted-inputs-sha256 SHA256'],
        'mcp': ['verify'],
    },
}
# Capability IDs remain those published by capabilities.py. Empty ownership means
# a shared tool. The client domain shares the Editor Skill.
OWNERS={
    'knowledge':('editor','client'),'diagnosis':(), 'asset_fit':('assets',),'asset_inspection':('assets',),'asset_batch':('assets',),
    'mcp':(), 'native':('gil',),'storage':('editor','graph','client','gil'),
    'protocol':('graph','client'),'ui':('client',),'assembly':('client',),
    'simulation':('graph','client'),'algorithms':('client',),'native_assets':('assets','gil'),
    'production':(), 'platform':('editor',),'project':('editor',),'native_changes':('gil',),'scene':('editor','gil','assets')}
WORKFLOWS={
    'multiplayer':{'domains':['graph','client'],'capabilities':['protocol','simulation'],'guide':'references/workflows/protocol-v2.md'},
    'animation':{'domains':['client','assets'],'capabilities':['ui','assembly'],'guide':'references/assets/animation.md'},
    'storage':{'domains':['editor','graph','client','gil'],'capabilities':['storage'],'guide':'references/workflows/storage-authoring.md'},
    'gil-assembly':{'domains':['gil','graph','client'],'capabilities':['native','production'],'guide':'references/gil/native-authoring.md'},
    'catalog-merge':{'domains':['client','assets'],'capabilities':['assembly','native_assets'],'guide':'references/editor/lua/client-assembly.md'},
    'diagnosis':{'domains':list(DOMAINS),'capabilities':['diagnosis','project','native_changes'],'guide':'references/workflows/project-diagnosis.md'}}

def route(kind='game', interface='lua', multiplayer=False, output='gil', task_mode=None, target_domain=None):
    from qianxing_workflow import DOMAIN, guide

    if kind not in TASK_ENTRYPOINTS:
        raise ValueError('Unknown task kind')
    if interface not in ('lua', 'html', 'native', 'none') or output not in ('gia', 'gil', 'both', 'source'):
        raise ValueError('Unknown UI implementation or output format')
    if target_domain is not None and (kind != 'diagnosis' or target_domain not in DOMAINS):
        raise ValueError('Target domain requires a known diagnosis domain')

    task = TASK_ENTRYPOINTS[kind]
    primary = task['domain']
    diagnosis_domain = target_domain or {'ui': 'client', 'delivery': 'gil', 'assets': 'assets'}.get(task_mode)
    if kind == 'diagnosis' and diagnosis_domain:
        primary = diagnosis_domain

    shared = {'animation': 'animation', 'diagnosis': 'diagnosis', 'storage': 'storage', 'protocol': 'multiplayer'}
    workflows = [shared[kind]] if kind in shared else []
    if multiplayer and 'multiplayer' not in workflows:
        workflows.append('multiplayer')
    helpers = [domain for name in workflows for domain in WORKFLOWS[name]['domains']]
    if kind == 'game':
        helpers.append('graph')
    if kind in ('game', 'nodes') and output in ('gil', 'both'):
        helpers.append('gil')
    if task_mode or kind == 'game':
        workflow = guide(task_mode or 'feature')
    else:
        workflow = {'domain': DOMAIN, 'kind': 'direct', 'phases': [], 'automatic_gameplay_validation': False}

    result = {
        'domain': DOMAIN, 'workflow': workflow, 'primary': primary,
        'support': [domain for domain in dict.fromkeys(helpers) if domain != primary],
        'decisions': {'kind': kind, 'interface': interface, 'multiplayer': multiplayer, 'output': output},
        'routing_schema': 2, 'shared_workflows': workflows,
        'entrypoints': {key: task[key] for key in ('cli', 'mcp')},
        'loading': '从当前任务选择入口。只有用到另一个领域的产物时才继续下一步。',
        'steps': task['steps'],
        'missing_contract_policy': '读取工程已有定义。新玩法可定义自己的数据；平台字段、端口和写入方式须有对应版本依据。',
        'implementation_policy': {
            'new_contracts': 'design_and_implement', 'existing_contracts': 'inspect_and_preserve_or_explicitly_migrate',
            'custom_ids': 'allocate_in_verified_namespace_and_check_collisions', 'platform_ids': 'read_from_verified_resources',
            'missing_tool': 'report_unsupported_operation', 'mounts': 'use_calibrated_binding_then_verify',
            'host_validation': 'report_separately_and_continue_offline_work',
        },
        'contract_resolution_steps': ['inspect_existing_definitions', 'verify_platform_evidence',
                                      'design_project_owned_data_if_needed', 'report_missing_platform_evidence'],
    }
    if kind == 'diagnosis':
        result['diagnosis'] = {'entrypoint': 'diagnose', 'target_domain': diagnosis_domain,
                               'primary': diagnosis_domain}
        result['loading'] = '先按日志或诊断配置定位问题，再按出错对象选择领域。'
    return result


def resolve_owner(owner):
    if owner in DOMAINS:return {'kind':'domain','id':owner,'domains':[owner]}
    if owner in WORKFLOWS:
        return {'kind':'workflow','id':owner,'domains':list(WORKFLOWS[owner]['domains'])}
    if owner in OWNERS:return {'kind':'capability','id':owner,'domains':list(OWNERS[owner])}
    raise ValueError('Unknown workflow owner: '+str(owner))

def describe():
    from capabilities import CAPABILITIES,SUPPORT
    if set(CAPABILITIES)!=set(OWNERS):raise ValueError('Capability ownership registration differs')
    return {'schema':1,'domains':DOMAINS,'domain_tools':DOMAIN_TOOLS,'task_entrypoints':TASK_ENTRYPOINTS,
            'shared_tools':['knowledge','diagnose','logs','doctor','capabilities','produce','workflow','experiment','mcp'],
            'workflows':WORKFLOWS,
            'capabilities':{key:{'domains':list(OWNERS[key]),'entry':'scripts/'+entry,'guide':guide,
                                 'operations':SUPPORT[key].get('operations',[])}for key,(entry,guide)in CAPABILITIES.items()},
            'scope':'implementation and task ownership only; no execution or host evidence'}
