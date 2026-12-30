# 原生GIA素材导入

## 浏览资源

`python scripts/qianxing.py assets gallery --out catalogue` 生成离线的 `gallery.html`。可用 `--type model` 或 `--type image` 限制类型，用 `--query` 缩小索引。图册面向 7.3，逐条保留资料来源版本。移动指针可旋转查看基础几何或测量轮廓。通过页面选择本地按编号命名的 PNG、JPEG 或 WebP，重名编号自动跳过。本地图只在当前页面显示。导出的 JSON 是检索清单，不能作为原生写入依据。

## 转换静态图文与动画

```text
python scripts/qianxing.py assets ui-convert group.gia --to client-control --out client
python scripts/qianxing.py assets ui-convert client/asset.gia --to asset-group --out group
python scripts/qianxing.py assets ui-convert group/asset.gia --to server-control --out server
```

三个目标格式可双向转换，输出 `asset.gia`。支持多个同格式的单层组，图片、文本与普通动画需居中锚定。跨组共享子控件、重复编号或缺失引用会中止整包。跨客户端边界时反转控件顺序，按四种设备分别换算位移。转到服务端时父级位移会并入子级，往返后父级结构可能不同。回读检查控件编号、顺序、图文属性、遮罩、设备布局及模式。服务端控件模板无法保留遮罩，需要明确指定 `--drop-mask`，报告会保留丢失提示。普通动画保留资源号与播放设置。标准全屏动画和独立动画模板支持服务端与客户端互转，无法直接转为素材组。动画资源本身需要在目标环境可用。不转换脚本、嵌套层级、未知图片设置或非默认父级旋转与缩放。静态回读通过后仍需编辑器确认外观。

## 核对界面格式

```text
python scripts/qianxing.py assets ui-check group.gia --to server-control
python scripts/qianxing.py assets ui-check group.gia --to client-control --after client.gia
python scripts/qianxing.py assets ui-check client.gia --repair-from verified.gia --out repaired
```

支持一组或多组同格式的素材组 `asset-group`、服务端控件模板 `server-control` 和客户端控件模板 `client-control`。第一条预检父子引用、编号、顺序和遮罩开关，发现转服务端模板会丢失遮罩时返回失败。第二条核对已转换的两个文件，先核对根顺序，再在每组内按是否跨越客户端边界决定是否反转子控件顺序。存在父变换时 `flatten_parent` 提醒核对位置。检查不会修改文件，不验证像素效果、变换数值、动画或嵌套组。

`conversion_issues` 列出各个受阻控件的编号、名称、组件与原因。指定 `--to` 后，存在不兼容项时检查失败。只有客户端图片组件 96 仅含字段 501、502、503 且 501 为 1 时，才可用 `--repair-from` 显式提供对应的正常版本。参考文件必须能转换并回读，同名、同资源、同颜色的图片必须给出唯一一致的参考值。工具不推断 501 的含义，只恢复匹配的图片设置，再检查全部控件。遇到歧义或其他不兼容项则不输出。成功时另存 `repaired/asset.gia`。

`assets gia-mode` 可在经典与超限两种模式之间转换已有 GIA，做法参考 Miliastra-toolbox-primitive-shape。两种模式只差顶层的模式标记，工具转换后回读，确认其余内容不变；已是目标模式时原样写出。

```text
python scripts/qianxing.py assets gia-mode SOURCE.gia --to classic --out NEW_DIRECTORY
```

原生素材导入由 `scripts/miliastra/native/assets.py` 实现，支持经过校准的矩形装饰结构。导入依赖 Python 和 Pillow，无需启动 GE 或其他外部进程。

```text
python scripts/qianxing.py assets import-gia SOURCE.gia --spec IMPORT.json --out NEW_DIRECTORY
```

`IMPORT.json` 使用 `schema=2`，`projection` 固定为 `xy_x90`。`unit` 为源坐标中的网格单位，`max_controls` 为每项素材的实际控件预算。可选的 `names` 列出准确名称，`anchor` 指定锚点。当前校准覆盖模板 10009001 中绕 X 轴旋转 −90 度的 XY 平面矩形。其他旋转或图元的转换需要新的校准样本。

导入时读取元件和依赖，检查位置、尺寸、颜色和网格。`primitives` 保留原始图元的资源 ID、完整位置、旋转、缩放、ARGB 和深度层。同一素材默认必须共面。包含多个深度时，在 `layers` 中按从后到前的顺序显式列出，如 `[-2,3]`。实际深度必须出现在列表中，列表项须为互不重复的有限数值。工具跳过未使用的声明层。法向缩放仍须为 1。不同深度共享网格和原点，矩形只在同层内合并，`max_controls` 检查全部图层的控件总数。

`data.layers` 记录每层的 `depth`、从 1 开始的 `first_rect` 和 `rect_count`。`rects` 与 `palette` 按声明顺序排列，Lua 保留相同结构。多层素材的 `plane_z` 和 `source_anchor.world` 的 Z 值为 `null`，各层深度见 `primitives` 和 `data.layers`。运行时按声明的顺序创建和叠放控件。软件预览按 RGBA 的 Alpha 通道合成，宿主如何混合透明像素和处理遮挡仍待验证。

同层同色不透明矩形可无损行程合并；不同颜色重叠或半透明同色重叠明确拒绝，避免合并改变透明叠加。重叠图元须具有不同且显式排序的深度，不能人为修改源深度掩盖歧义。未知依赖、重复名称、错误尺寸和超预算拒绝整个输出。

产物包含 `catalog.json`，以及每项素材的 `asset.json`、`data.lua`、`preview.png` 和来源及参数清单。数据坐标以网格左上像素为原点，`world_origin` 和 `unit` 用于换算回源坐标。`preview.png` 是软件重建结果。按需加载、矩形容量统计和引用保护见 [runtime-assets](runtime-assets.md)。`algorithms.cache` 提供通用的按项缓存。角色目录和别名由项目提供。

source_anchor保留源坐标原点在导入网格的位置；anchor是调用方指定的运行锚点。无损检查要求网格重建的中心与尺寸还原为完全相同的源float32，颜色保持原ARGB字节。额外未知图元组件拒绝处理。负例包括丢失依赖、未声明深度、偏离网格、额外旋转、同层不同颜色/半透明重叠或法向缩放，均拒绝输出。

接入点为produce schema 2的assets项：{name,kind:gia,source,spec}。数据进入现有素材／动画／客户端能力，GIL挂载仍需真实模板。验证覆盖两种尺寸、颜色精确保留、依赖缺失及不支持投影。

`test_native_asset_layers` 覆盖两套尺寸和相反图层顺序，核对原始深度、`produce` 产物的来源和透明预览的像素。还检查缺失或重复的深度、总容量上限，以及同层半透明图元重叠时报错。其他空间投影、旋转和宿主图层顺序需要单独验证。
