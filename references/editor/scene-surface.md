# 贴图保色与局部曲面

[scene fit](native-scene.md#将三维模型拟合成元件) 的这两个选项可以单独或一起用于静态 OBJ、GLB 装饰。碰撞保持 `auto` 或 `none`。需要承重时请另做碰撞模型。两项都不能与 `--native-match` 一起使用。

```text
python scripts/qianxing.py scene fit sign.glb --out sign-fit --surface-colors
python scripts/qianxing.py scene fit housing.obj --out housing-fit --obj-materials --surface-colors --local-curves
```

## 贴图和封闭模型

`--surface-colors` 适合标牌、旗面和色块分明的外壳。

- 开放贴图面按 UV 的纹素边界分区。矩形平面有统一、正交的 UV 映射时，相邻同色区域拼成薄板。其他面按三角形裁剪，保留缺角和开口。顶点颜色渐变按裁剪区域中心近似。增加 `--resolution` 不会提高这类分区的清晰度。
- GLB 的 `OPAQUE` 忽略透明通道，`MASK` 按 `alphaCutoff` 留空，默认 0.5。OBJ 需要 `--obj-materials`，按 `map_Kd` 的 PNG 透明通道以 0.5 切分。有遮罩的封闭分量也用薄板，避免把孔填实。半透明混合、单独的透明度贴图和透明度因子请先烘焙成二值遮罩。
- 多色实心网格按采样格保留所有邻空气面的颜色，包括孔壁。只有六面都被包围的格子可以统一颜色，而且必须节省零件。网格仍然实心，拆开后可能露出灰色。网格质量指标以统一颜色后的格子为基准。
- 在报告的 `mesh` 中看 `uv_triangles`、`uv_parts` 和 `interior_recolored_cells`。UV 分区最多检查 100 万个纹素区间组合，重复和跨面使用也计入。超出工作量或零件预算时，先减少纹理重复、尺寸或色阶。

## 连在底座上的圆柱和圆锥

`--local-curves` 需要 `--strategy auto` 和正的 `--tolerance`。整件识别后，继续寻找焊在平面上的单色圆柱或圆锥。检查接缝、封盖、法向和弦高误差（最多 4%），把底座重新封闭后再识别或采样。附件和底座合并计入预算。

只处理无贴图、封闭、绕序一致且没有贯穿孔的分量。盲孔、缺面、跨色附件和不确定的接缝留给常规拟合。报告的 `mesh.local_curves` 为拆出的曲面数。`local_triangles` 和 `restored_triangles` 分别表示拆出的三角面数和补回底座的面数。请在预览和编辑器中检查接缝及薄板厚度。
