# 场景外缘与路线地形

在 `miliastra-game/v1` 的 `scene`、独立场景布局或新建关卡的 LEVEL.json 中写 `terrain_layout`。以下布局可用 `produce` 写进新建 GIL，包含一段 920 米的路和一块起点广场。

```json
{
  "schema": "miliastra-game/v1",
  "name": "长路",
  "scene": {
    "terrain_layout": {
      "areas": [{"min_xz_m": [-470, -10], "max_xz_m": [-450, 10]}],
      "routes": [{"points_xz_m": [[-460, 0], [460, 0]], "width_m": 10}]
    },
    "environment": {"terrain": [{"from_m": [-460, 0], "material": "tile"}]}
  },
  "spawn": {"position_m": [-460, 0, 0]}
}
```

- 坐标按世界 X、Z 顺序写，单位为米。面积和路径取并集，按 5 米地格向外取整。沿折线扫过与坐标轴对齐的正方形，边长为 `width_m`。两端各延伸半个路宽，斜向段可能略宽。上例只铺路用 372 格，含广场共 382 格。插件按 1,200 格预算检查，含路宽的外缘须在 ±500 米内。
- 显式布局会取代默认的 20×20 格地面。旧 `map_size` 的轴序和起点不变，不能与 `terrain_layout` 混用。`environment.terrain` 只改已铺的格子。修改地形占地请重新生成到新目录，`game update` 保留已有地形。单独导出 GIA 不含地形。
- `scene_range` 从最终 GIL 核对实体原点、已知白模及其装饰件外缘、玩家出生点和地形。新建关卡可自动扩大至 100、500、1,000 米预设之一。固定 `scene_size_m` 后，已确认越界会报错。自定义范围请在编辑器设置，插件预设不代表平台上限。
- 直线平移检查端点，旋转路径另查每段中点与包围球。仅包围球伸出时在 `uncertain` 标注 `possible_sweep_m`。未知模型、跟随目标或多运动器也会提示。可确定部分未越界但有未决项时为 `partial`，已确认越界为 `outside`。

启用布局后，`terrain-coverage.json` 列出出生位置、各路线中心线的连续地面长度和首处问题坐标。`gap` 表示缺格，`step` 表示高度变化过大，`unknown` 表示水面、斜坡等需要复核。`covered` 仅说明地形覆盖连续。用 `scene_preview` 看占地，用玩法测试的 `walk` 检查脚下支撑、障碍和实际路线。

大范围铺设为实验能力。已做 GIL 回读和离线行走模拟，编辑器导入、保存及实机通行尚未验证。参考官方[关卡设置](https://act.mihoyo.com/ys/ugc/tutorial/detail/mhn9vpia00qc)与[地形说明](https://act.mihoyo.com/ys/ugc/tutorial/detail/mh74ae9fsg8i)。
