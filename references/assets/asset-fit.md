# 分层图片和挂载脚本

`assets fit` 把一张图片或一组图层拆成界面控件，生成可直接挂到客户端容器的 Lua，图层还能各自平移。只想在界面上放一张图时，在游戏描述里写 [`picture`](../workflows/game-systems.md#图片) 更直接。

```text
python scripts/qianxing.py assets fit icon.png --spec fit.json --out NEW_DIRECTORY
python scripts/qianxing.py assets fit layers.json --spec fit.json --preview --out NEW_DIRECTORY
```

```json
{"schema": 2, "max_controls": 48, "mount": {"template_index": 1073744001, "width": 144, "height": 144}}
```

| 字段 | 作用 |
| --- | --- |
| `max_controls` | 整张素材最多新增多少个控件，默认 120。先扣除同屏已有控件和交互预留。[预算与计数范围](image-to-primitives.md#界面还容得下多少个控件) |
| `max_total_controls` | 同时填写时，`max_controls` 限制每层，它限制整张素材。 |
| `detail` | 所有待拟合图片的[工作长边与精修区域](image-to-primitives.md#保留局部细节)。图片层自己的设置会替换整份默认值。 |
| `mount` | 挂载用的图片模板、容器和显示宽高，见[下文](#生成可挂载的-lua-和软件预览)。 |
| `motion` | 图层的平移轨道。[写法](animation.md#图层平移关键帧) |
| `gia`、`gia_mode` | `gia` 为 `true` 时每层另存一份界面素材组 GIA，`gia_mode` 可选 `classic`。 |

图片先看能否在预算内用像素矩形完整还原，不能时用旋转的矩形、椭圆和三角形拼出来，拼法和 [`shapes-N` 候选](image-to-primitives.md#单张素材的命令行)相同。同一张图和同一份配置每次结果一致。`catalog.json` 列出每层的控件数和 `error`，后者是归一化预乘 RGBA 均方误差，值越小越接近原图。对画面不满意时提高预算或把细节拆成单独一层。

## 图层

```json
{"schema": 1, "layers": [
  {"name": "base", "source": "base.png"},
  {"name": "badge", "source": "badge.json"},
  {"name": "glint", "source": "glint.json", "canvas": [32, 32]}]}
```

先写的在下层。文件相对清单所在目录，且不能越出该目录。每层是下面之一：

- **图片**：和单张图一样拆成图元。
- **图形 JSON**：[图形文件](image-to-primitives.md#图形文件)或[基础图形](image-to-primitives.md#无需位图的基础图形)，每个图形原样变成控件，不含文字和 `mask`。
- **GEIMG 图元**：顶层写 `"format":"geimg-shapes"`、`"format_version":1`、`"space":"source_image_pixels"` 和最多 10,000 项的 `shapes`，可另写与项数一致的 `count`。每项的 `t` 为 `circle`（`x`、`y`、`r`）、`ellipse` 或 `line`（`x`、`y`、`rx`、`ry`、`a`），`rgba` 是四个 0 到 255 的整数，角度 `a` 用弧度。清单里的 `canvas` 写导出时的源图宽高。[分层动画样例](../../samples/creator-demos/png/beacon-motion/layers.json)
- **彩色文本行**：图片或基础图形加 `"render":"rgba-rows"`，用文本框按行绘制，需要在 `mount.textbox_template_index` 填文本框模板索引。底图按显示尺寸编码，其他图层和轨道仍用原图坐标。`mount.max_bytes` 限制每个文本框的 UTF-8 字节数。字形以挂载截图为准。[翠鸟分层清单](../../samples/creator-demos/png/kingfisher-layers.json)

- **整图彩色文本行**：加 `"render":"indexed-rows"`，用文本框逐行绘制，可按可用控件数降低采样分辨率。[用法和代价](#整图彩色文本行)

挂载时各层画布大小相同。先从总预算扣除图形、固定的 `rgba-rows` 文本行和运动容器，再给每个非空图片层和 `indexed-rows` 层至少一个控件。其余控件按这些层的 `weight` 分配，默认 1，可填正数。达到单层上限后，其他层继续分配。完全透明的图片层不占控件。两层以上的叠放效果看顶层 `preview.png`。

例如让指针在表盘上独立移动，可以给指针和表盘各准备一张透明背景的 512 × 512 图片，清单这样写：

```json
{"schema":1,"layers":[
  {"name":"dial","source":"dial.png","weight":3,"detail":{"regions":[[192,16,128,80,3]]}},
  {"name":"pointer","source":"pointer.png","weight":1,"detail":{}}
]}
```

用 `motion.tracks.pointer` 单独配置指针位移。看 `catalog.json` 中每层的 `allocated_controls` 与实际 `controls`，再检查刻度所在区域的 `region_errors`。只有使用图元拟合的位图层能单独设 `detail`。

当一个图片层需要超过 1,000 个图元时，填写 `mount` 并关闭 `gia`。在这种客户端挂载方式下，分到超过 1,000 个控件的图片会自动使用高精度拟合。单屏总量仍受 10,000 个控件限制，需事先扣除已有界面与挂载根节点。先用较小预算确认构图，再在目标设备上检查首次加载和动画帧率。

## 整图彩色文本行

纹理复杂或需要保留细线时，可用文本框模板逐行绘制整张图片。只生成客户端脚本，不输出 GIA。分层清单例如

```json
{"schema":1,"layers":[{"name":"dial","source":"dial.png","render":"indexed-rows","tolerance":4}]}
```

把清单交给 `asset_fit` 或 `assets fit`，配置沿用图片挂载格式，另填文本框模板。下面的两个索引需换成关卡里的实际值。

```json
{"schema":2,"max_controls":800,"mount":{"template_index":101,"textbox_template_index":102,"width":480,"height":320,"max_bytes":4096}}
```

- 工具在 1,048,576 个采样像素以内按显示尺寸试算。每个框最多 `columns` 列（默认 512，范围 1–512），同时受 `mount.max_bytes` 限制，默认含颜色标签共 4096 个 UTF-8 字节。控件不足时近似搜索更小的等比网格。看 `catalog.json` 的 `grid_size` 确认是否缩小。
- `tolerance` 是合并相邻颜色时每个 RGB 通道相对采样值允许的最大差值，范围 0–32，默认 4。透明度单独保留。设为 0 可保留网格颜色，显示缩放、字体和字形抗锯齿仍会改变画面。
- 重复色段可在 Lua 中共用索引。重复较少时直接保存连续色段。查看 `mount.lua_utf8_bytes` 和 `mount.text_utf8_bytes`，分别衡量脚本和启动时展开的文本。控件少也可能产生大量文字，先检查加载、内存和帧率。
- 用 `preview=true` 检查挂载后的最后一列和行间接缝。`indexed-rows` 用 28 号字，默认字距 20，`rgba-rows` 用 32 号字，默认字距 23。游戏字体不同时，单一文本模式可用 `mount.glyph_advance` 指定该字号的实测字距（1–64）。两种模式混用时保留各自的默认值。
- 指定字距后，挂载脚本会在生成的行控件名末尾加上如 `[mw-row:32]` 的标记，软件预览和浏览器试玩都据此绘制。旧版自定义字距脚本需要重新生成才能带上标记。游戏内请按实际字体核对。

## 用彩色文本行补一小块纹理

如果表盘刻度仍然模糊，在清单里紧跟表盘加一层，引用同一张图。下面这层只用文本框画原图左上角起算的 128 × 80 区域，保留它在表盘上的位置。

```json
{"name":"ticks","source":"dial.png","render":"rgba-rows","region":[192,16,128,80]}
```

在 `mount` 另填 `textbox_template_index`。文本框按显示尺寸计数并优先扣除，底图使用剩余预算。单个文本区域最多 65,536 个显示像素，整张文本层画布最多 1,048,576 个像素。区域用 `[左, 上, 宽, 高]`，不填则绘制全图。叠加在已有底图上时，建议选不透明区域，避免半透明颜色重复叠加。底图若有位移，给补绘层配置相同轨道。

比较 `catalog.json` 的文本字节数和控件数。用 `--preview` 看挂载脚本实际绘制的字行边缘，最后在游戏内确认字体、接缝和加载开销。

## 生成可挂载的 Lua 和软件预览

用当前关卡已有的客户端容器和可着色的白色实心图片模板。脚本创建控件后把图片换成平台自带的矩形、椭圆、三角形等图案，模板本身只需要一个图片根控件。

```json
{"mount":{"gil":"level.gil","sha256":"工程检查返回的关卡摘要","template":"MarkerRect","control":"CheckpointMarker","width":144,"height":144}}
```

关卡路径相对配置文件，`sha256` 来自工程检查，`template` 和 `control` 用准确名称或整数标识。工具从 GIL 回读模板索引和容器，遇到同名目标或无法回读的关联时请求准确标识。宽高是显示框的设计单位，画面等比居中。没有关卡文件时可写 `mount: {template_index, width, height}`。

配置了 `mount` 时生成 `mounted.lua`。设置 `preview=true`（CLI 用 `--preview`）可看到该脚本在软件环境中绘制的成品，动画取一个时刻的画面，截图位置在 `asset_preview.screenshot`。需写入 GIL 时，把 `catalog.json` 和 Lua 交给 [GIL 挂载计划](../gil/native-authoring.md#将生成的-lua-挂到现有关卡)，审阅后另存。软件预览和回读不能代替关卡里的实际画面，挂载后核对位置、颜色和帧率。

制作任务可在 `assets` 中添加 `{"name":"icon","kind":"fit","source":"icon.png","spec":"fit.json"}`，结果保存到 `fitted-assets/icon`，控件数和各层误差写在 `evidence.fitted_software_preview`。便携交付会收集分层清单和图片，重建按 [执行确认](../workflows/portable-delivery.md) 操作。
