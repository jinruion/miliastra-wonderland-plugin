# 原生结构生成、脚本映射与挂载

## 管理元件库页签

用 `python scripts/qianxing.py native library level.gil` 读取本文件的页签编号和元件编号。在[修改计划](native-changes.md)的 `operations` 中使用以下格式。将示例编号换成读取结果，仅允许修改顶层字段 6。

```json
{"op":"prefab_tab","name":"建筑","template_ids":[1077936130]}
```

省略 `tab_id` 新建一级页签。指定已有 `tab_id` 后可用 `name` 改名，用 `template_ids` 移入元件。移回未分类使用 `tab_id: 2` 并省略名称。保留元件本身与装饰物。无效编号、重复引用、嵌套目录和未分类改名会被拒绝。先运行 `native plan` 查看差异，再用 `native apply --plan` 另存。

自定义分类参照 openGil 的 6.7 成对样本。7.3 样本核对了根和未分类项，并离线测试移入及移回，尚未验证 7.3 编辑器导入自定义页签。

## 与单项编辑样本对照

`python scripts/qianxing.py native diff base.gil result.gil --allow-fields 6 --reference editor.gil` 可核对元件库修改。字段 6 的所有出现次数、顺序与原始字节应和参考文件一致，其他字段继续与基线逐字节比较。参考文件里额外变化的字段列在 `reference.other_reference_changes`，不会扩大允许修改的范围。选择多个字段时把编号都写在 `--allow-fields` 后。字节一致只证明样本比对通过。

## 版本与校准范围

新建关卡默认使用 7.3。旧版可在游戏的 `scene.version` 或关卡配置的 `platform_version` 中写 `"7.2"`。将场景放进新关卡时，两者必须一致。生成结果的 `client-bindings.json` 记录目标和构建串。修改已有 GIL 时保留原文件的版本字段。

`game read` 和 `game update` 可保留更早的版本。构建串与版本文本缺失或互相矛盾时，读回的版本为 `null`，无法作为指定版本的模型样本。用 `--base` 提供的关卡和原归档版本不同时，请先重新读入当前底稿。

- 7.3 的字段 29（构建串及四个构建号）和 43（版本文本）来自 [miliastra-search 的六份公开 GIL](https://github.com/klee-windtrace/miliastra-search/tree/21abb15f16f5462bb52e3eb7528efb7bbe00d94c/test/cases)。六份均为国际服 Windows `OSRELWin7.3.0`。7.2 仍使用官方「电玩高手」的国服 Windows `CNRELWin7.2.0` 记录。尚未核实 7.3 国服构建串或在编辑器内导入。
- 六份 7.3 样本的封装、字段 38、首块地形原点和 400 个格子、首个镜头和出生点与生成结果匹配。格子按内容比较，镜头与出生点忽略本地化名称。六份的界面根控件清单均通过结构检查，其中三份还核对了静态物件模板与实例编号。
- 7.3 六份样本都预留 16 个玩家席位。生成器核对两个容量字段（11.1.7、11.1.9）、实例和席位映射（5、14）、默认计分组（25.2.501.501）和全局频道（36.1.17）。实际参赛人数由 11.6 决定，六份样本分别采用 3、4、8 人配置。新关卡默认允许 1 至 8 人，按 [players.count](../workflows/game-systems.md#玩家和对局) 可配置到 16 人。修改分组时，玩家模板及其实例使用从 0 开始的编号，阵营和参赛分组从 1 开始。旧存档只使用已有席位。
- [关卡设置](https://act.mihoyo.com/ys/ugc/tutorial/detail/mhn9vpia00qc) 给出 7.3 超限模式 16 人和阵营、出生点、复苏点各 30 个的上限。三份共享关卡的出生条目（11.3.2）和复苏条目（11.4.1）各有两项，可确认预设点引用、可用模板和复苏优先级。16 人和 30 个点位的覆盖来自本地生成、读回及离线模拟，未进行编辑器或实机联机验收。
- 六份 7.3 样本都有脚本目录标记（50.2）及镜像存档、玩家通知段（54、55）。新建时写入标记和空段，资源树按实测顺序预留目录 70、71、72。样本检查会将目录引用逐项与 54.1、54.2、55.1 内的记录核对。新建关卡不带样本的存档内容、通知或作者信息。
- 其余玩家组件、资源树和系统控件等基础配置仍来自官方 7.1「客户端脚本」教学关卡。目录 109、114 在样本中都带有项目相关的引用，尚未校准空项目的写法。

维护者可在源码仓库运行 `python scripts/check_editor_samples.py <miliastra-search 仓库目录>`，按上方链接的提交和逐文件 SHA-256 离线复核。插件不包含这些关卡。

## 从结构化输入生成

使用平台字段类型、默认玩家/队伍/环境配置和创建算法构建新载荷，不读取完整游戏GIL，不继承旧玩法的节点图、脚本或挂载。`platform_schema.py` 保存经校准的字段类型和平台默认配置。地图、UI、脚本及其关联由 `level_authoring.py` 生成。它不是任意版本格式的完整实现，也没有通过编辑器或实机证明生成关卡可玩。

```text
python scripts/qianxing.py produce JOB.json --out NEW
python scripts/qianxing.py inspect NEW/level.gil
```

JOB.json 写 `{"schema": 2, "level": {"spec": "LEVEL.json"}}`。LEVEL.json：

```json
{
  "schema": "miliastra-level-spec/v1",
  "platform_version": "7.3",
  "id": "new_level",
  "map_size": [20, 20],
  "scripts": [{"name": "main.lua", "source": "client.lua"}],
  "root_script": "main.lua",
  "templates": [
    {"name": "Rect", "kind": "container", "size": [100, 100]},
    {"name": "Label", "kind": "text", "size": [100, 40]},
    {"name": "Image", "kind": "image", "size": [80, 80], "image": 100002},
    {"name": "HitArea", "kind": "area", "size": [100, 100]}
  ]
}
```

source相对配置文件。地图当前只允许已校准的1..20格范围，固定平台地图坐标；不把它称为自动地形/关卡内容生成器。id是顶层字段2的存档标识，不是游戏内显示名。关卡创建走 `produce` 的 `level` 阶段。scripts创建字段50的映射与正文；root_script挂到新建客户端根控件。templates创建可实例化模板，运行时代码依据回读结果取GUID。图片模板可写 `image`，填官方图片素材编号，例如方块100001、圆形100002，颜色在脚本里用 `imageColor` 设置；不写时不指定素材。

`map_size` 只决定地形格数。可在 LEVEL.json 中用 `scene_size_m` 指定[场景生效范围](../editor/native-scene.md#场景生效范围)。省略时，新建关卡按最终物件原点和出生点自动选档。

统一制作配置可包含 `"level": {"spec": "LEVEL.json"}`。produce先生成新基底，随后graphs未显式指定base_gil时自动使用它；现有图写回仍按类型、字段保护和挂载合同验证。gil阶段的mapping仍是完整名称，不猜测。未声明任何图时，生成文件的字段10为空，不会残留完整游戏逻辑。完整新玩法仍须实际编写Lua/Graph Code并接入真实事件，结构生成不等于玩法实现。

## Lua按名称使用模板

脚本项可增加 `"templates_as": "UI_TEMPLATES"`。生成器会按本次实际分配的GUID，在该脚本正文前创建同名局部表，使源码直接使用 `game.InstantiateClientUIControl(UI_TEMPLATES.Rect, script.object)`。别名须为有效Lua变量名，不能是关键字；不要求用户手抄大数索引，也不在原始源码中写死ID。

回读报告template_indices提供本次声明的模板名→GUID，template_aliases记录每个脚本的别名。produce含level阶段时还输出template_indices.lua；后续gil写回按相同表补齐前缀，不会把绑定在最后一步覆盖掉。发现不同或已过期的生成前缀时，工具会拒绝写入。此时用原始 Lua 重新生成，避免叠加旧表。原始源码不修改，内嵌正文摘要按实际生成内容记录。

## 模板GUID与相互关联

调用 `InstantiateClientUIControl` 时，用模板记录的 GUID 作为模板索引。实际存档可能出现1073743580这一数量级，具体值由当前文件决定；禁止把示例数值固定给其他文件。

在已核验的UI section9中，502是记录集合，记录501为GUID；带种类标记的组/库记录通过meta13的501指向模板记录GUID，模板记录通过meta14的501 packed-ID列表反向关联组。meta13也可能表示其他链表引用；解析器只在明确的501=3、502=3元信息形态中将它视为模板指针。回读输出templates里的instantiation_index及reciprocal_reference_verified。

## 新建映射和挂载

```text
python scripts/qianxing.py level bind CURRENT.gil --control CONTROL_GUID --script extra.lua --mapping extra.lua --out NEW.gil
```

先新建完整.lua名称映射，按当前脚本命名空间分配无冲突GUID，再挂到真实存在的控件。已有同名映射拒绝重复注册；更新正文使用replace-lua。

字段50/1条目：1=脚本GUID、2=显示名、3=完整映射文件名、5=Lua正文。UI脚本组件的外层属性501=63、类型502=83，其503覆盖消息内501=65；该覆盖的74消息中502/1/1引用脚本GUID。这里的“65”是嵌套属性标记，不是简单的UI记录字段65。更新保留其他组件和原有脚本引用，不改其他顶层字段；关联回读缺失、重复或不闭合即拒绝。

## 追加客户端界面模块

已有客户端原型库的 GIL 可通过 `native plan/apply` 增加容器和预设按钮模板，并给指定的现有客户端容器追加一份 Lua 映射。原生补丁允许顶层字段 `9`、`50`。以 `inspect` 的 `client_bindings` 核对实际挂载 GUID。

```json
{
  "op": "append_client_ui",
  "source": "panel.lua",
  "mapping": "panel.lua",
  "mount_guid": 1073745924,
  "container": {"name": "Panel", "size": [320, 200]},
  "button": {"name": "Confirm", "size": [150, 50]},
  "asset_data": "GENERATED/data.json"
}
```

**接入已试玩的客户端原型。** 如果同一份根容器 Lua、控件模板和回放已通过最终 GIL 的制作检查，助手从 `produce` 结果的 `continuation.integration_report` 取报告路径与 SHA-256。读取目标 GIL 的界面索引后，把选定容器的 GUID 交给 `native_plan`。例如：

```json
{"schema": 2, "prototype": {"report": "原型制作目录/production-report.json", "sha256": "该报告的 SHA-256", "mount_guid": 12345}}
```

把示例 GUID 换成目标文件里的实际值。计划复核已试玩的关卡和工程源，展示脚本、模板与挂载位置。确认后调用 `native_apply`，副本旁的 `play.json` 绑定本轮关卡。用 `result.play_arguments` 加新输出目录调用 `simulate`，检查移入的玩法和目标界面。如果原型还包含服务端图、场景或存档，按各自的引用另行审阅。 [三轮制作实例](../../samples/creator-demos/moon/README.md#接进另一个关卡)

单独追加可编辑 Lua 时，也可将原型的 `templates`（具名容器、文字、图片或点击区域）和 `templates_as` 交给 `append_client_ui`，替换上例的 `container` 和 `button`。名称或脚本映射冲突会在审阅前指出。每个模板分配独立注册槽，与对应的库条目使用同一槽。此结构已对照原生样本；同一关卡追加多个文字模板的组合已通过软件试玩，编辑器和游戏内显示待核对。

上例的两个模板分别注册到现有客户端原型库。脚本可用 `game.InstantiateClientUIControl(qx_templates.container, script.object)` 和 `qx_templates.button` 创建界面实例。可用 `templates_as` 更换模板表名称。可选的 `asset_data` 接受[批量素材](../assets/image-to-primitives.md#多素材共用控件预算)生成的 `data.json`，在脚本中通过 `qx_assets.<素材键>` 使用。Lua 源和素材数据都纳入密封计划。应用报告给出新模板和脚本映射，可用 `simulate check RESULT.gil --mapping panel.lua` 验证启动。

## 将生成的 Lua 挂到现有关卡

用 [`assets fit`](../assets/asset-fit.md#生成可挂载的-lua-和软件预览) 从目标关卡读取图片模板和客户端容器，再用 `native_plan` 审阅挂载。把返回的 `mount.gil_binding.control_guid` 用在操作中。原生补丁使用相同的关卡摘要，允许顶层字段 `9`、`50`。

```json
{"op":"bind_client_lua","control_guid":1073745924,"source":"fitted/mounted.lua","mapping":"marker.lua","fit_catalog":"fitted/catalog.json"}
```

应用计划时会重验关卡、目标控件、图片模板和 Lua 的摘要。已有同名映射时拒绝新增。单独挂载 Lua 时可省略 `fit_catalog`，仍需确认唯一客户端容器和完整的 `.lua` 映射名。应用后检查另存的 `level.gil` 和报告里的控件、脚本标识及正文摘要。

## 精确替换与错误定位

[`replace-lua`](gil-tooling.md) 和 `produce` 的 `gil.mapping` 都要求完整映射名，含 `.lua` 后缀。例如 `main` 无法匹配 `main.lua`。匹配失败时查看工具列出的实际映射名。

inspect单文件返回schema=miliastra-inspect/v2、file/graphs/client_bindings等顶层字段；目录返回同一schema及files数组。统一CLI的--collection可显式保留单文件files数组结构。绑定报告schema为miliastra-client-bindings/v1，含scripts、controls、templates、script_bindings和diagnostics。

## 将图、信号和 Lua 写入同一份 GIL

用 [produce](../workflows/produce.md) 从同一配置连接基底、图、信号、Lua 和最终回读。单独增补节点图时，用 [build](../graph-code/node-graph-workflow.md#构建描述-schema-1) 指定基底。

信号和结构体写在 `project_resources` 里，编译时先写入声明，再写用到它们的节点图。一起读回信号参数名、顺序、类型及关联图的实际端口。找不到模板或信号定义时，先核对项目基底、当前声明和模板来源。

回读最终文件的脚本映射、实体挂载以及[图数据流](../graph-code/native-dataflow-validation.md)。对 GIL 中同号的普通图、复合图、模板或实例，使用[对象索引](../editor/project-index.md)读取完整对象键，按目标范围核对引用。

## 安全重跑与验证层级

用 `produce --next` 另存下一轮。命名、失败诊断和产物清单见 [`produce` 工作流](../workflows/produce.md)。

生成结果的确定性、字段引用完整性、脚本回读和 Lua 模型断言均为离线证据。编辑器能否导入、宿主启动时能否加载脚本、素材显示和真机性能须分别验收。平台固定配置取自已核验格式校准，未知版本/宿主规则不靠虚构字段补齐。完整游戏模板不参与生成，也不进入发布包。
