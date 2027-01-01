# 一局运行状态（run state）

实机执行 `flow-boot` 或 `select-run --enter` 时，初始选人完成后、点击「构筑开始」前初始化 `.agent_work/runs/current.json`。开局按 I 级记录，基础 E.G.O 从名册取出。`selection_<run_id>.json` 留存本次选人快照。

## 本局写入时机

程序确定动作后先写入，再按同一方案点击。离线截图、预览和探测不写入。写入前检查存档是否发生变化，发现冲突就停止。预写时保存原文件，确认前失败会自动回滚。最终确认发出后根据页面判断结果。

- 开局和人格变化会重新生成 `team_state.json`。确认排阵人数后更新出战状态。战斗报告记录胜利、重试或重试耗尽。
- 主界面会执行奖励决策。单独运行 `schemacraft flow-reward --apply` 可处理已打开的卡包。依据包内名额和权重确定要操作的卡，整包一次写入，随后按相同卡位依次点击。确认按钮的蓝底只控制点击，不参与记账。
- 卡包内先按实际受益人格模拟编入、替换和残片，再按领取名额选组合。[选取顺序与示例](PACK-RESEARCH.md)列出规则。已有同槽且排序更高或相同的 E.G.O 时选分解，分解不累计泛用残片。若卡位不明确、名额不足或动作无法安全确定，停止执行。
- 精锐第一项在点击替换目标前继承原等级，并结算原有残片及换下返还，详情页复核不重复计入。第二项若需读取替换弹窗才能最终决定，先完成评估，在点击「替换」前写入，取消试选不计入。第三项点击目标前给该罪人加 3 枚残片。
- 首领和休整成长按本局等级加一，保留个人残片，IV 时清零。第五层用片在每次点击目标前单独写入并扣除参与升级的个人残片。从休整主页进入时保存用片前余额。返回后核对余额是否下降，再决定是否继续。

- 普通卡包替换按新人格卡面等级结算，沿用已知 E.G.O 槽，按旧人格阶段返还个人残片。与手动 `run enroll` 重置行为不同。名册可识别的 E.G.O 在 JSON 中附带 `ego_id`。初次装备按 1 记录，不从残片推断 E.G.O 等级。
- `events` 保存本局变动历史。原有的 `sinners` 列表仍是当前持有状态。未持有罪人的 E.G.O 和残片独立保存。

## 图式与编队上限

| 图式 | 最多出战 | 最多持有 |
| --- | --- | --- |
| 第 1 图式 | 5 | 5 |
| 第 2 图式 | 6 | 7 |
| 第 3 图式 | 7 | 9 |
| 第 4 图式 | 8 | 11 |
| 第 5 图式 | 8 | 12 |
| 第 6 图式 | 8 | 12 |

第 6 图式与第 5 图式相同；正常脚本不前往第 6 层，表格仍保留，便于手动录入。

## 字段

```json
{
  "version": 1,
  "run_id": "run_20261209_230129",
  "plane": 1,
  "capacity": {"squad": 5, "owned": 5},
  "universal_shards": 0,
  "created_at": "2026-12-09T23:01:29",
  "updated_at": "2026-12-09T23:01:29",
  "sinners": [
    {
      "sinner": "01",
      "name": "李箱",
      "identity": {
        "identity": "LCB 罪人",
        "identity_id": "10101",
        "sync": 1,
        "shards": 0,
        "active": true,
        "cost": 3,
        "needed": 2
      },
      "egos": [
        {"name": "乌瞰刀", "rarity": "zayin", "level": 1},
        {"name": null, "rarity": null, "level": null},
        {"name": null, "rarity": null, "level": null},
        {"name": null, "rarity": null, "level": null}
      ]
    }
  ]
}
```

- `plane`：1–6，决定 `capacity`。
- `identity`：罪人当前编入的人格；`null` 表示空位。`active` 区分出战 / 待命。
- `sync`：1–4，未编入时为 `null`。
- `shards`：个人余额，未编入时可持续累积。`needed` 是当前阶段升级所需总量。
- `cost`：0–6，未知/null；跑图时编入人格可以顺手填，后续也能用 `run cost` 改。
- `egos`：固定 4 个槽位；每条 `{name, rarity, level}`，`level` 是解析等级 1–5。
- `universal_shards`：仅兼容旧存档，原值保留，不参与计算。

## 残片规则

| 同步 | 升到下一级需要 |
| --- | --- |
| 1 → 2 | 2 片 |
| 2 → 3 | 3 片 |
| 3 → 4 | 3 片 |

- 还没有人格时，可以先取得该罪人的残片和 E.G.O.，不占持有或出战名额。首次编入时保留已取得的 E.G.O.，从卡面同步等级开始结算库存。
- 已有人格时，`add_shards` 自动扣除升级费用，可连续升级。待命人格也结算。升至 IV 时清零剩余个人残片，之后不再累计。同步未知时暂存个人残片。
- 例如先持有 6 片，随后取得 I 级人格，扣除 2 片和 3 片后为 III 级、余 1 片。`promote` 仍可处理旧存档中尚未扣除的单次升级。

## 同步上限与普通替换

- `sync_cap` 跟随当前人格，旧存档缺省为 4。本局已记录 III 级时，同一罪人的卡包人格显示「泛用残片」或精锐成长页对应槽位显示泛用残片，且方案通过核对后，将其上限记为 3 并清空个人残片。换入另一人格后恢复默认上限。不同人格的账号持有情况互不推断。
- 只看到「+N」可以核对卡面同步数字，不能凭此给 III 级自动升级。泛用残片不累加到本局个人残片，也不另设余额。成长页红底感叹号只排除该次升级，避免把本层升级限制或余额不足误认成账号上限。
- 普通替换、精锐第一项与第二项的同罪人替换，都按换下人格的费用及同步等级计算返还。精锐第一项继承原同步，第二项以弹窗右卡等级为起点。左卡等级与记录不同，优先采用画面等级。原有个人残片与返还量合并后，按新卡费用计算升级。事件中的 `refund` 只计本次返还。
- 例如精锐第一项将 II 级 2 费人格换成另一位 2 费人格，原有 1 枚，加上换下返还的 1 枚，合计 2 枚。换入人格从 II 级升至 III 级，剩余 0 枚。

## 替换与删除

- **诱惑替换**使用独立的 `replace_temptation`。替换可能改变或新增任意 E.G.O，因此该罪人全部四槽均写为 `{"name":"unknown","rarity":null,"level":null}`。未知槽不计作已持有，和名称为 `null` 的空槽区分。逐槽确认后可恢复对应记录。
- **普通替换**：对已有人的罪人再 `enroll` 一次即可替换。保留残片，同步从 1 开始自动结算，旧人格的 4 个 E.G.O. 槽位全部清空，槽 1 换上新人格的基础 zayin E.G.O.；不占用“持有”名额。
- **删除**：`run drop --sinner N`，人格、同步、cost、残片、E.G.O. 一并清空（这一步不保留残片）。

## E.G.O.

每个罪人 4 个槽位。编入人格时，如果槽 1 为空，CLI 会自动带入该罪人的基础 E.G.O.（`data/roster/egos/<罪人>.json` 里 `rarity = zayin` 的那条，等级 1）；后续拿到的 E.G.O. 用 `run ego --slot N` 记进对应槽位。

## 命令行

```bash
# 开一局（默认写 .agent_work/runs/current.json，可用 --run 指定）
python -m schemacraft_assistant run new --plane 1

# 编入人格（自动带基础 E.G.O.）
python -m schemacraft_assistant run enroll --sinner 01 --identity "LCB 罪人" --id 10101 --sync 1 --cost 3

# 残片 / 升同步
python -m schemacraft_assistant run shard --sinner 01 --add 3
python -m schemacraft_assistant run show

# 设置 cost（0–6；不填 = null）
python -m schemacraft_assistant run cost --sinner 01 --cost 4

# 记 E.G.O.（槽 1–4，稀有度 zayin/teth/he/waw，等级 1–5）
python -m schemacraft_assistant run ego --sinner 01 --slot 2 --name 泪锋之剑 --rarity he --level 1

# 换图式（会校验出战/持有上限）、查看
python -m schemacraft_assistant run plane --plane 2
python -m schemacraft_assistant run show [--json]
```

`SCHEMACRAFT_RUN_DIR` 可以改默认目录。

```bash
# 删除某个罪人的人格
python -m schemacraft_assistant run drop --sinner 01
```

## 点击失败和重启恢复

入口、卡包内容、首领选包、成长、精锐奖励和诱惑替换会在写入前备份当前局和编队文件。战斗报告与已经排好的出战人员属于已观察到的事实，不因下一次点击失败撤回。

- 同目录的 `current.before.json` 和 `team_state.before.json` 保留最近一次操作前的版本。原文件不存在时，回滚也会恢复到不存在的状态。每次新操作覆盖上一份备份。
- `pending.json` 保存这一次操作的前后状态与确认阶段。选择未完成、按钮未变蓝或最终确认之前异常退出时，恢复原文件。整包按一次操作处理。已确认的首领选包和接下来的包内选卡是两次独立操作。
- 检测到未完成操作时主界面显示「恢复」。最终确认可能已发出时，点击恢复会先复核画面。连续识别到原页则回滚，识别到对应后续页面则保留。第五层用片若有原余额还需对比余额。若无可靠证据，保留待核对记录并停止。如果当前局已被别的操作改写，拒绝覆盖。
- 回滚只恢复本地文件，不能撤销游戏里的点击。重启前尽量停留在操作后界面，避免手动进入另一个相同布局的卡包。手动操作后，页面本身不足以证明之前的选择。
- 如果重启仍不能判断，先停脚本，人工核实游戏中是否已领取。确认已领取时使用 `python -m schemacraft_assistant run recover --result applied`，确认未领取时使用 `python -m schemacraft_assistant run recover --result missed`。两者均只处理当前目录下的待核对记录。不要同时启动多个写入同一局的进程。

## 代码

`src/schemacraft_assistant/run/state.py`：

- `PLANE_CAPACITY`、`SHARD_COST`、`SINNERS`；
- `RunState`（`create / load / save / enrol / drop / set_active / set_cost / add_shards / promote / set_ego / set_plane / summary`）；
- `IdentitySlot`、`EgoSlot`、`SinnerState`。

测试：`tests/test_run_state.py`（上限、满级清零、升同步、cost、替换保留残片、删除、E.G.O. 校验、存取往返、CLI）。
