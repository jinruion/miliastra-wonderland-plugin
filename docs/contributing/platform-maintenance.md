# 平台资料与合同维护

维护对象包括平台资料索引、插件自有规则说明、Lua API 符号与已有样本支持的格式。先确认版本、模式及证据类型。资料版本未知时保留空值。 [来源判断](../../references/platform/knowledge-reliability.md)

## 独立样本与资料复查

运行 `python -B scripts/sample_level73.py build 新目录` 创建 7.3 测试关卡、Graph Code 和本地报告。样本设置 16 名玩家、30 个阵营和各 30 个出生点与复苏点。进场时只校验凭证节点的列表并打印固定文案。首次生成沿用有样本依据的国际服构建记录。

在国服 Windows 编辑器中导入这份独立样本，另存到新文件，再运行 `python -B scripts/sample_level73.py audit 另存.gil`。审计核对构建记录、图、挂载、阵营和点位。原样复制或仅改版本字段无法通过。通过仅说明另存后的结构与预期一致，实际多人进关、权限、通知和搭乘平台要分别记录。不要上传带有账号或工程信息的原始文件。

若有多份另存结果，用 `python -B scripts/sample_level73.py calibrate A.gil B.gil` 分别核对。也可给 `qianxing.py knowledge coverage` 或 `platform_maintenance.py` 重复传入 `--editor-save 文件`。报告按输入序号列出顶层字段的新增、移除和变化，比较样本自己的出生点、场景和关卡设置，按构建号汇总通过的不同文件。重复文件只计一次，坏文件不影响其他文件检查。只改名称、只改版本或只重排顶层字段均不能作为另存依据。不会执行输入脚本或更新内置构建号。该报告仅用于静态复核，不能证明文件来自编辑器。

用 `python -B scripts/media_review.py` 查看目录差异，`--sources` 列出五份公开 JSON 的来源和指纹，`--verify 目录` 按这些文件名重新比较本地副本。在线核对也会比对这些 JSON 的摘要。`effect_changes` 分开列出场景特效和界面动效的增删、标签变化及与历史观察的差异。来源没有版本或尚未更新时，保留原记录。无需图片或音频文件。人物动作的 437 条表格记录由 `check_resource_sources.py` 对照固定版本的奇匠学院镜像复核。

## 每周和发版前的核对

`python -B scripts/qianxing.py knowledge coverage` 离线列出资料、Lua、节点、存档样本的覆盖范围和待核实编号。节点分母为原生底表中的全部类型，包括没有开放给 Graph Code 的类型。完整匹配只说明文档中的值端口与底表相符。

```text
python -B scripts/platform_maintenance.py --online --out platform-review.json
python -B scripts/platform_maintenance.py --archives ARCHIVE_DIR
python -B scripts/qianxing.py knowledge inspect-editor EXAMPLE.gil
```

第一条命令在临时目录重验下文的三个资料快照、上游节点表和六份固定存档。随后独立比对[奇匠学院目录](https://act-webstatic.mihoyo.com/ugc-tutorial/knowledge/cn/zh-cn/catalog.json)、正文和章节索引、[资料镜像](https://github.com/duduk233/Miliastra-knowledge)及 [miliastra-search](https://github.com/klee-windtrace/miliastra-search)。每周及构建发版候选包的全量 CI 执行同一命令，保留 `platform-review` 报告 14 天。普通 PR 只跑命中的离线用例。

- 官网按文档 ID 对照标题、更新时间和正文、标题层级的摘要。镜像按固定版本与最新提交比较文档及 Lua 方法、属性、回调和枚举。两者独立报告。如果只有官网更新，先查对应原文，等镜像同步后再核实具体签名。节点上游按节点、枚举和内核编号比较。模型尺寸、界面图标、音效和界面特效各自比对公开索引的 Git 文件摘要，变化项需要复查适用范围。报告仅列出变化，不会自动改写基线。
- `impact` 给出建议复跑的模块，`pending` 保留待查的文档链接、节点类型及样本缺口。新资料触发复核提醒。固定证据失配、下载失败或无法识别的格式会让检查失败，避免把未能检查显示为没有变化。
- 经人工核对后，使用 `platform_maintenance.official_index(catalog, textMap, headingsMap)` 重算 `official-guide-digests.json` 的 `documents`。三个参数是官网同目录下的 JSON 内容。资料原文、上游存档和本地测试报告不随包。
- 第二条命令离线重放固定输入。目录中需有下文三个 ZIP、miliastra-search 的 `data/nodes.json` 另存为 `nodes.json`，以及相同目录层级的 `test/cases/`。
- 第三条命令只读指定的 Windows 7.3 存档，列出区域、构建号、席位、结构差异和可复用通知绑定数量。不会上传、保存或替换基线。项目自定义场景也会产生差异，构建号一致无法证明文件由编辑器保存。国服样本和实机导入仍待单独验证。

## 更新资料并核对影响

1. 从仓库根运行 `python -B scripts/qianxing.py knowledge snapshot`，将 JSON 输出保存为开发记录。核对官方出处和原文校验值。授权待核的原文保留在发布目录外。
2. 对照签名、权限、生命周期、适用模式与行为约束。已登记的版本可用 `docs diff --from VERSION --to VERSION` 对比原文校验值。持有校验值匹配的副本时，可用 `--source-root` 比较原文。冲突保留各自依据。
3. 核对后更新版本索引、Lua API 文件校验值及节点端口绑定。已逐项核对的 Lua 成员用法按原文 SHA-256 登记在对应 API 文档的 `verified_api_usage` 中。只读权限可据此校正整理稿，未标类型的参数仍保留推导状态。原文换版后重新核对对应成员。沿用旧版依据时保留 `requested_version`、`source_version` 和 `inherited`。 [版本索引](../../scripts/platform-sources.json) · [知识源](../../scripts/knowledge-sources.json) · [节点端口](../../scripts/node-contracts.json)
4. 分发内容变化时同步来源清单及许可说明。将许可待核且不随包的原文记入 `excluded_unverified_files`，核对源码树和实际归档均未收录。 [公开来源清单](../../PUBLIC_SOURCES.json)
5. 再保存一份快照，运行 `python -B scripts/qianxing.py knowledge diff BEFORE.json AFTER.json`。核对来源变化、API 合同变化、推荐用例以及覆盖缺口。官网摘要、节点表及端口对照、模型和测量数据、媒体与组件图标索引、原生格式与限制表发生变化时，同步更新知识源中的校验值。快照按各自类型和编号记录资源，原生关卡按版本与根段比较。按 `record_changes` 检查具体编号和版本。旧快照缺少逐条记录时显示 `no_common_baseline`，需人工复核。用对应版本和公开样例复测。

来源和实现影响涉及公开测试时，在 [公开验证清单](../../scripts/validation-contract.json) 登记实际存在的用例。从 `scripts/` 目录用 `python -B -m unittest MODULE.CLASS.METHOD` 运行推荐用例。仓库检查会核对引用的文件和方法。 [本地检查](development.md#按改动选检查)

## 重现 7.3 核对

默认资料版本由 [platform_version.py](../../scripts/platform_version.py) 提供。插件版本、资料目标、存档的构建号、资源采样版本分别维护。切换目标时逐条核对，保留原有版本记录。

从 1475505 的 Miliastra-knowledge 分别下载固定快照 [7.1](https://github.com/1475505/Miliastra-knowledge/archive/c1e4a2c7227cfe2fa3fc617d20d269e216d886ef.zip)、[7.2](https://github.com/1475505/Miliastra-knowledge/archive/dd18f256cc7915c531ec80084f3b76df409fe2f2.zip)、[7.3](https://github.com/1475505/Miliastra-knowledge/archive/56d264d3f60229379f0c9e29558a68f59d9b8822.zip)，在仓库外分别存为 `knowledge71.zip`、`knowledge72.zip`、`knowledge73.zip`。另取 [miliastra-search 固定快照](https://github.com/klee-windtrace/miliastra-search/tree/21abb15f16f5462bb52e3eb7528efb7bbe00d94c) 作为样本目录。

```text
python -B scripts/check_platform_sources.py --archives ARCHIVE_DIR
python -B scripts/check_editor_samples.py MILIASTRA_SEARCH_DIR
```

第一条命令按奇匠学院 ID 核对综合指南及客户端条目，不包含目录文件和独立案例教程。原文统一为 UTF-8、LF，去掉首尾空白后补一个换行计算 SHA-256。比较正文时另去掉元数据。旧版对照选择历史配置实际指向的版次，变化可能早于 7.3。举例来说，预瞄准的“获取类型”在 7.2 镜像已经存在，旧索引仍指向 7.1。

对照范围还包括节点输入输出、Lua 声明与字段权限、角色编号、容量和运动器兼容表。脚本检查来源和数据，说明文字的含义仍须逐篇审读。第二条命令检查六份国际服 Windows 存档的已知字段，不覆盖国服导入和运行。日常 CI 使用随包摘要和跨入口回归，无需下载镜像。

## 兼容与迁移

既有配置、已交付的信号和存档按各自 schema 及项目规则读取。字段含义或必填项发生变化时，按目标版本设计显式选择或迁移，产物另存并附差异。 [能力登记](../../scripts/capability_index.py)

原生文件读写须以匹配的版本、容器和实际对象为依据。迁移后核对要求保护的字段、引用关系及失败回滚。 [原生修改计划](../../references/gil/native-changes.md) · [存档迁移](../../references/workflows/storage-migration.md)
