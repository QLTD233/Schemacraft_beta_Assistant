# 名单数据（roster）

12 罪人 ×（人格 / E.G.O）= **24 个 JSON**，供后续脚本按罪人读取。

```
data/roster/identities/01_李箱.json … 12_格里高尔.json   （200 条）
data/roster/egos/01_李箱.json        … 12_格里高尔.json   （119 条）
```

## 字段

**人格文件**

```json
{
  "sinner": "イサン", "sinner_zh": "李箱", "sinner_index": "01", "count": 17,
  "items": [
    {"id": "10101", "name_zh": "LCB 罪人", "name_jp": "LCB罪人",
     "rarity": 1, "sins": ["傲慢", "怠惰", "暴食"], "cost": 0}
  ]
}
```

- `id`：5 位编号（1 + 罪人 2 位 + 序号 2 位）。
- `name_zh`：**游戏汉化包** `Personalities.json` 的官方译名（`楔子事务所 代表`、`高级定制:: 黑派 B3F 干燥室` 这类）；汉化包缺条目时才回退到 LCWA。
- `name_jp`：wiki 日文名，便于核对。
- `rarity`：1/2/3（对应 0 / 00 / 000 三档）。190 条来自 LCWA `info.json`，新增的从 wiki 星级解析。
- `sins`：S1/S2/S3 的罪孽属性（愤怒/色欲/怠惰/暴食/忧郁/傲慢/嫉妒）。
- `cost`：按初始编队卡面填写，LCB 罪人为 0。

**E.G.O 文件**

```json
{"id": "20101", "name_zh": "乌瞰刀", "name_jp": "烏瞰刀", "rarity": "zayin", "sinner": "01"}
```

- `name_zh`：游戏汉化包 `Egos.json`（如 `20611` = 泪锋之剑）。
- `rarity`：`zayin` / `teth` / `he` / `waw`（wiki 的 Z/T/H/W）。

## 数据来源与生成

`scripts/build_roster.py` 一次性生成，不联网：

| 来源 | 用途 |
| --- | --- |
| `LimbusCompany_Data/lang/LLC_zh-CN/Personalities.json` | **权威中文名**（202 条，含 2026-12-10 新增的 10516、11018） |
| `LimbusCompany_Data/lang/LLC_zh-CN/Egos.json` | **权威 E.G.O 中文名**（118 条，含 20811 污血泣泪） |
| `D:/LCWA/assets/templates/dark/share/identity/**/info.json` | 190 个人格的 id、稀有度、技能罪孽 |
| `D:/LCWA/.agent-work/lang/identities.json` | 中文名兜底 |
| `wikiwiki.jp/lcbwiki/人格` 一览 | 日文名、编号、补全 7 个新人格 |
| `wikiwiki.jp/lcbwiki/E.G.O` 一览 | 117 个 E.G.O 的日文名与风险等级 |
| `wikiwiki.jp/lcbwiki/人格/<囚人>/<人格名>` 详情页 | 新人格的星级、S1–S3 罪孽、实装日 |

重新生成：`python scripts/build_roster.py`（需要 `pandas` / `lxml`，仅生成时使用）；
汉化包路径可用环境变量 `SCHEMACRAFT_LANG_DIR` 覆盖。

## 更新规则（后续版本）

- 新人格：`cost` 补进对应罪人 JSON；旧权重策略（`data/strategy/weights/*.json`）适配时，按 cost 权重追加到对应权重组**最后面**；默认模板 `data/strategy/base/default.json` 中按顺序插到对应 cost 组**最前面**。
- 新 E.G.O：旧策略适配时追加到**最后**；默认模板中插到对应稀有度组**最前面**。
- 2026-12-15 补录：`10516 黑兽 - 巳 魁首`、`11018 醉手夜客` cost 均为 6；默认模板 weight-6 组开头为 `10516, 11018`，`20811 污血泣泪` 为 E.G.O 列表第一项。

## 说明

- 汉化包 `Personalities.json` 有 202 条，扣除外观投影/非可编成（40501、40401、9999）后为 199 条可编成人格。
- 2026-12-10 新增：`10516 黑兽 - 巳 魁首`（默尔索，000，S1–S3 嫉妒/暴食/傲慢）、`11018 醉手夜客`（辛克莱，000，色欲/暴食/傲慢）、`20811 污血泣泪`（以实玛利，WAW）。两个新人格 cost 已补为 6。
- 根据 `人格cost/cost_record_04、06、08、10、16、20、21、23.png` 补录 9 个 cost。默认 E.G.O 排序将 12 个初始 E.G.O 放在末尾。
- [12 月 24 日提取预告](https://limbuscompany.wiki.gg/wiki/Banner_History)与[中文预告](https://www.sina.cn/news/detail/5377534352165268.html)列出以实玛利 000 人格和堂吉诃德 HE 级 E.G.O。暂用顺延编号 10817、20311 和预告译名，人格 cost 暂定 6，实装后复核编号、汉化及技能属性。
- 旧数据里 LCWA 的两处译名与官方不一致，已按汉化包改成 `黑云会 副组长`（`10811`、`11208`）。

## 四语名称

按人格或 E.G.O 的 ID 对齐 `name_zh`、`name_en`、`name_kr` 和 `name_jp`。中文取零协，其他语言取本机游戏的 `Assets/Resources_moved/Localize`，名称中的换行合并为空格。通过罪人编号区分同名条目。重新生成名册后可运行下列命令。

```powershell
python scripts/sync_roster_names.py "D:/steam/steamapps/common/Limbus Company/LimbusCompany_Data"
```

`preview: true` 标记尚未落入本机语言文件的两项，采用[官方三语预告的转载](https://www.sotwe.com/LimbusCompany_B)。更新后同 ID 的本地名称会覆盖预告并移除标记。名称对照与界面 OCR 的语言设置相互独立。
