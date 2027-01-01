"""日语游戏界面适配。只在本次任务指定日语时加载模型和词表。"""
from __future__ import annotations

import json
import os
import re
import unicodedata
from collections.abc import Sequence
from difflib import SequenceMatcher
from functools import lru_cache
from pathlib import Path
from typing import Any

import cv2
import numpy as np

from .labels import normalize_ego, ui_matches

ROOT = Path(__file__).parent / "assets" / "ja"
Box = tuple[int, int, int, int]


def enabled() -> bool:
    return os.environ.get("SCHEMACRAFT_LANGUAGE") == "ja"


@lru_cache(maxsize=1)
def data() -> dict[str, Any]:
    return dict(json.loads((ROOT / "dictionary.json").read_text("utf8")))


def box(rect: Box) -> Box:
    if enabled():
        alt = data()["boxes"].get(",".join(map(str, rect)))
        if alt:
            return alt[0], alt[1], alt[2], alt[3]
    return rect


@lru_cache(maxsize=1)
def model() -> tuple[Any, list[str]]:
    import onnxruntime as ort

    options = ort.SessionOptions()
    options.intra_op_num_threads = 3
    net = ort.InferenceSession(str(ROOT / "jp.onnx"), options, providers=["CPUExecutionProvider"])
    return net, ["", *net.get_modelmeta().custom_metadata_map["character"].splitlines(), " "]


def raw(img: Any) -> str:
    if not img.size or img.max() - img.min() < 15:
        return ""
    net, chars = model()
    h, w = img.shape[:2]
    view = cv2.resize(img, (min(1536, max(12, round(w * 48 / h))), 48), interpolation=cv2.INTER_CUBIC)
    batch = (view.astype(np.float32) / 127.5 - 1).transpose(2, 0, 1)[None]
    ids = net.run(None, {net.get_inputs()[0].name: batch})[0][0].argmax(1)
    text = "".join(chars[k] for j, k in enumerate(ids) if k and (not j or k != ids[j-1]))
    return "".join(unicodedata.normalize("NFKC", text).split())


@lru_cache(maxsize=1)
def templates() -> dict[tuple[int, int], list[tuple[Any, str]]]:
    result: dict[tuple[int, int], list[tuple[Any, str]]] = {}
    for file, (_, label) in data()["templates"].items():
        tpl = cv2.imdecode(np.frombuffer((ROOT / file).read_bytes(), np.uint8), cv2.IMREAD_GRAYSCALE)
        if tpl is None:
            raise ValueError(file)
        result.setdefault(tpl.shape[:2], []).append((tpl, label))
    return result


def fixed(img: Any) -> str:
    for tpl, label in templates().get(img.shape[:2], []):
        gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
        score = cv2.matchTemplate(gray, tpl, cv2.TM_CCOEFF_NORMED)[0, 0]
        if score >= .93:
            return str(label)
        # 小窗口恢复到基准尺寸后笔画边缘变软，仅对接近命中的文字复核。
        if score >= .80 and label in {"拒绝", "随机编队"}:
            soft = cv2.GaussianBlur(tpl, (5, 5), 1.)
            if cv2.matchTemplate(gray, soft, cv2.TM_CCOEFF_NORMED)[0, 0] >= .93:
                return str(label)
    return ""


def key(text: str) -> str:
    return re.sub(r"[\W_]", "", unicodedata.normalize("NFKC", text).upper())


def nearest(text: str, names: dict[str, str], minimum: float) -> tuple[str, float]:
    value = key(text)
    if not value:
        return "", 0.
    scores: dict[str, float] = {}
    for jp, zh in names.items():
        score = SequenceMatcher(None, value, key(jp)).ratio()
        scores[zh] = max(score, scores.get(zh, 0.))
    ordered = sorted(scores, key=scores.__getitem__, reverse=True)
    if not ordered or scores[ordered[0]] < minimum:
        return "", 0.
    if len(ordered) > 1 and scores[ordered[0]] - scores[ordered[1]] < .045:
        return "", 0.
    return ordered[0], scores[ordered[0]]


def rows(img: Any, threshold: int) -> list[tuple[int, int, Any]]:
    mask = img.min(2) > threshold
    ys = np.where(mask.sum(1) >= 3)[0]
    parts = []
    for group in np.split(ys, np.where(np.diff(ys) > 4)[0]+1):
        if len(group) < 8:
            continue
        xs = np.where(mask[group].any(0))[0]
        top, bottom = int(group[0]), int(group[-1])
        parts.append((top, bottom, img[max(0, top-4):bottom+5, max(0, xs[0]-5):xs[-1]+6]))
    return parts


def card(img: Any, lexicon: Sequence[str], *, retry: Any = None, extended: Any = None) -> str:
    allowed = {key(n): n for n in lexicon}
    names = {jp: allowed[key(zh)] for group in ("人格", "E.G.O")
             for jp, zh in data()[group].items() if key(zh) in allowed}
    best = ("", 0.)
    for threshold in (145, 110, 175):
        text = "".join(raw(line) for _, _, line in rows(img, threshold))
        candidate = nearest(text, names, .64)
        if candidate[1] > best[1]:
            best = candidate
        if best[1] >= .90:
            break
    for view in (retry, extended):
        if view is None or best[1] >= 1.:
            continue
        for threshold in (145, 110):
            lines = [raw(line) for _, _, line in rows(view, threshold)]
            # 先尝试完整三行，再排除顶部的赛季行或底部的同步文字。
            for count in range(min(3, len(lines)), 0, -1):
                for start in range(len(lines) - count + 1):
                    candidate = nearest("".join(lines[start:start+count]), names, .64)
                    if candidate[1] > best[1]:
                        best = candidate
            if best[1] >= .90:
                break
    return best[0]


def panel(img: Any, names: Sequence[str]) -> list[tuple[str, float, int]]:
    allowed = {key(n): n for n in names}
    jp = {k: allowed[key(v)] for k, v in data()["人格"].items() if key(v) in allowed}
    lines = [(y, end, raw(line)) for y, end, line in rows(img, 145)
             if 10 <= end-y <= 32 and line.shape[1] <= 206]
    hits = []
    for i, (y, _end, text) in enumerate(lines):
        for j in range(i, min(i+3, len(lines))):
            if j > i:
                if lines[j][0]-lines[j-1][1] > 16:
                    break
                text += lines[j][2]
            name, score = nearest(text, jp, .72)
            if name:
                hits.append((name, score, (y+lines[j][1])//2))
    return sorted(hits, key=lambda v: -v[1])


def temptation(img: Any) -> str:
    text = raw(img).strip("ー-")
    for jp, zh in data()["罪人"].items():
        if jp in text and len(text.split(jp)[-1]) <= 3:
            name, _ = nearest(text.split(jp)[0], data()["人格"], .8)
            return name + zh if name else ""
    return ""


def translate(text: str) -> str:
    text = re.sub(r"再挑戦\(?残り回数([12])\)?", r"重试剩余\1次", text)
    text = re.sub(r"同期化([1-4])[段設]階", r"同步\1阶段", text)
    text = text.replace("ムルソ一", "ムルソー")
    text = normalize_ego(text)
    for jp in ("最終ボス戦闘", "ボス戦闘", "精鋭戦闘", "一般戦闘"):
        if jp in text:
            return str(data()["words"][jp])
    for group in ("罪人", "words"):
        for jp, zh in sorted(data()[group].items(), key=lambda pair: -len(pair[0])):
            text = text.replace(jp, zh)
    return text


def read(img: Any, expected: str = "") -> str:
    label = fixed(img)
    if label:
        return label
    text = raw(img)
    if img.shape[:2] == (96, 630) and "パック" in text:
        for jp, zh in data()["罪人"].items():
            if jp in text.split("パック")[0]:
                return str(zh) + "卡包"
    if img.shape[:2] == (59, 300):
        name, _ = nearest("".join(raw(v) for _, _, v in rows(img, 130)), data()["罪人"], .60)
        if name:
            return name
    if img.shape[:2] == (65, 456) and text.startswith("スキーマクリア"):
        return "图式通关奖励"
    result = translate(text)
    if expected and not ui_matches(expected, result) and img.shape[0] > 45:
        extra = translate("".join(raw(line) for _, _, line in rows(img, 130)))
        if ui_matches(expected, extra):
            return extra
    return result


def keyword(img: Any) -> str:
    for _, _, line in rows(img, 115):
        value = data()["卡包名"].get(raw(line))
        if value:
            return str(value)
    text = raw(img)
    for name in sorted(data()["卡包名"], key=len, reverse=True):
        if text.startswith(name):
            return str(data()["卡包名"][name])
    return nearest(text, data()["卡包名"], .65)[0]


def quota(img: Any, dual: bool) -> str:
    # 日语模型经常漏掉细斜杠。分行取数字，斜杠和名额仍须通过原有格式校验。
    regions = [(10, 49, 94, 151), (55, 94, 106, 164)] if dual else [(25, 80, 95, 165)]
    result = []
    for y, bottom, x, right in regions:
        crop = img[y:bottom, x:right]
        binary = cv2.cvtColor((crop[:, :, 2] > 130).astype(np.uint8)*255, cv2.COLOR_GRAY2BGR)
        for view in (crop, binary, crop[3:-3, 3:-4]):
            text = raw(view)
            if re.fullmatch(r"[0-3]/[1-3]", text):
                result.append(text)
                break
        else:
            if dual and y == 10 and full_first_row(crop):
                result.append("1/1")
            else:
                return ""
    prefix = "人格" if not dual and "人格" in raw(img[30:78, 7:91]) else ""
    return prefix + " ".join(result)


@lru_cache(maxsize=1)
def selected_pair() -> Any:
    buf = (ROOT / "selected.png").read_bytes()
    reference = cv2.imdecode(np.frombuffer(buf, np.uint8), cv2.IMREAD_COLOR)
    if reference is None:
        raise ValueError("selected.png")
    return reference[10:49, 94:151, 2]


def full_first_row(crop: Any) -> bool:
    return bool(cv2.matchTemplate(crop[:, :, 2], selected_pair(), cv2.TM_CCOEFF_NORMED)[0, 0] >= .92)
