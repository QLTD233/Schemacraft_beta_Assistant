# 图式构筑 寻路内核 · Schemacraft Pathfinding Core

《边狱巴士》（Limbus Company）小模式 **「图式构筑 / Schemacraft (BETA)」** 的自动寻路内核：
给定一张位面地图、骰子点数与剩余投掷次数，在**不超出投掷预算**的前提下走到 boss。

> 仓库分三层：**寻路内核**（逻辑、模拟与决策，核心零依赖）、**窗口工具**（只抓/只录游戏窗口、
> ROI 标注模板）与**地图感知**（从截图重建“点状图”）。点击执行按 `docs/INTEGRATION.md` 的接口接入。

![蒙版回放：每次投掷后机器人实际能看到的画面](artifacts/demo_replay.png)

## 这是什么

* **一个可信的模拟器**：`Engine` 忠实还原“投掷 → 蓝色可达区域 → 落点变已完成 → 剩余次数”的循环，
  以及“boss 前必经休息节点”“超投触发图式扭曲”等规则。
* **一个带蒙版的决策器**：策略只拿到 `Observation`（当前位、骰子、剩余次数、已揭示的节点类型、
  可达集合），**看不到未揭示节点的类型**，与真实脚本的信息条件一致。
* **一条可证明的保证**：只要每个位面的 boss 距起点 ≤ 5 格（实测 3～5 格），
  默认策略在**任意骰序**下都能在 5 次投掷内通关，且零扭曲。
* **可复现的实验台**：随机位面生成器、JSON 存档、5 种策略基准、ASCII/PNG 渲染。
* **一条从截图到点状图的流水线**：`schemacraft perceive` 识别蓝色可达区、当前提灯、横竖连线与
  节点类型，输出可直接喂给拼接/策略的点状图，见 [docs/PERCEPTION.md](docs/PERCEPTION.md)。

它**不是**：自动战斗脚本、内存修改器、封包工具；也不包含任何游戏素材。

## 快速开始

```bash
# 在本仓库根目录执行

python -m pip install -e ".[dev]"     # 开发环境（含 pytest/ruff/mypy）
# 或者完全不安：核心只需标准库

schemacraft simulate --seed 42 --planes 5           # 跑一局（5 个位面）
schemacraft simulate --seed 42 --planes 1 --rolls 2,1,1 --replay   # 钉死骰序并逐帧回放
schemacraft map      --seed 42 --plane 1            # 打印一张位面图
schemacraft bench    --planes 200 --policies safe,greedy,farming,blind,random
schemacraft demo     --seed 42 --artifacts artifacts --rolls 2,1,1,3   # 生成图里的 PNG

# 窗口工具（自动脚本的眼睛，见 docs/CAPTURE.md）
schemacraft windows                                       # 列出可见窗口与客户区大小
schemacraft shot  --window LimbusCompany --out shots/p1.png
schemacraft record --window LimbusCompany --duration 30 --out clips/run.mp4
schemacraft record --window LimbusCompany --last 20 --out clips/replay.mp4
schemacraft roi   --window LimbusCompany --prefix node_event

# 地图感知（见 docs/PERCEPTION.md）
schemacraft perceive --window LimbusCompany --cjk                  # 截一张，输出点状图
schemacraft perceive --window LimbusCompany --icons tools/icons --burst 5  # 图标会闪烁，连拍取最亮帧
schemacraft perceive --window LimbusCompany --hud                  # 点状图标题带骰子点数/剩余投掷
schemacraft perceive --window LimbusCompany --icons templates --dark --dark-templates templates  # 含灰色/已通过节点
schemacraft hud --image shot.png --json                            # 只读 HUD 数字（骰子/剩余投掷）
schemacraft perceive --image shot.png --roll 3 --moves-left 4     # 回放已有截图
schemacraft perceive --window LimbusCompany --state shots/route.json  # 累积路线记忆（每次投掷后跑一次）
schemacraft perceive --window LimbusCompany --frames 8 --pan-x 900  # 多帧拖动拼接
schemacraft perceive --window LimbusCompany --auto-pan     # 底部/顶部节点被 HUD 挡住时自动平移一次后重扫

# 双击即用的快捷方式（生成 userdata/tools/0~7 号 .cmd）
schemacraft launchers --dir userdata/tools
# 四个 GUI 也有独立入口：schemacraft-roi / schemacraft-template / schemacraft-record / schemacraft-shotgui
# 模板按“状态 + 类型”命名：current / passed / blue_battle / gray_event / ...（详见 docs/CAPTURE.md）
```

没有安装时用 `PYTHONPATH=src python -m schemacraft_assistant ...` 也可以。

## 为什么 5 次一定够？

记 `D` = 当前节点到 boss 的图距离，`m` = 剩余投掷次数。默认策略只保留满足
`D ≤ m` 的落点，并优先沿最短路前进：

* 若 `D ≤ r`：直接落到 boss；
* 否则走最短路前 `min(r, D)` 格，新距离 `D' ≤ D - 1 = m - 1`，不变量保持。

boss 前必有休息节点，故最短路前 `D-1` 格不含 boss，落点不会被门禁挡住。
初始 `D ≤ 5 = m`，于是**最坏骰序（全是 1）也能在 `D` 次投掷内到达**，绝不会超投。

这条引理由 `tests/test_guarantee.py` 穷举验证：40 个种子 × 5 个位面 × 5 种骰序
（全 1、全 2、全 3、以及交错序列），全部 `cleared=True, distortion=0, rolls ≤ 5`。

## 基准（200 个随机位面，seed=0）

| 策略 | 通关 | 零扭曲通关 | 平均投掷 | 最多投掷 | 平均扭曲 | 平均余量 |
| --- | --- | --- | --- | --- | --- | --- |
| **safe**（默认） | 200/200 | **200** | 2.81 | 4 | 0.00 | +2.19 |
| greedy | 200/200 | 200 | 2.81 | 4 | 0.00 | +2.19 |
| farming（顺路吃收益） | 200/200 | 200 | 3.31 | 4 | 0.00 | +1.69 |
| blind（看不到 boss 距离） | 200/200 | 0 | 8.03 | 15 | 3.02 | −3.02 |
| random | 160/200 | 18 | 31.80 | 64 | 26.91 | −26.80 |

![策略基准](artifacts/benchmark.png)

`safe` 平均只用 2.81 次投掷，最坏 4 次；即使把“看不见 boss 距离”作为困难模式
（`blind` + `FogMode.FULL`），也仍有 200/200 能摸到 boss，只是必然产生扭曲——
这正是默认策略要避免的。

## 命令一览

| 命令 | 作用 |
| --- | --- |
| `schemacraft map --seed S --plane N [--mask]` | 打印第 N 位面的 ASCII 路线图；`--mask` 隐藏未揭示类型 |
| `schemacraft simulate --seed S --planes N [--policy P] [--rolls 1,2,3] [--replay] [--json F]` | 跑完整局或单个位面，输出路径、投掷、扭曲 |
| `schemacraft bench --planes N [--policies ...] [--json F]` | 多种策略在同一批位面上的对比 |
| `schemacraft demo --seed S [--artifacts DIR] [--rolls ...]` | 生成全图 + 蒙版回放 PNG |
| `schemacraft validate --file run.json` | 校验手写/识别的位面 JSON（返回码 0/1） |
| `schemacraft export --seed S --planes N --out run.json` | 导出一局的可复现存档 |
| `schemacraft windows` | 列出可见窗口：标题、类名、进程、客户区尺寸、DPI |
| `schemacraft shot --window W [--backend auto\|print\|desktop]` | 只截该窗口（可遮挡、无焦点），默认校验 2560×1440 |
| `schemacraft record --window W [--duration N \| --last N]` | 只录该窗口：MP4，或“最近 N 秒”环形缓冲 |
| `schemacraft roi --window W \| --image F` | ROI 标注器：矩形/多边形、`Ctrl+D` 复制对齐、父子嵌套 → 模板 PNG + `.roi.json` |
| `schemacraft roimatch --image F --sidecar J [--threshold 0.75] [--min-child-score 0.9]` | 用 ROI 做多尺度匹配；父框会挖空子框做布局匹配，输出 `label/box/score` |
| `schemacraft layout export --sidecar J --parent card_1 --name persona_card --root data/layouts/reward --child card_1_1=persona_badge …` | 把带子框的卡整理成脚本用的基础卡布局（布局库 `data/layouts`） |
| `schemacraft layout detect --image F --root data/layouts/reward --min-child-score 0.8` | 对奖励截图数命中：`persona_card×3 + ego_card×2` → 按 `screens.json` 判定排布 |
| `schemacraft perceive --window W \| --image F [--icons DIR] [--dark] [--burst N] [--hud] [--state FILE] [--auto-pan]` | 识别节点/连线/当前/类型，输出点状图（`--dark` 找灰色/已通过；`--state` 累积路线记忆；`--auto-pan` 遮挡时自动上下平移） |
| `schemacraft app [--config F]` | 主界面：4 个初始人格（按顺序）、优先人格（4 选 1 + 该罪人的人格/cost）、寻路模式、4/5 层手动首领战，右侧实时日志（见 [docs/APP.md](docs/APP.md)） |
| `schemacraft flow-start --root D [--max-weekly-xp N]` | 入口→通行证（读每周经验）→返回入口→点“进入”，带 10 秒重试 |
| `schemacraft flow-run --root D --scenario S --step N` | 识别该步画面→点击规则里的 ROI→校验下一步（按 `rules.json`，失败重试 10 次） |
| `schemacraft flow-numbers --root D --step 4_1` | 读选人界面的「剩余经费 X/6」「构筑开始 N/4」（字形模板） |
| `schemacraft flow-signer --root D --step 4_1 --index N` | 点第 N 个罪人图标并用 OCR 校验名字 |
| `schemacraft flow --root D [--image I\|--window W] [--ocr] [--json F]` | 按步骤截图与 `sign_*`/`sign_ocr_*` 标注判定当前画面（详见 docs/FLOW.md） |
| `schemacraft hud --window W \| --image F [--templates DIR]` | 固定 ROI 读右下角骰子点数与剩余投掷次数（`--json`） |
| `schemacraft reward --window W \| --image F [--json]` | 读奖励候选卡：5 张人格 + 2 张 E.G.O. 的名称/残片/状态，并映射到 LCWA 人格 id（见 [docs/REWARD.md](docs/REWARD.md)） |
| `schemacraft run new\|show\|plane\|enroll\|drop\|shard\|promote\|ego` | 一局编队状态：图式、出战/持有上限、人格/cost、同步、残片、替换/删除、E.G.O. 4 槽位（见 [docs/RUN-STATE.md](docs/RUN-STATE.md)） |
| `schemacraft-shotgui [--folder DIR] [--image F] [--check]` | 截图台：游戏画面预览 + 选文件夹 + 按「前缀/后缀/位数」自动编号，规则存目录里的 `naming_rules.json`（见 [docs/CAPTURE.md](docs/CAPTURE.md)、[docs/FLOW.md](docs/FLOW.md)、[docs/FLOW.md](docs/FLOW.md)） |
| `schemacraft-template --image F` | 模板编辑器：导入截图 / 正方·长方·多边形选区 / 自动或手绘蒙版 → `<name>.png` + `.mask.png` + `.json` |
| `schemacraft launchers --dir DIR` | 生成双击快捷方式（自检 / 整图 ROI / 框选模板 / 录制 / 截图 / 窗口列表 / 点状图 / 截图台） |

规则参数（`--throws`、`--min-roll`、`--max-roll`、`--event-extra`、`--special-extra`）
对所有模拟类命令可用。

## Python API

```python
from schemacraft_assistant import PlaneGenerator, Simulator, make_policy

planes = PlaneGenerator(seed=42).generate_run(5)
outcome = Simulator(make_policy("safe")).run(planes)
print(outcome.all_cleared, outcome.total_rolls, outcome.total_distortion)  # True 14 0

# 单个位面、钉死骰序、逐投掷查看
plane = planes[0]
outcome = Simulator(make_policy("safe"), roll_sequence=(2, 1, 1)).run_plane(plane)
for step in outcome.steps:
    print(step.index, step.roll, step.position_before, "->", step.position_after,
          step.distance, step.node_type.label_zh, step.reason)
```

策略接口是 `choose(observation) -> int | None`（或更完整的 `decide()` 返回 `Decision` + 理由），
所以接真实截图时不需要改引擎，见 [docs/INTEGRATION.md](docs/INTEGRATION.md)。

## 仓库结构

```
src/schemacraft_assistant/
├── model/         Graph / Plane / NodeType / Observation（纯数据，不可变）
├── engine.py      游戏状态机：骰子、可达、boss 门禁、额外投掷、扭曲
├── generator.py   随机但合法的位面生成（单调主干 + 死路枝 + 补边）
├── policies.py    Safe / Greedy / Farming / Blind / Random
├── simulator.py   蒙版回放（NONE / TYPES / FULL）+ 指标
├── exporter.py    JSON 存档
├── cli.py         schemacraft 命令
├── run/           一局运行状态：图式上限、人格/同步/残片、E.G.O. 4 槽位
├── data/          LCWA 人格表、wiki 调研数据、罪人名册（data/roster）、奖励卡布局库（data/layouts）、策略笔记（data/strategy）
├── capture/       窗口发现、DPI、PrintWindow 截图、PNG 编解码、录制、鼠标输入/平移
├── perception/    地图扫描（蓝色可达/当前/连线/图标）、跨视野拼接、HUD/遮挡、奖励卡位与 OCR
├── tools/         ROI/模板/录制/截图台四个 GUI、蒙版抠图、手绘蒙版、模板导出、快捷方式生成、自检
└── render/        ASCII、点状图、matplotlib PNG（可选）
tests/             243 个用例，含“5 投掷内必达”穷举、蒙版泄漏检查、GUI/录制/感知冒烟
docs/              RULES / ARCHITECTURE / INTEGRATION / CAPTURE / PERCEPTION / REWARD / RUN-STATE / WIKI-RESEARCH
samples/           可直接 validate/simulate 的位面 JSON
examples/          最小机器人主循环（Observation → 决策 → 动作）
artifacts/         由代码生成的示例图片
```

## 规则假设（重要）

当前所有规则来自**截图观测 + 官方公告转述**，详细拆解与待确认项见
[docs/RULES.md](docs/RULES.md)。最需要实测确认的几条：

* 骰子是否严格均匀 1～3、每个位面是否固定 5 次；
* 是否存在“原地不动、放弃本次投掷”的操作（当前模型要求至少落 1 格）；
* 额外投掷的具体来源（事件选项 / 特殊节点）；
* 特殊节点（骰子/眼睛图标）的实际效果；
* 每个位面的 boss 最短路是否都 ≤ 5 格（若某位面更长，5 次内不可能零扭曲，
  `safe` 会退化为“最大推进”但仍会超投，需要按实测值调 `Rules.throws_per_plane`）。

这些都集中在 `Rules` 与 `GeneratorConfig` 里，改配置即可，不需要动算法。

## 后续路线

- [x] **P0 寻路内核**：规则模型、模拟器、蒙版、生成器、策略、基准、测试、文档
- [x] **P0.5 窗口工具**：只抓/只录游戏窗口（替代 N 卡回放）、ROI 标注与模板蒙版、
  三个双击即用 GUI、2560×1440 校验
- [x] **P0.7 地图感知**：蓝色可达/当前提灯/横竖连线/节点类型识别、缩放与拖动拼接、
  点状图输出、HUD 读数、遮挡检测与自动上下平移
- [ ] **P1 截图感知**：点状图 → `Observation`
- [x] **P1.2 奖励卡包**：候选卡 7 槽位 + Windows OCR + LCWA 人格 id 映射（`schemacraft reward`）
- [ ] **P2 点击执行**：点击节点、投掷、等待结算、弹窗处理
- [ ] **P3 单位面流程**：5 个图式连续跑、失败重开、日志归档

## 开发

```bash
make check      # ruff check + mypy src + pytest
make artifacts  # 重建 artifacts/ 下的 PNG
```

## 免责声明

本项目与 Project Moon 无关，仅供学习研究。在线游戏自动化可能违反用户协议并带来封号风险，
请自行评估；本项目不读写游戏内存、不修改游戏文件。

---

## English summary

A dependency-free pathfinding core for the *Schemacraft* mini-mode in *Limbus Company*.

* **Faithful simulator** — dice rolls 1–3, five throws per plane, reachable = nodes within the roll,
  completed nodes stay completed, boss is gated behind the mandatory rest node, over-budget throws
  add *distortion*.
* **Fog-of-war planner** — policies only receive an `Observation`; unrevealed node types are never
  exposed. `FogMode.TYPES` mirrors the real game, `FULL` is a harder baseline.
* **Provable guarantee** — the safe policy keeps `distance(current, boss) <= moves_left`, so any
  roll sequence clears a plane with `D ≤ 5` within five throws and zero distortion
  (exhaustively tested in `tests/test_guarantee.py`).
* **Map perception** — `schemacraft perceive` turns a 2560×1440 frame into a point graph: blue
  reachable nodes (distance transform), the lantern "you are here" marker (multi-scale template),
  horizontal/vertical connectors (blue-fraction sampling) and node icons (multi-scale matching).
  Off-screen parts are reached by zooming out (≈9 notches to minimum) and panning with node-set
  stitching; the camera-to-pointer drag ratio (~2.0, 1.8–2.1 for moderate drags) is measured and the background is static, so
  stitching votes on node displacement. See `docs/PERCEPTION.md`.
* **Window tools** — window-only capture (PrintWindow, works on a secondary monitor, covered or
  unfocused) and recording (continuous MP4 or a last-N-seconds ring buffer) as a replacement for
  NVIDIA Instant Replay, plus a tkinter ROI annotator that exports template PNGs and `.roi.json`
  sidecars (LCWA-compatible). Two more GUIs cover box-select templates (square/rect/polygon,
  imported screenshots, auto or hand-painted masks, custom output folder) with optional background
  masks and one-click recording, and `schemacraft launchers` writes double-click `.cmd` shortcuts.
  See `docs/CAPTURE.md`.
* **Extras** — seedable plane generator, JSON export/import, ASCII + optional PNG renderers,
  a `schemacraft` CLI and a benchmark suite.

```bash
pip install -e ".[dev]"
schemacraft simulate --seed 42 --planes 5
schemacraft bench --planes 200
```

Licensed under MIT.

## 策略模拟

`python tools/sim_shard_strategy.py` 用蒙特卡洛模拟评估人格分解/替换/升级策略（假设数据见脚本）。
