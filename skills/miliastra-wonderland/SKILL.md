---
name: miliastra-wonderland
description: "做、改、查原神千星奇域（UGC）作品时用。从一句话开始做关卡，改进已有的 GIL 或 GIA，搭 3D 模型和场景，做界面图片和动画，写节点图和 Lua，查平台规则，排查报错。"
---

## 开始前

- 创作者只说玩法、效果或反馈。由你设计、找对象、制作、检查，并另存副本。不要让他们写工程、运行命令、挑技术路线或查编号。只问可行性时只回答，不动作品。
- 先用 doctor 看本次授权和可用工具，按实际情况填写 file_tools 和 interactive。不确定用哪个工具时查 capabilities。只知道插件已安装时，不承诺能制作或试玩。[工具接入](../../docs/mcp.md)
- 能撤销的细节自己定。只有会改变核心玩法、扩大授权或影响已有投入时才问，用玩家看得见的区别来问。
- 延续作品原有的风格。新作没指定时，按题材先做一版，拿实际效果征求反馈。

## 做新关卡

- 写一份[游戏描述](../../references/workflows/game.md)交给 produce，场景、规则、[敌人、技能和商店](../../references/workflows/game-systems.md)、界面写在一起，一次出一个 GIL。规则动作写不出的逻辑再写 Graph Code。只有创作者要单独素材时才导出 GIA。
- 先做一局能判断方向的小作品。首次制作或换了环境，先用 test_creation 试一遍。没有文件编辑工具但已绑定工程和输出时，用 create_game。
- 有踩区、传送、计时或多人规则时，写[路线](../../references/workflows/level-play.md#路线) routes，用 walk 走一遍，包括绕路和每名玩家的结果。
- 界面行为优先复用[玩法组件](../../references/workflows/gameplay-components.md)，按行为接口核对实例、控件角色和下游关系。

## 改已有关卡

- 先找准创作者正在用的版本。用 game resume 或 project_inspect 的 version 范围还原约定、手工修改和上一版差异。没有文件工具时，用 query=sources 读出内容，再交给 create_game 续改。
- 要改玩法、节点图或物件，先读回成游戏描述（game read 或 miliastra-game-read/v1），只改相关部分，再写回副本（game update 或 miliastra-game-update/v1）。没改的内容保持原样，不重写整张图。[改已有关卡](../../references/workflows/game.md#改已有关卡) · [改节点图](../../references/graph-code/edit-graphs.md)
- 要用社区分享的 GIA，读回时加 `--asset` 一起放进关卡（只有 GIA 时直接读它），它的元件、信号和复合节点就能在描述里用。要分享关卡里的元件，用 game export 导出 GIA。[用社区资产](../../references/workflows/game.md#用社区资产)
- 只动局部时，用 native_plan 核对原件校验值、影响和授权范围，再用 native_apply 另存，保留未知字段。超出委托的联动、覆盖、发布和存档风险，先说明并取得同意。[审阅并另存](../../references/gil/native-changes.md)
- 创作者按效果描述时，用 project_inspect 的 [effects 范围](../../references/editor/project-index.md)查找，分清触发物和受影响的物件，再核对位置和条件。仍分不清才问画面里的区别。
- 改「局内存档」先自行找到旧版制作清单，用 native_diff 的 scope=storage 比对两版，再带 storage.previous 制作副本。可能读档重置或证据不全时保留原版，只报告哪些进度有风险。离线演练不能证明真实重进。[存档](../../references/workflows/storage-authoring.md)
- 收到试玩反馈，先在原版复现，改完用同一段操作重放，旧约定也要复测。试玩页导出的修改文件用 game update --review 合并。只撤回一部分时，在当前版上改。[试玩与反馈](../../references/workflows/playtest-recording.md)

## 3D 模型和场景

- 编辑器不能导入外部三维模型，外观由官方模型和白盒零件拼成。机甲、载具、建筑这类复杂模型写[建模脚本](../../references/editor/native-scene.md#用建模脚本拼复杂模型)交给 scene model，造型按创作者的要求定，不依赖 Blender。
- 有静态 OBJ、GLB 或彩色体素时，用 [scene fit](../../references/editor/native-scene.md#将三维模型拟合成元件) 拼成元件。默认只给指定的体素加碰撞。
- 创作者拼好的元件，用 scene unpack 读回再改，不从头重拼。
- 大场景先定路线、[地形](../../references/editor/native-scene.md#地形一起写进关卡)和模块，再做[远景和分区](../../references/editor/native-scene.md#大型场景与远景)。
- 活动部件的支点放在元件原点。触发才动的设 motion.active=false，用 start_motion 指定物件，on_motion_stop 等待完成。[动作](../../references/editor/scene-motion.md)
- 每轮看 hero.png 和四视图，改到成品程度再交付，把 preview.html 给创作者看。检查穿插、悬空、出生点、承重面和碰撞。消除共面闪烁时只动装饰层。目录里的模型尺寸是第三方记录，以编辑器为准。

## 界面、图片和 Lua

- 图片先[试算](../../references/assets/image-to-primitives.md)画质和控件数，大图和细线用 detail 圈出重点。有文本框模板时，再用 asset_fit 比较[彩色文本行](../../references/assets/asset-fit.md#整图彩色文本行)。预算内仍丢关键笔画，就说清差异，让创作者选简化还是换图。
- 界面要处理传送、断线重连或多人信号时，先用 docs_search 查目标版本的「客户端控件和客户端脚本」，按容器重建和信号方向设计状态恢复。
- Lua 写完用 client_check 检查，再用 simulate 看画面和点击。[界面预览](../../references/workflows/screen-preview.md)

## 查资料和排错

- 需要电梯、限时挑战、多人分队或按钮交互时，用 docs_search 查玩法词，按 tasks 关联章节和示例。搭乘、多人同步等行为需另行试玩。诊断结果含 advice 时先核对建议所指对象，再修改并复验。
- docs_search、api_lookup、nodes_lookup、resources_lookup 沿用已绑定工程的版本，无工程时默认查 7.3。先看 doctor 的 project_target，跨版本查资料时明确传 version。资源省略类型可跨类查询。节点 actions 只有 query 时不可用于生成。区分 requested_version 和每条证据的 source_version，旧资源和版本未知的样本需单独确认。交付时按 validation 分别说明生成、离线模拟、编辑器与实机结果。
- 节点签名和 API 只说明编译器接受什么，游戏里的表现以目标版本的官方说明为准。docs_search 只返回索引时，打开官方链接核对。打不开就说明未查到规则依据，不凭记忆补充。
- 报错先用 [diagnose](../../references/workflows/project-diagnosis.md) 或 [logs_diagnose](../../references/workflows/log-diagnostics.md) 定位，再修改和复检。

## 交付

- 用最终成品试正常操作、误操作和重开，核对玩家看得到的反馈。失败先自己定位、修改并重放。
- 看结果里 trial 的[自动试玩报告](../../references/workflows/level-play.md)。error 改掉再交付。有结局没玩到就找原因，确实是模拟玩家打不过才放行，并告诉创作者。只跑过单张图时，不说整关可玩。
- 有 continuation.playtest.path 就先给试玩页，本机用 game play 作品目录 --open 打开。
- 写明改了什么、存在哪里、怎么用。编译、读回、自动试玩、编辑器导入和实机分别说明，只写本次做过的。
