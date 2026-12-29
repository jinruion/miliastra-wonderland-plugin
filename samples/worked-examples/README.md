# 四个可生成的 7.3 玩法示例

在插件根目录运行。每次为 `--out` 指定未使用的目录。以下命令生成限时玩法，再把成品读回为可检查的记录。

```text
python scripts/qianxing.py produce samples/worked-examples/timed-trigger/game.json --out timed-demo
python scripts/qianxing.py game read timed-demo/level/level.gil --out timed-read
```

换用下表任一 `game.json` 即可生成对应关卡。生成目录中的 `level/level.gil` 是成品，`level/trial.json` 是离线试玩报告。读回目录中的 `source/records` 存放按类别拆开的配置。除了限时玩法，其余三个示例只演示单个机制，试玩报告会提醒没有结算条件。

| 示例 | 可以查看的效果 | 本地验证 |
| --- | --- | --- |
| [双岸集结](multiplayer/game.json) | 2 至 16 人，奇偶编号分到两队，共享两处出生点。营地复苏点初始可用，前哨优先级更高，留给后续规则激活。 | 读回人数、阵营和点位，模拟 16 人加入。出生点对两个队伍都开放，编辑器的分配顺序需联机核对。 |
| [山间升降台](moving-platform/game.json) | 碰撞开启的升降台起步等待 2 秒，3 秒升高 3 米，停靠后原路返回。 | 核对模板和实例的运动器，按路线检查第 1、6、13 秒的高度。 |
| [八秒踏印](timed-trigger/game.json) | 在 8 秒内走上前方的石印。触发一次后关闭触发区，倒计时结束时按个人印记结算。 | 两条路线分别走到石印和原地等待，验证胜利和失败。 |
| [点亮航灯](client-button/game.json) | [客户端脚本](client-button/lamp.lua) 创建居中的灯光开关。单击点亮，再点一次熄灭。 | 从成品 GIL 加载脚本，检查 1600 × 900 画布上的命中目标、点空白处不变和两次切换后的文字。结果见 `level/screen/screen.json`。 |

## 在编辑器中验收升降台

离线模拟能核对运动和碰撞配置，尚未模拟玩家在运行中的台面上随行。用编辑器试玩时按以下步骤核对。

1. 角色出生在台面前方。等台面回到底层，从地面走到台面中央，确认能站稳。
2. 松开方向键，观察角色能否随平台升高 3 米，停靠时是否滑落或穿透。向前走到上层站台，再反向搭乘回到底层。
3. 按[官方关卡设置](https://act.mihoyo.com/ys/ugc/tutorial/detail/mhn9vpia00qc)的建议，可在地形设置中开启「减少地块缝隙概率」后复测。示例没有代写该开关。依赖射线检测的玩法还要核对命中精度。

源码仓库可用 `python -m unittest discover -s scripts -p test_worked_examples.py` 复跑四例。上述结果只覆盖文件生成、读回和本地模拟。
