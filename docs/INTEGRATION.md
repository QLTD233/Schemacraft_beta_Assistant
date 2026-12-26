# 接入自动化脚本（集成指南）

本仓库**只做寻路内核**，不接触游戏。它刻意留出了两个接缝，让未来的截图脚本可以
用很小的适配层接上：

```
 游戏窗口 ──截图──▶ [感知 perception] ──Observation──▶ [本仓库 planner] ──决策──▶ [执行 actuator] ──点击──▶ 游戏窗口
```

* **感知**：把一帧画面变成 `Observation`（节点、边、当前位、骰子、剩余次数、蓝色可达集）。
* **决策**：本仓库的 `SafePolicy`（或你自己的策略）读 `Observation`，返回要落的节点 id。
* **执行**：按节点坐标点击、投掷，然后等动画/弹窗结束。

## 1. 数据契约：`Observation`

策略只认这一个对象（`schemacraft_assistant.model.observation.Observation`）：

| 字段 | 类型 | 含义 |
| --- | --- | --- |
| `position` | `int` | 当前所在节点 id |
| `roll` | `int \| None` | 本次骰子点数；`None` 表示还没投掷 |
| `moves_left` | `int` | 本次投掷后剩余投掷次数（不含额外投掷） |
| `extra_moves` | `int` | 额外投掷次数 |
| `nodes` | `{id: NodeView}` | 画面上的节点：`known`（是否已揭示）、`type`、格点 `col/row`、点击用的 `x/y` |
| `edges` | `frozenset[(a, b)]` | 画面上确认的连线 |
| `reachable` | `tuple[int, ...]` | 本次骰子下蓝色高亮的节点 |
| `visited` | `frozenset[int]` | 已完成（黑色）节点 |
| `target` | `int \| None` | 目标（boss）节点 id，用于 deadline 计算 |
| `target_type_known` | `bool` | 是否已确认该节点是 boss |

> 你的感知层只要把识别结果写进这些字段，剩下的交给本仓库。
> 调试时可以用 `Observation.to_dict()` 落盘，再用 `Observation.from_dict()` 离线重放——
> 于是“识别错了”与“策略选错了”可以分开定位。

## 2. 感知层建议

> 窗口只截游戏本身、只录游戏窗口、ROI 标注与模板导出已经实现，见
> [CAPTURE.md](CAPTURE.md)（`schemacraft windows / shot / record / roi`）。

截图里节点落在近似方格栅格上（2560 宽截图中间距约 300–320 px，节点有少量抖动）。
可用如下流程：

1. **定位舞台**：固定窗口位置后，用标定得到的 ROI 截取地图区域。
2. **找节点**：Hough / 模板匹配找菱形轮廓，取中心点吸附到格点。
3. **分类图标**：剑=战斗，六边形/盾=精英，`?`=事件，`+`=休息，红色三角感叹号=首领，
   骰子/眼睛=特殊。`NodeType` 枚举里的 `glyph` 可用于调试叠加。
4. **判连线**：沿格点之间的通道检测白色/蓝色线，得到 `edges`。
5. **判状态**：蓝色 = 可前往；近黑 = 已完成；灰 = 已知但当前不可前往；
   未揭示节点可以只给 `known=False`（配合 `FogMode.FULL` 的困难模式）。
6. **读 HUD**：右下角“剩余投掷次数 N”“额外投掷 +M”，以及骰子徽章上的点数。

> 节点类型揭示时机有两种口径：任务要求是“投掷后才可见”，实机截图中远处暗节点的图标
> 其实可辨。本仓库的 `FogMode.TYPES` 是严格的“只揭示可达/已访问”，相当于**更难**；
> 如果你的感知层本来就看得见全部类型，直接填进 `Observation` 也不会出错，
> 因为策略不依赖“看不见”这一前提。

## 3. 执行层建议

```python
from schemacraft_assistant import Observation, SafePolicy

policy = SafePolicy()

while True:
    observation = perception.read(capture.snapshot())
    if observation.position == observation.target:
        break                                   # 已通关本图式
    if observation.roll is None:                # 需要先投掷
        actuator.click_roll()
    else:
        choice = policy.choose(observation)     # 节点 id
        if choice is None:
            recover(observation)                # 无路可走：见 §4
            continue
        view = observation.nodes[choice]
        actuator.click_node(view.x, view.y)     # 点击节点
    wait_until_idle()                           # 等投掷/战斗/事件结算
```

完整的可运行版本见 [`examples/manual_loop.py`](../examples/manual_loop.py)：

```bash
PYTHONPATH=src python examples/manual_loop.py --seed 42 --plane 1 --rolls 2,1,1
```

要点：

* **每轮重新读屏**，不要相信上一轮的状态；点击可能失败、动画可能延迟。
* **点击前确认**节点在当前 `Observation` 里 `known=True` 且在 `reachable` 中。
* 写下每次 `observation.to_dict()` 与决策，便于复盘（本仓库的 `--json` 输出格式可直接用）。
* 战斗/事件弹窗属于“执行层职责”：先把弹窗处理完（或交给上层脚本），
  再重新读屏，本仓库不假设点击后立刻回到地图。

## 4. 异常与兜底

| 情况 | 处理 |
| --- | --- |
| `reachable` 为空 | 可能还没投掷（`roll is None`）、或动画未结束；重读一次再判断 |
| `roll is None` 且 HUD 有剩余次数 | 点“投掷”按钮 |
| `moves_left == 0` 且未到 boss | 说明要触发额外投掷/扭曲；若策略判断无法在预算内到达，记录并交给上层决策 |
| 识别不到节点/连线 | 回到标定流程；不要“猜着点”，宁可空过一帧 |
| 点击后位置没变 | 重试一次；仍失败则上报（可能被弹窗盖住） |

## 5. 与 LCWA 风格项目的对接

如果你把本仓库嵌进类似 LCWA 的分层结构，建议：

* `host/`：窗口发现、截图；
* `perception/`：节点/连线/HUD 识别 → `Observation`；
* `planner/`：**本仓库**（以 vendor 或 pip 依赖形式引入），只输入 `Observation`、输出节点 id；
* `executor/`：点击、等待、弹窗处理；
* `flow/`：位面循环（5 个图式）、失败重开。

由于本仓库核心零依赖、纯标准库，vendoring 时只需要复制
`src/schemacraft_assistant/{model,engine,generator,policies,simulator}.py` 与 `config.py`。

## 6. 边界与免责

* 本项目**不读写游戏内存**、不修改游戏文件，只对屏幕画面做识别与鼠标操作；
* 在线游戏自动化可能违反用户协议并带来封号风险，请自行评估；
* 本项目与 Project Moon 无关，仅用于研究与个人学习；
* 若游戏版本更新导致规则变化（骰面上限、投掷次数、节点类型），
  优先改 `Rules` 与感知层，不要把版本差异硬编码进策略。
