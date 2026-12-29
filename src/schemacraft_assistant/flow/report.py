"""Battle report screen matching (shared by flow-report)."""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

import cv2
import numpy as np

from . import rewardpick as rp
from .labels import label_key, ui_matches


def compact_texts(texts: dict[str, str]) -> dict[str, str]:
    return {k: "".join(v.split()) for k, v in texts.items()}


def is_report(texts: dict[str, str]) -> bool:
    """战斗报告页：标题「战斗报告」+ 按钮「确认」都在。"""
    compact = compact_texts(texts)
    return ui_matches("战斗报告", compact.get("sign_ocr_1", "")) and ui_matches("确认", compact.get("sign_ocr_2", ""))


RETRY_BOX = (1683, 1269, 355, 90)
BANNER = (800, 1110, 936, 120)


@dataclass(frozen=True)
class Outcome:
    action: str
    remaining: int | None = None


def parse_retry(text: str) -> int | None:
    compact = label_key(text)
    match = re.search(r"重试[^0-9]{0,4}([12])(?![0-9])", compact)
    return int(match[1]) if match else None


def read_outcome(bgr: Any) -> Outcome:
    """战斗报告标题与确认已命中。先看重试，按钮文字不清时不能直接点确认。"""
    scale = bgr.shape[1] / 2560
    retry = rp._crop(bgr, rp._scale_rect(RETRY_BOX, scale))
    banner = rp._crop(bgr, rp._scale_rect(BANNER, scale))
    if not retry.size or not banner.size:
        return Outcome("unclear")
    if float((retry.min(2) > 100).mean()) > 0.008:
        for region in (retry, cv2.resize(retry, (710, 180))):
            remaining = parse_retry(rp._ocr_any(region))
            if remaining is not None:
                return Outcome("retry", remaining)
        return Outcome("unclear")
    # 报告下方 FAILED 为暗红色，SUCCESS 为暗蓝色。
    b, g, r = cv2.split(banner.astype(np.int16))
    red = float((r - np.maximum(g, b) > 12).mean())
    blue = float((b - np.maximum(g, r) > 12).mean())
    if red > 0.10 and red > blue * 2:
        return Outcome("exhausted", 0)
    if blue > 0.10 and blue > red * 2:
        return Outcome("victory")
    return Outcome("unclear")
