# 把关键帧烘焙成原生运动器

升降平台、转台和机械臂可以直接在[场景布局](native-scene.md)里写动作。插件先把动作压缩为路径，再把同一组路点交给网页预览和关卡运动器。每个独立活动部件都需要自己的模型元件，刚性连接的装饰可以放在同一元件里。

## 单个元件

在 `objects` 中给一个元件实例加 `motion.bake`。下面的升降台用两秒上升，停一秒后按原路返回。

```json
{
  "key": "lift", "name": "升降台", "model": "platform", "position_m": [0, 2, 8],
  "motion": {
    "bake": {
      "loop": "bounce",
      "position_error_m": 0.03,
      "rotation_error_deg": 0.5,
      "frames": [
        {"time_s": 0},
        {"time_s": 1, "position_m": [0, 1, 0], "rotation_deg": [0, 15, 0]},
        {"time_s": 2, "position_m": [0, 2, 0], "rotation_deg": [0, 30, 0]},
        {"time_s": 3, "position_m": [0, 2, 0], "rotation_deg": [0, 30, 0]}
      ]
    }
  }
}
```

- `time_s` 是从开始算起的秒数，至少两帧，从零开始并严格递增。首帧位移和转角必须是零。初始姿态写在物件上。
- 每帧给出相对初始姿态的累计量。位移沿世界轴，旋转沿初始局部轴，按 Z、X、Y 顺序叠加。省略向量表示零，停顿时应重复前一帧的数值。跨一圈时继续写到 360°，不要在 359° 后直接写 0°。
- `loop` 默认为 `once`。往返用 `bounce`，从头再来用 `restart`。首尾姿态不衔接时重新开始会跳变。`motion.active` 默认为 `true`，设为 `false` 后预览保持静止，实际关卡中需要另行触发运动器。
- 原生路径最多 20 段，每段大于 0 秒且不超过 600 秒。单段累计转角控制在 170° 以内。超预算或写入单精度数后超出误差会提示调整，不会截掉尾部动作。

## 多部件机械联动

下面的例子可以独立构建。`models.json` 里一个元件为横臂，另一个为托盘。

```json
{
  "schema": 1,
  "elements": [
    {"key": "rod", "name": "横臂", "parts": [{"shape": "cube", "scale": [2, 0.2, 0.2], "solid": false}]},
    {"key": "tray", "name": "托盘", "parts": [{"shape": "cube", "scale": [1, 0.1, 0.6], "solid": false}]}
  ]
}
```

在 `scene.json` 顶层写 `rigs`。横臂绕自己的左端旋转，托盘跟着右端走，局部反向转动来保持朝向。

```json
{
  "schema": 1, "version": "7.2", "mode": "beyond", "models": "models.json",
  "rigs": [{
    "loop": "bounce",
    "parts": [
      {
        "key": "arm", "name": "横臂", "model": "rod",
        "position_m": [1, 3, 8], "pivot_m": [-1, 0, 0],
        "frames": [{"time_s": 0}, {"time_s": 2, "rotation_deg": [0, 90, 0]}]
      },
      {
        "key": "tip", "name": "托盘", "model": "tray", "parent": "arm",
        "position_m": [1, 0.2, 0], "drive": {"source": "arm", "ratio": -1}
      }
    ]
  }]
}
```

父子顺序不限。根部件的初始位置相对场景，子部件的位置、初始旋转和每帧位移都相对父部件原点及轴向。`pivot_m` 是部件自身坐标中的转轴支点，默认为原点。`drive` 按指定倍数复制来源部件的局部转角，来源必须直接写有 `frames`，不传递位移。不要同时给同一部件写 `drive` 和 `frames`。两者都省略时只跟随父部件。

所有部件共享烘焙时刻、`active` 和循环方式。先结束的轨道保持末帧。静止部件不挂运动器。运动器挂在元件模板上，同一模型的不同摆放需要不同动作时，请分别定义元件并给不同的 key。关卡里各部件独立播放已经算好的世界轨迹，运行时移动父部件不会重算子部件路径。

## 构建与验收

只看预览可运行 `python scripts/qianxing.py scene build scene.json --out scene-out`，打开 `scene-out/preview.html`。`scene-out/rigs.json` 按组和活动部件列出采样数、压缩后路点数、时长和最大误差。保存原始布局，输出的 `scene.json` 已把联动展开为独立路径。

要生成带运动器的关卡，在同目录创建 `level.json` 和 `job.json`。

```json
{"schema": "miliastra-level-spec/v1", "id": "arm", "templates": []}
```

```json
{"schema": 2, "level": {"spec": "level.json"}, "scene": {"spec": "scene.json"}}
```

运行 `python scripts/qianxing.py produce job.json --out result --summary`。使用 `result/level.gil`。单独的模型 GIA 仅带静态几何。`result/scene/motion-readback.json` 记录场景摆放阶段的模板路径、实例副本核对结果，以及单轨烘焙误差。后续节点图或补丁对运动器的改动需另行核对。

默认误差为位置 0.03 米、旋转 0.5°。位置量的是部件原点偏移的直线距离，旋转取未折回的三个欧拉角误差绝对值之和。长臂末端误差可能更大，可以单设一个末端部件来控制。单轨按输入帧之间的直线插值验算。联动在有转动的区间每秒至少取 30 次样、每累计 2° 至少一次，保留所有输入时刻，再和原生精度的路径对照。采样总预算为 100,000 个部件姿态。联动误差仅覆盖采样时刻及写出的路点时刻，不包含碰撞、骨骼蒙皮或客户端计时差异。带初始旋转的运动器仍需在编辑器核对旋转叠加顺序和同步效果。

感谢 [Interverse 的 Miliastra Animator](https://github.com/Interverse/miliastra-animator/blob/main/js/anim/bake.js) 提供把层级动画烘焙成独立轨迹的思路。
