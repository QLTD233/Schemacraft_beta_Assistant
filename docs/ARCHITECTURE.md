# 架构说明

## 总览

```
                    ┌────────────────────────────────────────────┐
   游戏画面 ──截图──▶ │  未来的 capture adapter（尚未实现）           │
                    └───────────────┬────────────────────────────┘
                                    │ 像素/图标 → 节点、连线、蓝色标记
                                    ▼
┌──────────────────────────────────────────────────────────────────┐
│ model/                                                            │
│   graph.py     Graph：节点 + 边，无状态、不可变、BFS 缓存            │
│   plane.py     Plane：Graph + start/boss/rest 锚点 + 结构校验       │
│   enums.py     NodeType / NodeState（中文标签、图标字形）            │
│   observation.py Observation / NodeView：策略只能看到的东西          │
└──────────────────────────────────────────────────────────────────┘
        ▲ 真值（模拟时）                         ▲ 玩家视角（策略时）
        │                                        │
┌───────┴───────────────┐            ┌───────────┴──────────────────┐
│ engine.py             │            │ simulator.py                 │
│ Engine：骰子预算、     │  observe() │ 把 Engine 状态裁剪成          │
│ 可达计算、boss 门禁、  │ ─────────▶ │ Observation（FogMode 三档）   │
│ 事件/额外投掷/扭曲     │            │ run_plane()/run() 驱动策略    │
└───────┬───────────────┘            └───────────┬──────────────────┘
        │                                        │
        │ generate()                             │ choose(observation)
        ▼                                        ▼
┌───────────────────────┐            ┌──────────────────────────────┐
│ generator.py          │            │ policies.py                  │
│ 随机但合法的平面几何   │            │ Safe/Greedy/Farming/Blind/   │
│ （单调主干 + 分叉枝）  │            │ Random，全部只读 Observation  │
└───────────────────────┘            └──────────────────────────────┘
                                                │
                          ┌─────────────────────┴──────────────┐
                          ▼                                    ▼
                  render/ascii.py（默认）               exporter.py / cli.py
                  render/mpl.py（可选 PNG）             JSON 存档、命令行入口
```

## 关键不变量

1. **真值与视角分离。** `Engine` 持有全部真值；策略拿到的只有 `Observation`。
   `Observation.nodes` 里未揭示的节点 `known=False, type=None`，
   `tests/test_guarantee.py::SpyPolicy` 会在策略越界读取时直接失败。
2. **核心零依赖。** `model/`、`engine.py`、`generator.py`、`policies.py`、`simulator.py`
   只用标准库，方便整段拷进自动化脚本。
3. **不可变数据。** `Graph`、`Node`、`Plane`、`Observation` 在构造后不可变，
   `Plane.with_*` 之类的变换返回新对象，测试可以安全共享。
4. **可重放。** 生成器、模拟器、策略都接受确定性种子；`Plane` 记录自己的 `seed`，
   `--rolls` 可以钉死骰序，因此 bug 报告可以逐帧复现。

## 蒙版（fog of war）

`simulator.FogMode`：

| 模式 | 策略能看到什么 | 用途 |
| --- | --- | --- |
| `NONE` | 整张图 + 所有类型 | 上界参考（全知最优） |
| `TYPES`（默认） | 拓扑全见；类型只有“已访问 ∪ 可前往 ∪ boss”可见 | 贴合实机：连线是画出来的，只有可达节点亮出图标 |
| `FULL` | 只有已访问/已揭示节点，连线也只画确认过的 | 面向“整张图都是黑的”玩法的困难模式 |

`Observation` 同时携带 `roll`、`moves_left`、`extra_moves`、`reachable`、`visited`、
`target` 和 `target_type_known`，足以让策略在**不知道真值**的情况下做决定；
之后接入真实截图时，只需要把识别结果填进这些字段。

## 保证定理（为什么 5 次一定够）

见 [RULES.md §5](RULES.md#5-为什么-5-次一定够核心保证)。代码层面的落点是
`SafePolicy.decide`：

```
deadline = obs.moves_left
候选过滤：d(v, boss) ≤ deadline   （还能赶上）
优先前进：d(v, boss) < d(pos, boss)  （每回合至少缩短 1 格）
排序键：(-d(v, boss), 未访问优先, 节点收益)
```

`tests/test_guarantee.py` 对 40 个种子 × 5 个位面 × 5 种骰序（含全 1、全 3、交错）
做穷举，断言 `cleared=True`、`distortion=0`、`rolls ≤ 5`。

## 生成器

`PlaneGenerator` 的每次尝试（`_attempt`）：

1. 在栅格里挑一个与起点曼哈顿距离 3~5 的 boss 候选格；
2. 用随机单调路径（只向上/向左右）连到 boss，形成主干；
3. 在主干节点上以 `branch_prob` 长出 1~2 节点的**死路枝**；
4. 以 `extra_edge_prob` 在相邻格点之间补边，制造环与合流；
5. 删掉除 `rest→boss` 之外所有接在 boss 上的边（boss 必须是叶子、必经休息）；
6. 赋类型：起点/boss/休息固定，其余按 `type_weights` 抽；
7. `Plane.validate()` 全部通过才返回，否则重抽（`GenerationError` 记录最后一次原因）。

这样生成出来的位面具备：唯一 boss、唯一休息且与 boss 相邻、boss 距起点 3~5、
至少一个死路、可能出现多次分叉。`tests/test_generator.py` 覆盖这些性质。

## 策略对比（60 个位面的基准，seed=0）

| 策略 | 通关 | 零扭曲 | 平均投掷 | 说明 |
| --- | --- | --- | --- | --- |
| safe | 60/60 | 60 | 2.9 | deadline + 最大推进，默认选择 |
| greedy | 60/60 | 60 | 2.9 | 只看“离 boss 最近” |
| farming | 60/60 | 60 | 3.4 | 在安全窗口内优先吃事件/精英 |
| blind | 60/60 | 0 | 8.1 | 看不见 boss 距离，只能探图（FULL 蒙版基线） |
| random | 46/60 | 4 | 33.9 | 下界 |

数字随 seed/位面数浮动，`schemacraft bench` 可随时复现。

## 扩展点

* **新策略**：实现 `choose(observation) -> int | None`（或更完整的 `decide()` 返回 `Decision`），
  通过 `make_policy` 注册到 `POLICY_NAMES`。
* **新输入**：把截图识别结果映射成 `Observation` 即可；不需要改引擎。
* **新渲染**：`render/` 下加模块；ASCII 渲染器是规范输出，PNG 是可选依赖。
* **真实规则变化**：`Rules` 是唯一开关入口；`docs/RULES.md §6` 列了每一项的含义。
