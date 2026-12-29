# 按玩家距离切换近景和远景

一座远处只看得出轮廓的塔，可以把细节和简化版分别做成两个元件。有人走近时，全队看到近景。最后一个玩家走远后，全队换回远景。承重面、门洞碰撞、机关和任务物件始终留在场上。

## 建一个可切换的场景

将下面三个文件放在同一目录。示例用两个零件拼近景，用一个方块做远景。实际项目也可换成完整模型和精简模型。

`models.json`

```json
{
  "schema": 1,
  "elements": [
    {
      "key": "tower", "name": "塔楼",
      "parts": [
        {"shape": "cube", "scale": [2, 6, 2], "solid": false},
        {"shape": "cube", "position_m": [0, 3, 0], "scale": [3, 0.5, 3], "solid": false}
      ]
    },
    {
      "key": "outline", "name": "塔楼轮廓",
      "parts": [{"shape": "cube", "scale": [2, 6, 2], "solid": false}]
    }
  ]
}
```

`scene.json`

```json
{
  "schema": 1, "version": "7.3", "mode": "beyond", "models": "models.json",
  "objects": [
    {"key": "detail", "name": "近塔", "model": "tower", "position_m": [0, 3, 10]},
    {"key": "distant", "name": "远塔", "model": "outline", "position_m": [0, 3, 10]}
  ],
  "regions": [{
    "key": "tower-yard", "center_m": [0, 0, 10], "enter_m": 5, "leave_m": 8,
    "near": ["detail"], "far": ["distant"]
  }]
}
```

`game.json`

```json
{"schema": "miliastra-game/v1", "name": "塔楼分区", "scene": "scene.json"}
```

运行 `python scripts/qianxing.py produce game.json --out tower-output --summary`。生成的 `tower-output/level/level.gil` 包含挂在关卡实体上的服务端节点图。可读源码在 `tower-output/source/logic/rules/regions.py`。使用[游戏描述](../workflows/game.md)才会自动挂载这张图。仅做场景构建、单独导入模型 GIA 或在普通制作任务中只配置关卡和布局，都不会自动切换。场景的初始预览会同时画出两套物件。

## 选取切换范围

- `center_m` 使用最终世界坐标，布局的 `offset_m` 不再叠加到分区中心。检测采用三维球形距离，包括高度。
- `enter_m` 和 `leave_m` 为正数，后者须更大。任一玩家距离小于或等于进入半径时启用近景。保持近景直到所有人都超过离开半径。开局在两半径之间时用远景，无玩家时也用远景。
- `near` 和 `far` 引用布局里的物件 key。至少指定一个近景物件，允许 `"far": []`，表示人走远就收起全部细节。同一物件只能分给一个分区的一档。多个分区的球形范围可以重叠。
- 只用无碰撞的元件实例，宿主和所有零件都要关闭碰撞。普通静态物件、`placement: "static"` 拆分物件、绑定了行为或运动器的元件，以及其他图通过 `native_id` 指定的物件都不能切换。未列入两档的物件常驻。不要在自定义逻辑中另行按数值 GUID 操作这些物件。
- 生成的图在开局移除不需要的一档，此后用 0.5 秒循环定时器检查玩家位置。模拟器在相邻循环之间另计 0.04 秒，实机调度时间需要另测。切换时先按原布设 GUID 创建下一档，再移除上一档。移除会丢弃实例状态，也可能通知其他监听移除事件的图。节点图不会写入第 33 段的实体布设组。

## 用玩家路线回放

把下列内容保存为 `frames.json`，每帧列出所有在场玩家的世界坐标。空数组表示该帧没有玩家。

```json
[
  [[0, 0, 0], [0, 0, 20]],
  [[0, 0, 5], [0, 0, 20]],
  [[0, 0, 0], [0, 0, 17]],
  [[0, 0, 0], [0, 0, 19]],
  []
]
```

运行 `python scripts/qianxing.py scene regions scene.json --frames frames.json --out replay`。在 `replay/switches.json` 中，这五帧依次为远、近、近、远、远。`near_regions` 为启用近景的分区，`active` 只列本次管理的在场物件。`activate` 和 `deactivate` 首帧列初始目标，之后只列变化。连续回放时，让一帧对应一次距离检测。

`scene-load.json` 分别统计全部摆放、常驻和各区的零件数。两档都保存在关卡中，开局会先创建两档。构建体积、开局峰值和切换开销仍需考虑。回放与服务端模拟可核对逻辑，编辑器加载、联机同步、帧率和实际负载需在目标客户端测试。
