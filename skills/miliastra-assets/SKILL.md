---
name: miliastra-assets
description: "为原神千星奇域（UGC）将 PNG 或 GEIMG 转成界面图元及拟 L2D 动画，比较画质和控件数，生成挂载 Lua。"
---

- 大图或细线优先用 `detail` 试算，在原图上圈定视觉重点，对照同预算的整图和局部效果。多层图片可按层设置 `weight`。见[保留局部细节](../../references/assets/image-to-primitives.md#保留局部细节)。
- 若有文本框模板，用 `asset_fit` 试算[整图彩色文本行](../../references/assets/asset-fit.md#整图彩色文本行)。比较挂载预览、实际网格、控件数、脚本和展开字节数。若预算内仍丢失关键笔画或轮廓，指出具体差异，再由创作者决定简化还是换图。
- 结果分别说明实际控件数、软件预览和已执行的检查；游戏内显示与设备性能以实测为准。
