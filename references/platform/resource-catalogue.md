# 平台资源目录

查询沿用工程版本，未绑定时使用 7.3。内置的 [经典模式角色编号一览](https://act.mihoyo.com/ys/ugc/tutorial/detail/mh4imrrhzdzi) 已与 7.3 镜像逐行核对，共 128 个编号，包含达妮卡和安娜丝塔夏。每项保留来源链接、镜像提交、资料摘要和行号。要复查旧工程可显式指定版本，资源合同仍须写明版本和模式。

`requested_version` 表示查询目标，`source_version` 表示条目来源版本，`applicability` 区分文档、项目声明、历史观察和未知版本候选。`matches_by_source_version` 按来源版本统计所有命中项，不受 `--limit` 影响。来源版本未知时统计在 `unknown` 下。游戏内验证状态单独记录。

```text
python scripts/qianxing.py resources search 达妮卡
python scripts/qianxing.py resources search 10000002 --version 7.3
python scripts/qianxing.py resources check uses.json --out resource-report.json
```

`search` 按名称、ID、类型或类别匹配。纯数字查询按完整 ID 匹配，全角数字也可输入。支持 `--type` 和 `--mode` 过滤，可多次传 `--catalogue custom.json` 追加项目目录。`check` 的输出文件必须是新路径，来源文件均只读。

## 查询音效、特效和界面图片

CLI 和 MCP 省略类型时一起查角色、模型、图片、音效、特效和补充目录，默认显示前 20 条。按编号精确查找，按名称查找时可用空格分词。先看 `matches_by_type` 和 `matches_by_source_version` 判断是否需要缩小范围。工程模式会筛掉另一模式专用的资源。要查经典模式角色，可传 `--mode classic`。

用 `resources_lookup` 查音效时设 `resource_type="sound"`，查特效时设 `resource_type="effect"`，查界面图片资源时设 `resource_type="image"`。查询词可用空格分隔，例如「界面音效 按钮点击」「循环特效 光环」或「金币」。

```text
python scripts/qianxing.py resources search "界面音效 按钮点击" --type sound
python scripts/qianxing.py resources search 10019173 --type effect
python scripts/qianxing.py resources search 10001003 --type ui_effect
python scripts/qianxing.py resources search 货币 --type icon
python scripts/qianxing.py resources search 金币 --type image --version 7.3
```

包内图鉴收录 147 条音效和 431 条特效的编辑器观察。2026-10-11 的观察日期位于官方 7.1 更新后和 7.2 更新前，具体客户端构建未记录。2026-11-07 的 26 条限时特效来自上游登记的 7.2.0 客户端。复核上游索引时未找到对应的 7.3 采集记录。查询 7.3 时，这些条目均标为历史候选 `historical_observation`。例如查询 10019173，目标是 7.3，记录仍来自 7.2。名称截断以原记录为准，`reported_duration_s` 为面板标示时长。

图鉴返回每批原始来源、固定提交、版本依据和本地目录摘要。模式未知写为 `null`，实机状态为 `not_checked`。这些观察仅供检索。项目要在制作中引用资源，仍需提供与目标版本、模式匹配的项目资源声明和来源。 [音效源](https://github.com/8itlab/genshin-miliastra-mcp/blob/70470757d6fcb319c5afec13b178c87f2d8d54b3/src/scene/media/sounds.json) · [特效源](https://github.com/8itlab/genshin-miliastra-mcp/blob/70470757d6fcb319c5afec13b178c87f2d8d54b3/src/scene/media/effects.json) · [7.2.0 采集证据](https://github.com/8itlab/genshin-miliastra-mcp/blob/70470757d6fcb319c5afec13b178c87f2d8d54b3/docs/evidence/7.2/secret-fx-capture.json)

音效另合并 [miliastra-2d-lua-skill](https://github.com/HarukaTea/miliastra-2d-lua-skill) 的音效索引，共 1997 条，取自 2026-10-01 的游戏配置快照，按 7.1 计。与上面重复的条目保留编辑器观察，只附上它的 `description`。`description` 是 AI 听音频写的短描述，`description_basis` 为 `ai_generated_listening_note`，只作检索线索。界面图片取自同一项目的图片资产索引，共 1543 条（100001–112042），图标为 V7.1 版。`name` 是外观摘要，`usage` 给出界面角色、使用方式、能否染色（`tint`）、能否裁切（`crop`）、拉伸策略（`aspect`）和层级。两份索引原样随包，`evidence` 为 `third_party_index`，校验值见 [SOURCE.json](../../vendor/miliastra-2d-lua-skill/SOURCE.json)。

### 7.3 交叉核对和适用范围

7.3 查询还包含 [预览候选](../../scripts/resource-preview-73.json)。197 个模型编号包括 100 个建筑装饰、40 个建筑构件和 57 个自然景观，可用 `resources search "至冬 铁轨 桥梁" --type model` 组合搜索。模型尺寸、原生碰撞和可攀爬性均待校准。

静态图片搜索保留 1543 条旧版记录，另有 187 个预览编号，共 1730 个。35 个新编号有未经实机确认的检索提示，其他新编号按 ID 搜索。预览目录没有提供新编号的 Lua 读写依据或布局建议。这两类候选的 `applicability` 都为 `preview_only`，只出现在检索结果中，项目声明优先，不能用来满足制作依赖。

[补充索引](../../scripts/resource-evidence.json) 只记录元数据，按资源类型分别检索。索引中的编号不能直接用于制作合同。

| 类型 | 可核对的内容 | 仍需验证的内容 |
| --- | --- | --- |
| `sound` | [duduk233 的音效库](https://github.com/duduk233/miliastra-sfx-search/blob/6e7fe444891bb2d8fe605d655be527c9fc1ba52a/data/sound-v2.json) 在 [说明](https://github.com/duduk233/miliastra-sfx-search/blob/6e7fe444891bb2d8fe605d655be527c9fc1ba52a/README.md) 中标明 7.3。原有 1997 对编号和名称逐项一致，另有 51097–51146 共 50 个编号。查询返回的 `matched_identities_73` 含分页外的匹配项。 | 上游未声明许可，仅记录核对摘要、编号和动作类别。新增名称由本项目组合生成。旧记录的听感描述和时长沿用原版证据，`identity_evidence` 只适用于身份核对。 |
| `icon` | [klee-windtrace 的三个 7.3 存档](https://github.com/klee-windtrace/miliastra-search/tree/21abb15f16f5462bb52e3eb7528efb7bbe00d94c/test/cases)（项目 0BSD）均可读出 8 个图标编号，用于按钮、单位状态、道具、货币、装备槽和扫描标签。结果含组件、字段、记录编号和样本摘要。 | 仅证明指定字段中出现该值。同号的通用图片和 `SetImage` 调用仍需单独校准。 |
| `image` | 用 [HarukaTea 的图标索引](https://github.com/HarukaTea/miliastra-2d-lua-skill/blob/e91ff63d3bea163c175f858c6bb6395c2f39483d/assets/asset-index.jsonl.gz)（MIT）核对 1543 个编号，补充 `subject` 和布局建议 `layout_advice`。 | 来源仍为 7.1，其中 22 项标有 `review_required`。 |
| `ui_effect` | [duduk233 的界面动效数据](https://github.com/duduk233/miliastra-beyond-simulator/blob/eb1cf19bbcaaae6a20fafa8bb6e274f9c3a9a5d8/studio/assets/ui-vfx-data.json)（GPL-3.0-only）含 159 个界面动效和 37 个全屏动效，可查像素尺寸、循环和标注时长。 | `ct-v1` 只标记上游目录修订，游戏版本未知。与场景特效的编辑器记录有 42 个相同编号，计入目录候选后有 145 个。例如 10001003 在 `effect` 中是黄色反馈，在 `ui_effect` 中是草能量满值1。 |

用 `python scripts/qianxing.py resources search "孩童 跑动" --type person_action` 或 `resources_lookup` 的 `resource_type="person_action"` 按体型查动作。九种体型共 632 条结果，含状态值和单次循环秒数。同一数字可出现在不同体型甚至同一体型的多个预设中，`ambiguous_state` 为真时请核对编辑器选项。状态值不充当资源编号。人物动作本身不产生位移。[人物模型](https://act.mihoyo.com/ys/ugc/tutorial/detail/mhbfkcr7jrp2) · [循环时长表](https://act.mihoyo.com/ys/ugc/tutorial/detail/mhtz0294z98y)

7.3 图片目录共 1,730 个编号，包含上述 1,543 项和 187 个补录项。后者按类别和编号显示。旧描述与布局建议保留原来源，`identity_evidence` 和 `dimensions_source` 分别标识编号与尺寸依据。场景特效只找到 7.2 对照目录，405 项同名，25 项仅前缀与属性相合，10013136 缺少对照。196 条界面动效经逐项复核，只有 10002015 另有第三方 7.3 可见性记录。核对结果不代表本机播放或写入验证。

在 7.3 工程里搜索 `python scripts/qianxing.py resources search "火元素 激光" --type effect`，可按标签交叉筛选。原有 431 项观察中 430 项在 7.2 目录可查，另有 2,997 项只有目录记录，共 3,428 项。目录候选排在观察记录之后，显示类别和编号，保留循环属性、标注时长和来源，不自动写入作品。循环项没有固定秒数。使用 `--type ui_effect` 可单独筛选界面动效，例如「圆形 紫色」。同号的场景特效与界面动效分开核对。

## 使用合同

```json
{"schema":2,"version":"7.3","mode":"classic","uses":[{"type":"character","id":10000002}]}
```

以下配置使用单独的图片资源目录。

```json
{
  "schema":2,"version":"7.3","mode":"classic",
  "catalogues":["resources.json"],
  "uses":[{"type":"image","id":900,"dimensions":[32,24],"require_dependencies":true,"accept_declared":true}]
}
```

`900` 是测试用的示例 ID。实际项目请在自定义的 `resources.json` 中填写已核实的资源编号、资料和来源摘要。

```json
{
  "schema":2,"version":"7.3",
  "resources":[{
    "type":"image","id":900,"name":"Neutral","mode":"both",
    "dimensions":[32,24],"dependencies":[],
    "source":{"path":"calibration.txt","sha256":"填写来源文件SHA256","line":1}
  }]
}
```

来源路径相对目录文件。支持character/image/template/sound/effect/item类型，ID必须为非负整数，类型与ID共同确定身份。同版本内同身份重复拒绝，不静默覆盖官方目录。mode为classic/beyond/both。dimensions为两维或三维正整数，未知写null。dependencies为`[{"type":"sound","id":800}]`，已知无依赖写空数组，未知写null；两者语义不同。

外部目录的来源文件摘要和行号必须存在，但工具不把“有来源文件”当作“该文件已证明每项属性”，其evidence固定为declared。默认使用此类资源返回not_checked；只有项目明确accept_declared=true才允许声明级合同通过。此选择不会升级来源证据或实机状态。

依赖按类型与ID遍历闭包并去重，不因循环无限递归。目录中缺少依赖、重复依赖及重复身份拒绝；使用合同检查闭包内每项的模式与声明证据。请求尺寸但资料未提供，或require_dependencies=true而依赖情况未知，均为not_checked。缺失使用资源、尺寸不符或模式不符为failed。

## 制作与证据

```json
{"schema":2,"resources":{"spec":"uses.json"},"level":{"spec":"level.json"}}
```

produce在生成前检查合同，failed或not_checked均不提交输出。成功交付resource-catalogue.json，其来源只包含内容摘要、行号和资料元信息，避免机器绝对路径影响独立重建的字节比较。resource-report.json另外保留完整路径、输入摘要和合同诊断，登记为证据文件。portable输入收集包含使用合同、外部目录及其来源文件。

默认检查范围是显式uses清单，artifact_references_verified=false；它不证明最终Lua/GIL已经引用这些资源，也不证明没有未声明引用。可按下一节开启客户端SetImage子集检查。完整客户端/原生资源引用提取仍待补齐。complete_platform_catalogue=false，使用合同内置经典角色编号，其余资源依赖项目显式提供的目录。角色尺寸与依赖未在表中给出，因此保留null，不猜测。

## 三维模型引用

随包[物件目录](../../vendor/genshin-miliastra-mcp-models/SOURCE.json) 汇合了多个来源，缺少每个模板的校准版本。2232 个可检索物件和白盒围墙配方均标记为 `unversioned_candidate`，`source_version` 为 `null`。`candidate_for_version` 只标明检索目标。项目提供的原生模型目录必须与目标版本匹配。

在 [miliastra-search 的三份 7.3.0 存档](https://github.com/klee-windtrace/miliastra-search/tree/21abb15f16f5462bb52e3eb7528efb7bbe00d94c/test/cases) 中核对了静态模板编号 20001028、20001942、20002270。查询 7.3 时，`template_id_evidence` 单独列出这三项的记录编号和样本摘要。三个实例的碰撞开关均开启，见 `collision.instance_observation`。模板默认值、碰撞形状和攀爬属性仍未知。可用 [样本检查脚本](../../scripts/check_editor_samples.py) 复核编号、碰撞开关和组件图标。

7.3 的 `attachment_rules` 附上资料页、行号和正文摘要。[实体](https://act.mihoyo.com/ys/ugc/tutorial/detail/mhrutdio6904) 默认挂接点为中心原点，[额外挂接点](https://act.mihoyo.com/ys/ugc/tutorial/detail/mhmshmimtegs) 按固定偏移设置，各模型专属挂点仍未知。[特效播放组件](https://act.mihoyo.com/ys/ugc/tutorial/detail/mh4ppo02m1o8) 的偏移和旋转相对选中的挂接点计算。

### 模型尺寸选择

[FurinaWai77 的包围盒数据](https://github.com/FurinaWai77/miliastra-crazyworld-3d-modeling/blob/98f0f7709376951dde9bfc4ba67ee86de717d7b6/data/measured_bounds_seed.json)（GPL-3.0）中 185 项与目录的模板编号一致。`bounds` 按本地 X、Y（高度）、Z 顺序保留相对枢轴的最小值和最大值。`delta_from_catalogue_m` 是包围盒尺寸减目录尺寸，`conflict_axes` 列出绝对差超过 1 毫米的轴。

| `bounds.comparison` | 数量 | 说明 |
|---|---:|---|
| `within_1mm` | 152 | 三轴差值均不超过 1 毫米 |
| `matches_including_origin` | 2 | 破碎石质围墙 20002072 和木质小船 20002463 的底面高于枢轴，纳入枢轴后高度与目录相符，未据此移动模型 |
| `different` | 14 | 即使纳入枢轴仍有差异，需在目标编辑器复测 |
| `no_catalogue_size` | 17 | 缺少目录尺寸，无法比较 |

对于随包布景，`size_m` 默认使用目录尺寸，也可明确指定 `"size_basis": "catalogue"`。要与脚本建模的 `fit` 和预览包围盒对齐，可写 `"size_basis": "bounds"`。例如木质吊桥 20001522 的目录高度为 4.126 米，包围盒高度为 3.5554 米。以下布局会保持原缩放和枢轴，旋转在本地尺寸换算之后生效。

```json
{"key":"bridge","name":"吊桥","template_id":20001522,"position_m":[0,0,0],"size_m":[5.1843,3.5554,17.1735],"size_basis":"bounds"}
```

`size_basis` 必须与 `size_m` 一起使用，不能与 `scale` 并用。白盒或缺少包围盒的模型不能选 `bounds`。静态布景、阵列和挂行为的物件使用同一换算。场景构建结果的 `dimension_conflicts` 列出有差异的静态布景模板。自动拟合跳过有差异的候选，明确按名称匹配时仍可按包围盒拟合并收到提示。离线通行检查只将两组边界的并集用作待复核范围。第三方记录缺少版本依据，不能确定游戏碰撞形状。

对于项目自带目录，只有 `dimensions_evidence` 为 `sample_bound_measurement_record` 的记录可用于 `size_m`。尺寸记录的摘要、模板 ID、尺寸、原生样本摘要、版本和模式须相符，且记录附有测量方法。只核对了模板 ID 和尺寸的旧记录为 `matching_measurement_record_only`，仍可供查阅。工具核对的是记录关联，测量方法与编辑器和游戏内的尺寸应按项目另行验证。 [静态场景](../editor/native-scene.md#查找模型并搭建静态场景)

`project inspect` 返回已识别物件的 `spatial.model`，身份沿用目录的 `type: "template"` 和 `id`。`spatial.template.scope: "project"` 表示工程内的元件身份。原生文件提供实际定位器，目录的版本、模式和来源按资源合同检查。[三维实体身份](../editor/native-entity-transform.md)

## 最终客户端图片引用

在uses.json中设置`"check_client":true`，制作任务同时声明`client_check:{"spec":"client-check.json"}`，使用[客户端API检查](../editor/lua/client-api-check.md)的源码摘要及类型绑定合同。缺少合同即拒绝，不能通过扫描文本猜测某个对象是图片控件。

`produce` 从最终 GIL 或最终单文件 Lua 的 API 分析结果中读取 `ClientUIImageControl.SetImage` 调用，并输出 `client-resource-report.json`。`Enum.ImageSource` 的映射为 `StaticReference` → `image`、`Item` → `item`、`Equipment` → `equipment`、`Skill` → `skill`、`UnitStatus` → `unit_status`、`Faction` → `faction`、`Currency` → `currency`、`Prefab` → `template`。外部目录接受这些类型，具体资源 ID 由项目提供。

已解析的来源和整数ID必须在uses中明确声明并已通过目录合同，未声明则失败并撤销正式输出。依赖闭包中的条目不自动成为可直接使用的资源。十进制/十六进制整数及一元负号、按位取反按Lua 5.3整数事实解释；尚未求值的表达式和动态ID保持not_checked，不把负ID误认为其正数文字。动态对象或不完整API分析同样不能通过。

此检查仅覆盖可解析的SetImage调用，不覆盖原生图片组件、其它资源API、间接项目函数或完整宿主资源加载；complete_reference_index仍为false。没有SetImage调用仅表示该检查范围内未发现引用，不能宣称所有资源引用通过。通过报告不改变外部资料的declared性质，也不改变编辑器/实机状态。

目录结果用于核对资源身份和依赖。资源的外观、适用模式和实际表现，以目标版本的编辑器检查和游戏内实测为准。

客户端专项使用StaticReference和Item两种来源，覆盖已声明资源、十六进制、负数、缺失ID、动态ID、未求值表达式、最终单文件Lua制作链和失败回滚。新增内嵌GIL专项使用StaticReference和Prefab两种来源，核对报告绑定最终GIL摘要、映射名称和资源类型，并拒绝正文改变后仍使用旧摘要合同。原生图片组件字段仍缺校准，不在此范围。
