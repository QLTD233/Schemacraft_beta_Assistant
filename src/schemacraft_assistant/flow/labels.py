"""固定界面提示的 OCR 容错。保留原始文字供数字、卡名和日志使用。"""
from __future__ import annotations

import re
import unicodedata
from difflib import SequenceMatcher

_EGO = re.compile(r"E[\W_]*[GC6][\W_]*(?:[O0〇]|°C?)(?!/)", re.I)
_VARIANTS = str.maketrans("確認換選擇裝備編戰鬥獎勵殘絕進繼續圖式", "确认换选择装备编战斗奖励残绝进继续图式")
_LOOKALIKE = str.maketrans("01|58", "OIISB")


def normalize_ego(text: str) -> str:
    return _EGO.sub("E.G.O", unicodedata.normalize("NFKC", text))


def label_key(text: str) -> str:
    text = normalize_ego(text).upper().translate(_VARIANTS)
    return "".join(c for c in text if c.isalnum())


def ui_matches(expected: str, actual: str) -> bool:
    """短操作词保留两个关键字。较长标题容许少量漏字、错字和插字。"""
    want, got = label_key(expected), label_key(actual)
    if not want or not got:
        return False
    if want in ("确认", "确定", "替换", "拒绝", "选择") and any(
            prefix + want in got for prefix in ("不", "无法", "未")):
        return False
    if want in got:
        return True
    if len(want) == 2 and len(got) == 3 and got[0] + got[-1] == want and got[1].isascii():
        return True
    if want in ("确认", "确定"):
        return any(s in got for s in ("确认", "确定", "确人", "确仞"))
    if want == "替换":
        return any(s in got for s in ("替焕", "替挽", "替奂"))
    if any("A" <= c <= "Z" for c in want) and not any(c.isdigit() for c in want):
        want, got = want.translate(_LOOKALIKE), got.translate(_LOOKALIKE)
        if want in got:
            return True
    if len(want) < 4 or any(c.isdigit() for c in want):
        return False
    if want == "进入表象" and "退出" in got:
        return False
    # 在长文本中按连续窗口比较，避免从相距很远的几个字拼出标题。
    errors = 2 if len(want) >= 8 else 1
    for size in range(len(want) - errors, min(len(got), len(want) + errors) + 1):
        for start in range(len(got) - size + 1):
            part = got[start:start + size]
            blocks = SequenceMatcher(None, want, part, autojunk=False).get_matching_blocks()
            if sum(b.size for b in blocks) >= max(len(want), size) - errors:
                return True
    return False
