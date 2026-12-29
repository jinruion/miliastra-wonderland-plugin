# 用模块和阵列搭建楼群

在[静态场景布局](native-scene.md)里用 `modules` 定义可复用的局部布局，用 `arrays` 决定放在哪里、放几份。下面的 `block.json` 用一块楼板和两根立柱组成一层，再排成 6 栋 3 层的建筑，共 54 个物件。

```json
{
  "schema": 1,
  "version": "7.3",
  "mode": "beyond",
  "modules": {
    "floor": {
      "pivot_m": [0, 0, 0],
      "objects": [
        {"key":"slab","name":"楼板","shape":"cube","position_m":[0,0.1,0],"scale":[8,0.2,6],"solid":true},
        {"key":"west","name":"西柱","shape":"cylinder","position_m":[-3,1.6,0],"scale":[0.5,2.8,0.5]},
        {"key":"east","name":"东柱","shape":"cylinder","position_m":[3,1.6,0],"scale":[0.5,2.8,0.5]}
      ]
    },
    "tower": {
      "arrays": [
        {"key":"level","module":"floor","count":[1,3,1],"spacing_m":[0,3,0]}
      ]
    }
  },
  "arrays": [
    {"key":"block","module":"tower","position_m":[0,0,0],"rotation_deg":[0,90,0],"count":[3,1,2],"spacing_m":[12,0,10]}
  ]
}
```

```text
python scripts/qianxing.py scene build block.json --out block-out
```

打开 `block-out/preview.html` 检查间距。生成的 `scene.json` 已展开，可按 `key` 单独调整。第一栋二层的楼板是 `block.0.0.0.level.0.1.0.slab`。增加行数或层数时，既有坐标对应的键保持不变。保留原始布局便于批量改动。

- 每个模块可以同时含 `objects` 和子阵列 `arrays`。物件可写 `shape`、`template_id` 或引用顶层 `models` 中的 `model`，三选一。主体和零件都无碰撞的布景模型实例可以加 `"placement":"static"` 拆成静态物件。带 `motion` 的对象请单独放在顶层 `objects` 中。
- `position_m` 是首份模块的支点落位，`pivot_m` 是模块内的支点坐标，均默认原点。`rotation_deg` 同时旋转模块和阵列方向。子阵列在父模块内定位，场景 `offset_m` 最后统一应用一次。
- `count` 按局部 X、Y、Z 指定份数，默认各一份。`spacing_m` 是相邻支点的距离，沿重复轴必须非零，可用负数反向排列。各轴的索引从 0 开始。
- 模块不能循环引用，最多嵌套 12 层。局部名称和键限 1–128 字，展开后的键须全场唯一。工具在复制前核算总数，连同已有物件最多 10,000 个。预览前按每个实例的零件数统计总量，全场最多 10 万件。实际编辑器容量和运行负载仍需另测。
