# 奖励卡包识别（Reward cards）

「战斗奖励：卡包选择」和拆包后的「候选卡」两屏，是选卡脚本的输入。本文记录这两屏的
结构、识别结果、以及人格数据的来源。所有坐标都以 2560×1440 的窗口客户区为准，其它分辨率
按比例缩放到 `BASE_WIDTH`/`BASE_HEIGHT`。

## 1. 卡包选择屏

- 三张卡包横排（`Seven协会`、`流血`、`充能` 只是当例），每张显示：包内协会、当前编队已有
  人数、至少获得张数、COST0-4 刷新概率、`ZAYIN/TETH/HE` 概率、可选 `人格 N` / `E.G.O. N`。
- 中下方 `刷新次数 n/n` 与每包 `刷新卡包`；底部一条「此房间的卡包列表」，可把卡包替换成
  列表里的另一个。
- 右下角是 `拆开卡包`（未选中卡包时是暗的），右上角是 `编队确认` 与资源计数。
- 交互：点卡包（蓝框高亮）→ 点 `拆开卡包` → 出现 `CONNECTING` → 约 2–3 秒后进入候选卡画面。

## 2. 候选卡屏

标题：`精锐遭遇战清剿奖励 [<协会>] 卡包`，右上角显示构筑力与资源。中间 7 个卡位：

| 槽位 | 内容 | 说明 |
| --- | --- | --- |
| 0–4 | 人格候选（5 个） | 每张卡：`残片 +N`、立绘、`同步` 进度、名称、关键词图标；卡下可能带 `已达编队上限` |
| 5–6 | E.G.O. 候选（2 个） | TETH 等分级、`异想解析 I/II/III`、刷新按钮 |

底部：`刷新概率`、`刷新次数 7/7`、`通用残片 n`、`所选项目 0/2`、`E.G.O. 0/1`、
`人格同步所需残片 2/3/3`、`确定`。精英关是 5+2，普通关通常是 2 张人格（槽位 0–1）。

卡位矩形（2560×1440 基准）：

```
CARD_RECTS = [
    (153, 352, 405, 1008),   # 0 人格
    (487, 352, 739, 1008),   # 1
    (821, 352, 1073, 1008),  # 2
    (1155, 352, 1407, 1008), # 3
    (1488, 352, 1740, 1008), # 4
    (1858, 352, 2110, 1008), # 5 E.G.O.
    (2154, 352, 2406, 1008), # 6 E.G.O.
]
```

名称带取卡位纵向 66%–81% 的区域；`残片 +N` 读卡位上方 8–14%；状态行读卡位下方 180px。

## 3. 识别方式

`Windows.Media.Ocr`（离线、系统自带，`zh-Hans-CN` 可用）：

```bash
pip install winrt-runtime winrt-Windows.Media.Ocr winrt-Windows.Globalization \
            winrt-Windows.Graphics.Imaging winrt-Windows.Storage.Streams \
            winrt-Windows.Foundation winrt-Windows.Foundation.Collections
schemacraft reward --window LimbusCompany
schemacraft reward --image shot.png --json
```

要点：

- 每屏只跑**一次**整页 OCR（约 0.8 s），再把文本行按坐标分配进各卡位，避免 7 次单独识别的开销。
- 2 倍上采样后识别，中文小字更稳；`UPSCALE = 2.0`。
- 空卡位先用灰度标准差 `>= 9.0` 过滤，避免把底纹当卡。
- 名称 `_clean` 会去掉 `残 片 + N`、`刷 新`、`同 步`、`已达编队上限` 等噪声。
- 刷新按钮/关键词图标等文字行会被白名单过滤，不参与命名。

## 4. 人格数据（来自 LCWA）

`D:\LCWA\assets\templates\dark\share\identity/<sinner>/<folder>/info.json`：

```json
{"id": "10107", "name": {"zh": "裴廓德号 大副", "en": "..."},
 "folder": "...", "sinner": "yisang", "rarity": 2, "arts": [...], "skills": [...]}
```

`data/identities.py` 递归读取 `info.json`（190 条），提供：

- `IdentityTable.match("裴廓德号大副")` → `(record, score)`：先精确（去空格），再用
  `difflib` 模糊匹配，`cutoff=0.72`；
- `record.describe()` → `10107 R2 裴廓德号 大副 (yisang)`。

实测 5 张实机候选卡全部 1.0 命中（10107 / 10304 / 10707 / 10804 / 11109）。

`zero协会` 汉化包用于补全中文名，wiki 补技能文本；LCWA 仓库里还带有
`.agent-work/lang/identities.json`、`keywords.json`、`skill-index/skills_clean.json`，
后续按需接入。

## 5. 限制与下一步

- E.G.O. 还没有表：名字能读出来，`identity_id`/稀有度暂时为空。
- 关键词、突破等级（1–4 破）、残片、E.G.O. 等级、每层可携带/上场数量还没有建模；
  这些是选卡策略的输入，需要在 `data/` 里补结构化表。
- 卡池/刷新概率目前只显示、不解析；如果要做“刷新到目标包”，需要读卡包屏的概率与已有编队
  人数，再结合 LCWA 的人格/关键词表打分。
- 这个模式的立绘与外部模板大概率不能复用（尺寸、构图、遮罩都不同）；先用本模式自己截的
  ROI 模板与卡位坐标，后期再评估复用。
