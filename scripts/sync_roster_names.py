"""按游戏 ID 合并零协和本机三套官方语言，不覆盖 cost 与权重。"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PREVIEW = {
    "10817": (
        "Haute Couture::Le Noir B2F Dyehouse",
        "오트쿠튀르:: 르누아르 B2F 염색실",
        "オートクチュール::ル・ノワール B2F染色室",
    ),
    "20311": ("TV Special: Christmas Shift", "특별 편성 : 크리스마스의 노동", "特別編成：クリスマスの労働"),
}


def sync(game: Path, roster: Path) -> None:
    changes = {}
    for group, filename, field in (("identities", "Personalities", "title"), ("egos", "Egos", "name")):
        names = {}
        for lang in ("zh", "en", "kr", "jp"):
            source = (
                game / "lang/LLC_zh-CN" / f"{filename}.json"
                if lang == "zh"
                else game / "Assets/Resources_moved/Localize" / lang / f"{lang.upper()}_{filename}.json"
            )
            items = json.loads(source.read_text(encoding="utf-8-sig"))["dataList"]
            names[lang] = {str(i["id"]): " ".join(i[field].split()) for i in items if i.get(field)}
        for path in sorted((roster / group).glob("*.json")):
            data = json.loads(path.read_text(encoding="utf8"))
            for item in data["items"]:
                key = item["id"]
                if key in PREVIEW and not any(key in names[lang] for lang in names):
                    item["name_en"], item["name_kr"], item["name_jp"] = PREVIEW[key]
                    item["preview"] = True
                else:
                    for lang, lookup in names.items():
                        if not lookup.get(key):
                            raise ValueError(f"{key} 缺少 {lang} 名称")
                        item[f"name_{lang}"] = lookup[key]
                    item.pop("preview", None)
            changes[path] = json.dumps(data, ensure_ascii=False, indent=2) + "\n"
    for path, text in changes.items():
        path.write_text(text, encoding="utf8")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("game_data", type=Path, help="LimbusCompany_Data 目录")
    sync(parser.parse_args().game_data, ROOT / "data/roster")
