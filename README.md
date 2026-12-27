<div align="center">

<img src="assets/icon.svg" width="96" height="96" alt="">

# 千星奇域开发插件

**面向原神「千星奇域」创作者的 AI 辅助开发插件工具** · [插件官网](https://savormundane.github.io/miliastra-wonderland-plugin/)

语言：**简体中文** | [English](README.en.md)

[![最新版本](https://img.shields.io/github/v/release/savormundane/miliastra-wonderland-plugin?label=版本)](https://github.com/savormundane/miliastra-wonderland-plugin/releases/latest) [![npm](https://img.shields.io/npm/v/dsh-miliastra-wonderland?label=DSH%20包)](https://www.npmjs.com/package/dsh-miliastra-wonderland) [![许可证](https://img.shields.io/badge/许可证-GPL--3.0-blue)](LICENSE) [![推荐平台](https://img.shields.io/badge/推荐平台-Windows%20x64-lightgrey)](docs/installation.md#运行要求)

</div>

Miliastra Wonderland 是面向原神「千星奇域」创作者的非官方 AI 开发插件工具，开源免费，可在 ChatGPT/Codex、Claude、DeepSeek Harness（DSH）及其他兼容 Agent Plugins 的客户端中使用。告诉 AI 玩家要做什么，后续直接说你想改的地方。AI 在已授权的工程里制作、检查并另存副本。

> [!TIP]
> **第一次接触？** [插件官网](https://savormundane.github.io/miliastra-wonderland-plugin/)有一步一步的安装说明、跟做教程、[名词解释](https://savormundane.github.io/miliastra-wonderland-plugin/glossary.html)和[常见问题](https://savormundane.github.io/miliastra-wonderland-plugin/faq.html)，不需要编程基础。
>
> **做好了作品？** 希望帮助插件改进和帮助其他创作者开发，欢迎分享你的关卡、资产和节点图（GIL、GIA文件）到[社区资产库](https://savormundane.github.io/miliastra-wonderland-hub/share.html)。

[快速开始](#快速开始) · [安装](#安装) · [可以做什么](#可以做什么) · [更多文档](#更多文档) · [插件官网](https://savormundane.github.io/miliastra-wonderland-plugin/)

## 快速开始

先[装好插件](#安装)，打开一个空文件夹或已有作品所在的文件夹，直接说想做什么，或者哪里不对。

> 做一个三分钟的双人夺旗，抢到对方的旗子跑回家得一分。

试过以后，想改哪里接着说，每次改动都会另存一份。[跟着教程做](samples/creator-demos/README.md) · [试玩与反馈](references/workflows/playtest-recording.md)

## 安装

插件支持 **Agent Plugins、Claude、DSH** 三种协议。 [协议与客户端](docs/installation.md#安装协议与客户端)

| 客户端 | 市场安装 |
| --- | --- |
| ChatGPT/Codex/Claude | 在「插件 → 添加市场」输入 `savormundane/miliastra-wonderland-plugin` |
| DeepSeek Harness | 在「插件 → 添加插件」输入 `dsh-miliastra-wonderland` |
| Agent Plugins | 在支持 GitHub 市场的客户端添加 `savormundane/miliastra-wonderland-plugin`，或导入 [ZIP](https://github.com/savormundane/miliastra-wonderland-plugin/releases/latest) 安装 |

**其他安装方式**。[本地安装](docs/installation.md#本地安装) · [CLI 安装](docs/installation.md#cli-安装)

Windows x64 提供最完整的体验。云端 Linux 等环境也可用于开发。 [运行要求](docs/installation.md#运行要求) · [安装自检](docs/installation.md#安装自检)

**当前版本 `1.8.1`**。 [发行与下载](https://github.com/savormundane/miliastra-wonderland-plugin/releases/tag/v1.8.1) · [版本记录](CHANGELOG.md)

## 可以做什么

| Skill | 适用任务 |
| --- | --- |
| [Miliastra Editor](skills/miliastra-editor/SKILL.md) | 查平台规则、客户端 Lua API，以及模型、模板、音效和特效资源；定位工程里的对象；从一句话做出可试玩的原型；编写和检查界面 Lua，在浏览器里试玩；搭建静态布景。 |
| [Miliastra Graph Code](skills/miliastra-graph-code/SKILL.md) | 查节点签名、端口和事件；编写和检查服务端、客户端节点图及复合节点，编译成 GIA；需要时挂进已有关卡。 |
| [Miliastra GIL](skills/miliastra-gil/SKILL.md) | 查看关卡 GIL 和资源 GIA 里的对象、变量和引用；审计类型、引用和编辑器上限；比较两个版本的差异；把节点图、脚本和界面接进已有关卡，审阅修改计划后另存副本并核对。 |
| [Miliastra Assets](skills/miliastra-assets/SKILL.md) | 把 PNG 或 GEIMG 图层做成界面图标和拟 L2D 分层动画；按控件预算比较画质和控件数；预览效果，生成可挂载的 Lua。 |

| 二维：图片拼成界面图标 | 三维：白盒拼成机甲 |
| --- | --- |
| [![同一枚翠鸟胸针的三种做法。左为 3350 个矩形逐像素还原，中为 240 个旋转图元拟合，右为 115 个文本框运行挂载脚本的素材预览。下排放大同一处羽翼。](samples/creator-demos/png/kingfisher-comparison.png)](samples/creator-demos/png/README.md#翠鸟胸针) | [![同一台原创机甲的三张插件三维预览。左为按部件拆开的 994 个白盒零件，中为拼成一个元件的整机，拄灯戟、举盾，右为头胸近景，斜面装甲由三棱柱和长方体拼出。](samples/creator-demos/mech/preview.png)](samples/creator-demos/mech/README.md) |

[从翠鸟原图做到翼缘动画](samples/creator-demos/png/README.md#翠鸟胸针) · [用白盒拼一台机甲](samples/creator-demos/mech/README.md) · [审阅并另存 GIL](samples/creator-demos/gil/README.md#审阅并另存) · [排查 Lua 报错](samples/creator-demos/lua/README.md)

## 参与项目

插件想做什么、不做什么，见[构想](VISION.md)。

- 分享做法、交流项目经验或提出新想法。[交流与建议](https://github.com/savormundane/miliastra-wonderland-plugin/discussions)
- 遇到报错、结果不符或资料有误，附上插件版本和能复现问题的步骤。[反馈问题](https://github.com/savormundane/miliastra-wonderland-plugin/issues/new/choose)
- 欢迎补充平台资料、制作公开样例、纠正文档或提交代码。[参与贡献](.github/CONTRIBUTING.md)
- 发现安全问题，可以通过私密渠道报告。[安全问题报告](.github/SECURITY.md)

## 更多文档

- **新手入门**。一步一步的安装说明、跟做教程、名词解释和常见问题。[插件官网](https://savormundane.github.io/miliastra-wonderland-plugin/) · [常见问题](https://savormundane.github.io/miliastra-wonderland-plugin/faq.html)
- **使用文档**。安装、排错、工程绑定、MCP 和终端工具。[文档目录](docs/README.md)
- **工作原理**。插件由哪几部分组成，改关卡时怎样避免写坏原文件，工具能验证到哪一层，MCP 工具一览。[工作原理](docs/how-it-works.md)
- **教程与样例**。跟做月亮棋、关卡审阅、Lua 排错或图片转图元。[教程目录](samples/creator-demos/README.md)
- **技术参考**。平台资料来源、文件格式、工具流程和验证范围。[参考目录](references/README.md)

## 致谢

**3D 场景与动画**

- 感谢 Interverse 分享[多视角与贴图处理](https://github.com/Interverse/miliastra-3d-model-to-gia)、[装饰拆分](https://github.com/Interverse/miliastra-decoration-splitter)和[动画烘焙](https://github.com/Interverse/miliastra-animator)的做法。
- 感谢[星构](https://github.com/Crazyfourrrrrrrrrrr/XingGou)记录静态布设的验证过程，感谢 [Miliastra-Tools](https://github.com/Ayn1631/Miliastra-Tools)展示整组锚点的处理。[研究参考](THIRD_PARTY_NOTICES.md#参考研究)

**平台资料**

- 感谢 Miliastra-knowledge 整理平台资料。[Miliastra-knowledge](https://github.com/1475505/Miliastra-knowledge)
- 感谢 miliastra-search 整理节点的编号、端口和枚举资料。[miliastra-search](https://github.com/klee-windtrace/miliastra-search)
- 感谢 miliastra-lua-api 整理客户端 Lua 的 API 类型注解，界面运行时的接口表由它生成。[miliastra-lua-api](https://github.com/haminpants/miliastra-lua-api)

**素材与样例**

- 感谢 genshin-miliastra-mcp 整理音效、特效资料和场景样例。[genshin-miliastra-mcp](https://github.com/8itlab/genshin-miliastra-mcp)
- 感谢 miliastra-2d-lua-skill 整理界面图片和音效索引。[miliastra-2d-lua-skill](https://github.com/HarukaTea/miliastra-2d-lua-skill)

**文件格式与生成**

- 感谢 miliastra-crazyworld-3d-modeling 提供白盒建模方法、设计指南和实测尺寸，并公开白盒元件 GIA 的字段说明。[miliastra-crazyworld-3d-modeling](https://github.com/FurinaWai77/miliastra-crazyworld-3d-modeling)
- 感谢 UGC-File-Generate-Utils 分享用代码生成 GIA、GIL 文件的工具。[UGC-File-Generate-Utils](https://github.com/luern0313/UGC-File-Generate-Utils)

<details>
<summary>历史参考&灵感来源</summary>

**节点图与模拟**

- 感谢 Ayaya_Miliastra_Editor 为节点图工具链打下基础，Graph Code 的写法参考了它。[Ayaya_Miliastra_Editor](https://github.com/AyayaXiaowang/Ayaya_Miliastra_Editor)
- 感谢 miliastra-beyond-simulator 曾为插件提供离线模拟和界面预览，现在的界面运行时参考了它的做法和真机观察记录。[miliastra-beyond-simulator](https://github.com/1475505/miliastra-beyond-simulator)

**素材与样例**

- 感谢没空放肆分享 GEIMG 的图元处理资料和拟 L2D 案例，插件可以直接导入 GEIMG 导出的图元。[GEIMG Wiki](https://docs.lumkfs.cn/GEIMG-WIKI/)

**文件格式与生成**

- 感谢 genshin-miliastra-file-format 整理千星奇域导出文件的二进制格式。[genshin-miliastra-file-format](https://github.com/script-1024/genshin-miliastra-file-format)
- 感谢 miliastra-gil-toolkit 公开 GIL 内嵌脚本和节点图的读法。[miliastra-gil-toolkit](https://github.com/azkbzxf/miliastra-gil-toolkit)
- 感谢 Miliastra-image-editor-webui 公开界面素材组 GIA 的写法。[Miliastra-image-editor-webui](https://github.com/duduk233/Miliastra-image-editor-webui)
- 感谢 qianxing-pintu-algorithm 分享把圆角矩形、胶囊和多边形拆成基础图形的思路。[qianxing-pintu-algorithm](https://github.com/333zzz33364/qianxing-pintu-algorithm)
- 感谢 Miliastra-toolbox-primitive-shape 分享经典与超限模式 GIA 的转换方法。[Miliastra-toolbox-primitive-shape](https://github.com/duduk233/Miliastra-toolbox-primitive-shape)
- 感谢 XingGou 分享静态 GIA 和坐标转换的研究。[XingGou](https://github.com/Crazyfourrrrrrrrrrr/XingGou)
- 感谢 Miliastra-Tools 分享白盒枢轴的做法。[Miliastra-Tools](https://github.com/Ayn1631/Miliastra-Tools)
- 感谢 miliastra-3d-model-to-gia 公开编辑器导出的元件 GIA 样本。[miliastra-3d-model-to-gia](https://github.com/Interverse/miliastra-3d-model-to-gia)

</details>

## 许可证

本项目是社区维护的非官方插件，插件本身免费。自有代码采用 GPL-3.0-only。随包的第三方代码、资料和素材保留各自的权利与许可。

[许可证](LICENSE) · [来源清单](PUBLIC_SOURCES.json) · [第三方声明](THIRD_PARTY_NOTICES.md)
