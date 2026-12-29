# 第三方声明

本项目自有代码采用 GPL-3.0-only。第三方代码、资料和素材适用各自声明的权利和许可。

## 随包代码

新增的 [7.3 检索候选](scripts/resource-preview-73.json) 整理了 HarukaTea 的 [Nahida-GIAStudio](https://github.com/HarukaTea/Nahida-GIAStudio/tree/aa8f68694ad5b5aaf99fbf38fdf99d629d5e35ed/backend/core) 模板编号、名称和分类，并从外观说明中筛选检索词。图片编号区间来自 duduk233 的 [miliastra-beyond-simulator](https://github.com/duduk233/miliastra-beyond-simulator/blob/eb1cf19bbcaaae6a20fafa8bb6e274f9c3a9a5d8/studio/assets/catalog.js)。两项按 [GPL-3.0](LICENSE) 使用，数据文件记录了来源和修改范围。感谢 [sy-poi](https://github.com/sy-poi/miliastra-asset-descriptions/tree/ff9ce9fa6ba1b9552c9b6907e176ebd3edd5c38b) 提供图片内容检索线索。未打包第三方原始描述、模型、缩略图或存档。

感谢 [Recast Navigation](https://github.com/recastnavigation/recastnavigation) 的通行区域分析思路、[openGil](https://github.com/yang999876/opengil/tree/0160122a290a91c3ce9602171d9024828932335a/tests/diff) 的元件页签差异样本、[Interverse](https://github.com/Interverse/miliastra-server-client-ui-converter/tree/9325adfcf7b8ddfa521d3fc6a90058e316d7444d) 的图文和动画转换字段说明与多组界面样本，以及 [Guillermo-AM](https://github.com/Guillermo-AM/Miliastra-Blender-Toolkit) 和 [HarukaTea](https://github.com/HarukaTea/Miliastra-Lua-Lsp) 的独立元件导出与代码补全示例。7.3 元件库结构另与 [miliastra-search](https://github.com/klee-windtrace/miliastra-search/tree/21abb15f16f5462bb52e3eb7528efb7bbe00d94c/test/cases/engine73) 的样本核对。相关功能由本项目实现，不依赖这些工具。

元件工作台的材质字段对照了 HarukaTea 的 [Nahida-GIAStudio](https://github.com/HarukaTea/Nahida-GIAStudio/blob/aa8f68694ad5b5aaf99fbf38fdf99d629d5e35ed/backend/core/appearance.py)，变换和挂接点参考 [Miliastra Blender Toolkit](https://github.com/Guillermo-AM/Miliastra-Blender-Toolkit/blob/97402a1e49f1973add40559de72bcd02114a92a7/miliastra_blender_toolkit/prefabs.py) 与 [openGil](https://github.com/yang999876/opengil/blob/0160122a290a91c3ce9602171d9024828932335a/src/ops/attachment_from_decoration_ops.cpp)。感谢 [miliastra-search](https://github.com/klee-windtrace/miliastra-search/blob/21abb15f16f5462bb52e3eb7528efb7bbe00d94c/src/calls.mjs) 的调用点分析、[MiliAstra-Emulator](https://github.com/KallenKozuki/MiliAstra-Emulator/blob/main/docs/runtime-debugging.md) 的调试示例和 [Interverse](https://github.com/Interverse/miliastra-server-client-ui-converter/blob/9325adfcf7b8ddfa521d3fc6a90058e316d7444d/tests/controls.cjs) 的控件对照。验证用的第三方关卡和模型不随插件分发。

| 内容 | 来源与许可 | 本项目中的使用 |
| --- | --- | --- |
| Lua 5.3.6 | Lua.org, PUC-Rio，[上游](https://www.lua.org)，[MIT](scripts/miliastra/client/runtime/lua/LICENSE) | 界面脚本的执行内核，由 [build.py](scripts/miliastra/client/runtime/lua/build.py) 从官方 v5.3.6 标签编成 WebAssembly 随包 |
| luaparse | Oskar Schöldström，[MIT](vendor/luaparse/LICENSE) | Lua 语法解析器 |
| miliastra-lua-api | haminpants，[上游](https://github.com/haminpants/miliastra-lua-api)，[MIT](vendor/miliastra-lua-api/LICENSE) | 客户端 Lua API 类型注解，供可选的 LuaLS 类型检查使用，界面运行时的接口表 api.json 也由它生成；上游提交及文件校验值见 [SOURCE.json](vendor/miliastra-lua-api/SOURCE.json) |
| miliastra-2d-lua-skill | HarukaTea，[上游](https://github.com/HarukaTea/miliastra-2d-lua-skill)，[MIT](vendor/miliastra-2d-lua-skill/LICENSE) | 界面图片和音效索引（两份压缩表），原样随包，供资源搜索使用；上游提交及文件校验值见 [SOURCE.json](vendor/miliastra-2d-lua-skill/SOURCE.json) |
| UGC-File-Generate-Utils | luern0313，[上游](https://github.com/luern0313/UGC-File-Generate-Utils/tree/fba7c267a3752d3f0108b30020c46868d56acdd5)，[Apache-2.0](references/platform/ugc-file-generate-utils-Apache-2.0.txt) | 方块模板 ID、代表色和尺寸表，转为 [pixel-blocks.json](scripts/pixel-blocks.json) 随包，用于图片转像素方块；颜色匹配和缩放由本项目重写 |
| genshin-miliastra-mcp 素材目录 | 8itlab，[上游](https://github.com/8itlab/genshin-miliastra-mcp)，[MIT](vendor/genshin-miliastra-mcp-models/LICENSE)；基础目录来自 qianxing-format-docs，CC BY 4.0 | 物件模板 ID、名称、分类和尺寸记录，用于查找布景模型；特效、音效、背景音乐和造物动作的编号与名称，供游戏描述按名字引用。均原样随包；上游提交及文件校验值见 [SOURCE.json](vendor/genshin-miliastra-mcp-models/SOURCE.json)，游戏素材权利归米哈游 |
| miliastra-crazyworld-3d-modeling | FurinaWai77，[上游](https://github.com/FurinaWai77/miliastra-crazyworld-3d-modeling)，[GPL-3.0](vendor/miliastra-crazyworld/LICENSE)；内含 geometrize 的 [MIT 声明](vendor/miliastra-crazyworld/licenses) | 白盒建模技能：建模方法、设计指南、实测尺寸和不依赖 Blender 的场景搭建脚本，随包；`scripts/offline_gia` 下三个中文文件名改为英文名，指向它们的链接随之更新，其余原样；未打包 README、测试和大部分展示图。上游提交及文件校验值见 [SOURCE.json](vendor/miliastra-crazyworld/SOURCE.json) |
| 资源检索元数据 | [HarukaTea](https://github.com/HarukaTea/miliastra-2d-lua-skill/tree/e91ff63d3bea163c175f858c6bb6395c2f39483d)，[MIT](vendor/miliastra-2d-lua-skill/LICENSE)；[duduk233](https://github.com/duduk233/miliastra-beyond-simulator/tree/eb1cf19bbcaaae6a20fafa8bb6e274f9c3a9a5d8)，[GPL-3.0-only](LICENSE) | 筛选并转换图标和界面特效的索引字段，供[资源查询](references/platform/resource-catalogue.md)使用。感谢 [duduk233 的音效检索](https://github.com/duduk233/miliastra-sfx-search) 提供 7.3 编号核对依据。没有随包分发音频、贴图或特效素材。 |
| miliastra-search 节点数据 | klee-windtrace，[上游](https://github.com/klee-windtrace/miliastra-search)，[0BSD，含 NodeEditorPack 与 genshin-ts 的 MIT 声明](references/platform/miliastra-search.LICENSE.txt) | 节点编号、名称、端口和枚举，转为 [native-nodes.json](scripts/native-nodes.json) 随包，供查询、编译和审计使用 |

插件读取节点图布局时，字段位置参考了 azkbzxf 的 [miliastra-gil-toolkit](https://github.com/azkbzxf/miliastra-gil-toolkit)（MIT）；读取代码由本项目重写，不再随包。界面素材组的写法参考了 LiuL 的 [Miliastra-image-editor-webui](https://github.com/duduk233/Miliastra-image-editor-webui)（GPL-3.0），圆角矩形、胶囊和多边形的拆法参考了幻萌的 [qianxing-pintu-algorithm](https://github.com/333zzz33364/qianxing-pintu-algorithm)（MIT）；代码同样由本项目重写，不再随包。界面运行时参考了 1475505 的 [miliastra-beyond-simulator](https://github.com/1475505/miliastra-beyond-simulator)（GPL-3.0）的做法和它记录的真机观察，代码由本项目重写，不再随包。

第三方模块的版权、许可证文本及原始头注释保留。GPL 代码使用和分发应遵循其源码及通知义务；参考过一个项目不表示它的所有实现都被打包。依赖版本和原始文件摘要见 [PUBLIC_SOURCES.json](PUBLIC_SOURCES.json)。

## 平台资料来源

| 内容 | 已知来源 | 当前状态 |
| --- | --- | --- |
| 客户端控件 API | [相关官方页面](https://act.mihoyo.com/ys/ugc/tutorial/detail/mhtakr07vej4) | 随包索引记录接口签名、权限和枚举。原整理稿的再分发许可待核，已从新版移出。 |
| 奇匠学院平台资料 | 米哈游；[Miliastra-knowledge](https://github.com/1475505/Miliastra-knowledge) | 随包记录版本、原始链接、校验值、常用规则说明与必要的结构化数据。原文和版本镜像已从新版移出。 |

移出的文件和原校验值见 `excluded_unverified_files`。对第三方资料的许可声明以对应来源为准。 [来源清单](PUBLIC_SOURCES.json)

## 参考研究

感谢以下项目公开 3D 工具、设计资料和验证记录。本轮场景功能由插件独立实现，未随包分发下列研究中的源码或样例。

- Interverse 的 [26 个视角](https://github.com/Interverse/miliastra-3d-model-to-gia/blob/29932424a31e69104a109a94509f330e74866f01/js/editor/picking.js#L143-L163)、[贴图分区](https://github.com/Interverse/miliastra-3d-model-to-gia/blob/29932424a31e69104a109a94509f330e74866f01/engine/convert/pixelperfect.js#L159-L200)、[装饰物变换](https://github.com/Interverse/miliastra-decoration-splitter/blob/11f13de640d1b4cd1698e331cbfb23910a615091/js/gil/split.js#L131-L151)和[轨迹烘焙](https://github.com/Interverse/miliastra-animator/blob/main/js/anim/bake.js)。
- [星构的静态布设对照](https://github.com/Crazyfourrrrrrrrrrr/XingGou/blob/5e05593e1c392c2a65885317111a1fa8425f7854/docs/VALIDATION.md#L3-L17)与 [Ayn1631 的组锚点](https://github.com/Ayn1631/Miliastra-Tools/blob/44db6abd01ac80d135ad3c06b3ea388e879b5b69/miliastra_core/gpt2gia/parents.py#L50-L64)。
- [CGAL 的局部形状检测](https://doc.cgal.org/latest/Shape_detection/index.html)、[meshoptimizer 的简化与属性保护](https://github.com/zeux/meshoptimizer#simplification)及 [Unreal Engine 的分区远景](https://dev.epicgames.com/documentation/unreal-engine/world-partition-hierarchical-level-of-detail-in-unreal-engine)提供了算法与场景组织思路。

内置的[音效与特效图鉴](references/platform/resource-catalogue.md#查询音效特效和界面图片)筛选并归一化了 8itlab 和贡献者采集的面板名称、编号、类别及标示时长。目录保留固定提交、来源与版本依据。随包内容为文字观察，米哈游保留音频、图像和游戏素材的权利。 [上游第三方声明](https://github.com/8itlab/genshin-miliastra-mcp/blob/70470757d6fcb319c5afec13b178c87f2d8d54b3/THIRD_PARTY_NOTICES.md) · [上游 MIT 许可](references/platform/8itlab-MIT.txt)

`native_audit` 的交叉引用提示参考了 [miliastra-search](https://github.com/klee-windtrace/miliastra-search/tree/d264ea5695ae508ed67434a97e761a2f40a8099d) 的规则名称与判定方式，在本插件的原生模型上重新实现。容量取自[奇匠学院编辑项范围限制](https://act.mihoyo.com/ys/ugc/tutorial/detail/mh74ae9fsg8i)，由 [1475505 的 7.3 资料镜像](https://github.com/1475505/Miliastra-knowledge/tree/56d264d3f60229379f0c9e29558a68f59d9b8822/official/guide)复核。感谢 [duduk233（原 1475505）](https://github.com/duduk233/Miliastra-knowledge) 维护资料镜像，用于逐项核对节点表和 Lua 接口。[奇匠学院官网](https://act.mihoyo.com/ys/ugc/tutorial/detail/mhs2w008wf14) 的目录及正文只保留索引元数据和摘要。感谢 klee-windtrace 提供[六份 7.3 国际服样本](https://github.com/klee-windtrace/miliastra-search/tree/21abb15f16f5462bb52e3eb7528efb7bbe00d94c/test/cases)，用于核对新关卡版本字段、部分场景参数与模板编号。未打包上游代码或这些存档。miliastra-search 采用 0BSD 许可。 [上游许可](https://github.com/klee-windtrace/miliastra-search/blob/d264ea5695ae508ed67434a97e761a2f40a8099d/LICENSE) · [本插件实现](scripts/miliastra/native/lint.py)

预览里官方物件的轮廓和颜色（`scripts/scene-model-looks.json`）由 `scripts/model_looks.py` 从 genshin-miliastra-mcp 在编辑器里实拍的物件缩略图量得（[上游目录](https://github.com/8itlab/genshin-miliastra-mcp/tree/70470757d6fcb319c5afec13b178c87f2d8d54b3/src/scene/thumbs)，MIT）。随包的只有每种物件八段宽度和颜色的数值，不含缩略图本身；缩略图和游戏素材的权利归米哈游。

白盒元件 GIA（`scene model`）的记录结构对照了 [miliastra-3d-model-to-gia](https://github.com/Interverse/miliastra-3d-model-to-gia/tree/29932424a31e69104a109a94509f330e74866f01/reference-samples) 公开的编辑器导出样本，以及 [miliastra-crazyworld-3d-modeling](https://github.com/FurinaWai77/miliastra-crazyworld-3d-modeling/tree/98f0f7709376951dde9bfc4ba67ee86de717d7b6) 离线导出器的字段说明（二者均为 GPL-3.0；疯狂世界的建模技能另行随包，见上表）。自定义颜色记录和白盒形状尺寸参考 genshin-miliastra-mcp 的 `shapes.mjs` 与 `shape-render.mjs`（MIT）。插件的写入、回读和软件草图为独立实现，未随包上述代码。

感谢 [genshin-miliastra-mcp](https://github.com/8itlab/genshin-miliastra-mcp)与 [genshin-miliastra-file-format](https://github.com/script-1024/genshin-miliastra-file-format)。本节仅表示研究参考，不声称打包了它们完整的代码或获得额外许可。

## 依赖

Python 依赖按安装器的锁文件安装，适用各自的许可。 [依赖锁](scripts/runtime-requirements.lock)

分发变更、移出条目的原 SHA-256 与许可文件路径由来源清单登记。 [PUBLIC_SOURCES.json](PUBLIC_SOURCES.json) · [上游维护与发行](docs/contributing/maintenance.md)

如需更正署名、来源或许可记录，请通过仓库 Issue 提供对应文件和依据。

## 7.3 资源核对

感谢 xiaomoL444 的[公开素材索引](https://github.com/xiaomoL444/ugc-asset-search-codex-skill)和 duduk233 的[图片目录与界面动效观察](https://github.com/duduk233/miliastra-beyond-simulator/tree/eb1cf19bbcaaae6a20fafa8bb6e274f9c3a9a5d8/studio/docs)。[核对记录](scripts/media-review.json)保留编号、分类、版本标签、尺寸、差异和来源指纹，未打包图片、音视频或上游描述库。人物动作的体型、状态和单次循环秒数取自[奇匠学院动作表](https://act.mihoyo.com/ys/ugc/tutorial/detail/mhtz0294z98y)，经上述 Miliastra-knowledge 镜像逐行复核。
