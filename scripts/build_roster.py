"""从 LCWA 数据与 wikiwiki 页面生成 24 份名单 JSON。

数据源（只读）：

- ``D:/LCWA/assets/templates/dark/share/identity/**/info.json``：190 个人格（id、中文名、稀有度、技能罪孽）
- ``D:/LCWA/.agent-work/lang/identities.json``：中文名补充
- ``D:/LCWA/.agent-work/skill-index/skills_clean.json``：E.G.O 技能名（中文）
- ``.agent_work/wiki/%E4%BA%BA%E6%A0%BC_.html``：wikiwiki 人格一览（日文名、编号）
- ``.agent_work/wiki/E.G.O_.html``：wikiwiki E.G.O 一览（日文名、风险等级）
- ``.agent_work/wiki/idpages/<id>.html``：新增人格的详情页（星级、技能罪孽）

用法::

    python scripts/build_roster.py            # 写入 data/roster/
"""

from __future__ import annotations

import json
import os
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
LCWA = Path("D:/LCWA")
DEFAULT_LANG = "D:/steam/steamapps/common/Limbus Company/LimbusCompany_Data/lang/LLC_zh-CN"
LANG = Path(os.environ.get("SCHEMACRAFT_LANG_DIR", DEFAULT_LANG))
WIKI = ROOT / ".agent_work" / "wiki"
OUT = ROOT / "data" / "roster"

SINNER_SLUGS = [
    ("イサン", "01", "李箱"),
    ("ファウスト", "02", "浮士德"),
    ("ドンキホーテ", "03", "堂吉诃德"),
    ("良秀", "04", "良秀"),
    ("ムルソー", "05", "默尔索"),
    ("ホンル", "06", "鸿璐"),
    ("ヒースクリフ", "07", "希斯克利夫"),
    ("イシュメール", "08", "以实玛利"),
    ("ロージャ", "09", "罗佳"),
    ("シンクレア", "10", "辛克莱"),
    ("ウーティス", "11", "奥提斯"),
    ("グレゴール", "12", "格里高尔"),
]
SINNER_BY_JP = {jp: (idx, zh) for jp, idx, zh in SINNER_SLUGS}
SINNER_BY_INDEX = {idx: (jp, zh) for jp, idx, zh in SINNER_SLUGS}

SIN_EN_ZH = {
    "wrath": "愤怒",
    "lust": "色欲",
    "sloth": "怠惰",
    "gluttony": "暴食",
    "gloom": "忧郁",
    "pride": "傲慢",
    "envy": "嫉妒",
}
SIN_JP_ZH = {
    "憤怒": "愤怒",
    "色欲": "色欲",
    "怠惰": "怠惰",
    "暴食": "暴食",
    "憂鬱": "忧郁",
    "傲慢": "傲慢",
    "嫉妬": "嫉妒",
}
RISK = {"Z": "zayin", "T": "teth", "H": "he", "W": "waw", "A": "aleph"}



def _load_json(path: Path) -> object:
    return json.loads(path.read_text(encoding="utf-8"))


def _wiki_rows(page: Path, table_index: int, name_column: str) -> list[dict[str, str]]:
    """读取 wikiwiki 一览表中的行；找不到 pandas 时给出清晰错误。"""
    import pandas as pd

    tables = pd.read_html(str(page))
    frame = tables[table_index]
    frame.columns = [str(c) for c in frame.columns]
    rows: list[dict[str, str]] = []
    for _, row in frame.iterrows():
        name = row.get(name_column)
        if not isinstance(name, str) or not name.strip():
            continue
        rows.append({str(k): str(v) for k, v in row.items()})
    return rows


def _identity_pages() -> dict[str, dict[str, object]]:
    """解析新增人格详情页：星级与 S1/S2/S3 罪孽。"""
    result: dict[str, dict[str, object]] = {}
    for path in sorted((WIKI / "idpages").glob("*.html")):
        ident = path.stem
        html = path.read_text(encoding="utf-8", errors="ignore")
        import pandas as pd

        tables = pd.read_html(str(path))
        rarity = None
        for frame in tables:
            for _, row in frame.iterrows():
                cells = [str(v) for v in row.tolist() if str(v) not in ("nan", "None", "")]
                if "星" in cells:
                    stars = cells[cells.index("星") + 1] if cells.index("星") + 1 < len(cells) else ""
                    rarity = len(stars) if stars.strip("0") == "" else None
        sins: dict[int, str] = {}
        for frame in tables:
            if frame.shape[1] < 3:
                continue
            for _, row in frame.iterrows():
                cells = [str(v) for v in row.tolist()]
                if len(cells) >= 3 and cells[0] in ("スキル1", "スキル2", "スキル3") and cells[1] in SIN_JP_ZH:
                    sins[int(cells[0][-1])] = SIN_JP_ZH[cells[1]]
        header = re.search(r"<h1[^>]*>(.*?)</h1>", html, re.S)
        name_jp, sinner_jp = None, None
        if header:
            parts = re.sub(r"<[^>]+>", "", header.group(1)).strip().split("/")
            if len(parts) >= 3:
                sinner_jp, name_jp = parts[1], parts[-1]
        result[ident] = {
            "rarity": rarity,
            "sins": [sins.get(i) for i in (1, 2, 3)],
            "date": _implementation_date(html),
            "name_jp": name_jp,
            "sinner_jp": sinner_jp,
        }
    return result


def _implementation_date(html: str) -> str | None:
    match = re.search(r"(20\d{2})/(\d{1,2})/(\d{1,2})", html)
    if not match:
        return None
    return f"{match.group(1)}-{int(match.group(2)):02d}-{int(match.group(3)):02d}"


def _lcwa_identities() -> dict[str, dict[str, object]]:
    result: dict[str, dict[str, object]] = {}
    for path in sorted((LCWA / "assets/templates/dark/share/identity").glob("*/*/info.json")):
        info = _load_json(path)
        assert isinstance(info, dict)
        sins = [SIN_EN_ZH.get(str(skill.get("sin")), str(skill.get("sin"))) for skill in info.get("skills", [])]
        result[str(info["id"])] = {
            "id": str(info["id"]),
            "name_zh": str(info["name"]["zh"]),
            "name_jp": None,
            "rarity": int(info.get("rarity") or 0),
            "sins": sins[:3],
            "sinner": str(info["id"])[1:3],
        }
    return result


def _lcwa_names() -> dict[str, dict[str, str]]:
    data = _load_json(LCWA / ".agent-work/lang/identities.json")
    assert isinstance(data, dict)
    return {str(k): {"sinner": str(v.get("sinner", "")), "title": str(v.get("title", ""))} for k, v in data.items()}


def _lcwa_egos() -> dict[str, str]:
    data = _load_json(LCWA / ".agent-work/skill-index/skills_clean.json")
    assert isinstance(data, dict)
    names: dict[str, str] = {}
    for key, value in data.items():
        if not key.startswith("ego:"):
            continue
        for skill in value.get("skills", []):
            names.setdefault(str(skill["id"])[1:5], str(skill["name"]))
    return names


def _game_titles(filename: str) -> dict[str, str]:
    """游戏汉化包里的 id → 名称（去掉换行、合并空白）。"""
    path = LANG / filename
    if not path.exists():
        print(f"[warn] 找不到汉化包 {path}", file=sys.stderr)
        return {}
    data = _load_json(path)
    assert isinstance(data, dict)
    names = {}
    for item in data["dataList"]:
        raw = str(item.get("title") or item.get("name") or "")
        names[str(item["id"])] = " ".join(raw.split())
    return names


def _game_ego_names() -> dict[str, str]:
    return dict(_game_titles("Egos.json").items())


def build_identities() -> dict[str, dict[str, object]]:
    roster = _lcwa_identities()
    ages = _identity_pages()
    wiki_rows = _wiki_rows(WIKI / "%E4%BA%BA%E6%A0%BC_.html", 4, "人格")
    lang = _lcwa_names()
    titles = _game_titles("Personalities.json")
    for row in wiki_rows:
        code = row.get("#", "")
        if not code.isdigit():
            continue
        ident = "1" + code.zfill(4)
        name_jp = row["人格"]
        sinner_jp = row["囚人"]
        entry = roster.get(ident)
        if entry is not None:
            entry["name_jp"] = name_jp
            continue
        page = ages.get(ident, {})
        if not page:
            print(f"[warn] 缺少 {ident} 的详情页", file=sys.stderr)
        sins = page.get("sins") or [None, None, None]
        roster[ident] = {
            "id": ident,
            "name_zh": titles.get(ident) or lang.get(ident, {}).get("title") or None,
            "name_jp": name_jp,
            "rarity": page.get("rarity") if page.get("rarity") is not None else 0,
            "cost": None,
            "sins": sins,
            "sinner": SINNER_BY_JP.get(sinner_jp, (None, None))[0],
            "date": page.get("date"),
        }
    # 一览表尚未收录、但已有详情页的新人格
    for ident, page in sorted(ages.items()):
        if ident in roster:
            continue
        roster[ident] = {
            "id": ident,
            "name_zh": titles.get(ident) or lang.get(ident, {}).get("title") or None,
            "name_jp": page.get("name_jp"),
            "rarity": page.get("rarity") if page.get("rarity") is not None else 0,
            "cost": None,
            "sins": page.get("sins") or [None, None, None],
            "sinner": SINNER_BY_JP.get(str(page.get("sinner_jp")), (None, None))[0],
            "date": page.get("date"),
        }
    for entry in roster.values():
        ident = str(entry["id"])
        entry["name_zh"] = (
            titles.get(ident) or entry.get("name_zh") or lang.get(ident, {}).get("title") or None
        )
    return roster


def build_egos() -> dict[str, dict[str, object]]:
    zh = _lcwa_egos()
    game = _game_ego_names()
    rows = _wiki_rows(WIKI / "E.G.O_.html", 5, "E.G.O")
    roster: dict[str, dict[str, object]] = {}
    for row in rows:
        code = row.get("#", "")
        if not code.isdigit():
            continue
        ident = "2" + code.zfill(4)
        risk = RISK.get(row.get("★", "").strip())
        sinner_jp = row.get("囚人", "")
        roster[ident] = {
            "id": ident,
            "name_zh": game.get(ident) or zh.get(code.zfill(4)),
            "name_jp": row["E.G.O"],
            "rarity": risk,
            "sinner": SINNER_BY_JP.get(sinner_jp, (None, None))[0],
        }
    return roster


def _existing_items(sub: str) -> dict[str, dict[str, object]]:
    """旧名单里已有人格/EGO 条目（保留手动回填的 cost 等字段）。"""
    result: dict[str, dict[str, object]] = {}
    for path in sorted((OUT / sub).glob("*.json")):
        body = _load_json(path)
        if isinstance(body, dict):
            for item in body.get("items", []):
                if isinstance(item, dict) and "id" in item:
                    result[str(item["id"])] = item
    return result


def write_roster(identities: dict[str, dict[str, object]], egos: dict[str, dict[str, object]]) -> None:
    for sub, payload in (("identities", identities), ("egos", egos)):
        old = _existing_items(sub)
        for ident, item in payload.items():
            prev = old.get(ident)
            if prev is not None:
                known_cost = prev.get("cost")
                merged = dict(prev)
                merged.update(item)
                if known_cost is not None:
                    merged["cost"] = known_cost
                payload[ident] = merged
            if sub == "identities":
                payload[ident].setdefault("cost", None)
        (OUT / sub).mkdir(parents=True, exist_ok=True)
        for jp, idx, zh in SINNER_SLUGS:
            items = [v for v in payload.values() if v.get("sinner") == idx]
            items.sort(key=lambda v: str(v["id"]))
            body = {
                "sinner": jp,
                "sinner_zh": zh,
                "sinner_index": idx,
                "count": len(items),
                "items": items,
            }
            path = OUT / sub / f"{idx}_{zh}.json"
            path.write_text(json.dumps(body, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
            print(f"wrote {path.relative_to(ROOT)} ({len(items)})")


def main() -> None:
    identities = build_identities()
    egos = build_egos()
    missing_zh = [e["id"] for e in identities.values() if not e.get("name_zh")]
    print(f"人格 {len(identities)}，缺中文名 {len(missing_zh)}：{missing_zh}")
    print(f"E.G.O {len(egos)}，缺中文名 {[e['id'] for e in egos.values() if not e.get('name_zh')]}")
    write_roster(identities, egos)


if __name__ == "__main__":
    main()
