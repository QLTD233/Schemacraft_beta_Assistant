"""Run one flow step: locate the screen, then act, with retry rules.

A scenario folder may contain ``rules.json`` describing, per step:

    {
      "steps": {
        "1": {
          "min_matches": 2,                       # 4 中 2 之类的宽松判定
          "texts": {"sign_ocr_1": "图式构筑通行证", "sign_ocr_2": "进入"},
          "click": "sign_ocr_1",                  # 点这个 ROI
          "expect_next": "2"                      # 点完应到达的步骤
        }
      }
    }

If ``rules.json`` is absent the defaults are: every sign/text must pass and no
click is performed (``flow run`` then behaves like a one-shot detector).
"""

from __future__ import annotations

import contextlib
import json
import random
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import numpy as np

from ..capture.frame import Frame
from ..capture.input import InputError, click, move_to
from ..capture.recovery import active_time
from ..waiting import PAGE_TIMEOUT
from . import japanese
from .labels import ui_matches
from .screens import FlowError, ScreenBook, ScreenMatch, ScreenSpec, normalize_text
from .state import STATE_THRESHOLD, state_score

DEFAULT_ATTEMPTS = 120
DEFAULT_INTERVAL = 0.5
ICON_THRESHOLD = 0.75
TEXT_OVERLAP = 0.6


class FlowTimeout(FlowError):
    """Raised when the expected screen did not appear within the retry budget."""


@dataclass(frozen=True)
class StepRule:
    key: str
    screen: str | None = None
    min_matches: int | None = None
    texts: dict[str, str] = field(default_factory=dict)
    signals: dict[str, str] = field(default_factory=dict)
    signal_min: int = 1
    click: str | None = None
    expect_next: str | None = None
    gone: tuple[str, ...] = ()
    expect: dict[str, str] = field(default_factory=dict)
    expect_signs: dict[str, float] = field(default_factory=dict)
    expect_states: dict[str, float] = field(default_factory=dict)
    red_roi: str | None = None
    red_diff: int = 35
    red_min: int = 20
    red_r_in: int = 34
    red_r_out: int = 58
    expect_timeout: float = PAGE_TIMEOUT
    wait: float = 0.8
    note: str = ""


def _char_overlap(expected: str, actual: str) -> float:
    if not expected:
        return 1.0
    expected_chars = set(expected)
    if not expected_chars:
        return 1.0
    return len(expected_chars & set(actual)) / len(expected_chars)


def text_matches(expected: str, actual: str) -> bool:
    want = normalize_text(expected)
    got = normalize_text(actual)
    if not want:
        return True
    if not got:
        return False
    return ui_matches(expected, actual) or want in got or _char_overlap(want, got) >= TEXT_OVERLAP


@dataclass
class StepEvaluation:
    spec: ScreenSpec
    score: float
    checks: list[tuple[str, bool]]
    match: ScreenMatch

    @property
    def hits(self) -> int:
        return sum(1 for _name, ok in self.checks if ok)

    def passed(self, rule: StepRule) -> bool:
        need = rule.min_matches if rule.min_matches is not None else len(self.checks)
        return self.hits >= need


def load_rules(scenario_dir: Path) -> dict[str, StepRule]:
    """Load ``rules.json`` from a scenario folder; missing file -> empty."""

    path = scenario_dir / "rules.json"
    if not path.exists():
        return {}
    try:
        raw = json.loads(path.read_text("utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise FlowError(f"rules.json 读取失败: {exc}") from exc
    steps = raw.get("steps") or {}
    rules: dict[str, StepRule] = {}
    for key, data in steps.items():
        if not isinstance(data, dict):
            raise FlowError(f"rules.json 的步骤 {key} 不是对象")
        rules[str(key)] = StepRule(
            key=str(key),
            screen=str(data["screen"]) if data.get("screen") else None,
            min_matches=data.get("min_matches"),
            texts=dict(data.get("texts") or {}),
            signals=dict(data.get("signals") or {}),
            signal_min=int(data.get("signal_min") or 1),
            click=data.get("click"),
            expect_next=data.get("expect_next"),
            gone=tuple(str(item) for item in (data.get("gone") or ())),
            expect={str(k): str(v) for k, v in (data.get("expect") or {}).items()},
            expect_signs={str(k): float(v) for k, v in (data.get("expect_signs") or {}).items()},
            expect_states={str(k): float(v) for k, v in (data.get("expect_states") or {}).items()},
            red_roi=str(data["red_roi"]) if data.get("red_roi") else None,
            red_diff=int(data.get("red_diff") or 35),
            red_min=int(data.get("red_min") or 20),
            red_r_in=int(data.get("red_r_in") or 34),
            red_r_out=int(data.get("red_r_out") or 58),
            expect_timeout=float(data.get("expect_timeout") or PAGE_TIMEOUT),
            wait=float(data.get("wait") or 0.8),
            note=str(data.get("note") or ""),
        )
    return rules


class FlowRunner:
    """Locate a screen (with retries) and click a named ROI."""

    def __init__(
        self,
        book: ScreenBook,
        window: Any,
        *,
        ocr: bool = True,
        attempts: int = DEFAULT_ATTEMPTS,
        interval: float = DEFAULT_INTERVAL,
        log: Any = None,
    ) -> None:
        self.book = book
        self.window = window
        self.ocr = ocr
        self.attempts = attempts
        self.interval = interval
        self._log = log or (lambda _msg: None)

    # -- capture ---------------------------------------------------------
    def grab(self) -> Frame:
        try:
            frame: Frame = self.window.grab()
        except Exception as exc:  # pragma: no cover - capture failure passthrough
            raise FlowError(f"截图失败: {exc}") from exc
        return frame

    # -- evaluate --------------------------------------------------------
    def evaluate(self, frame: Frame, spec: ScreenSpec, rule: StepRule) -> StepEvaluation:
        match = self.book.match_frame(frame, spec, ocr=self.ocr)
        checks: list[tuple[str, bool]] = []
        home = spec.key == "入口+初始/1"
        for name, score in match.sign_scores.items():
            if home and name == "sign_2":
                continue
            checks.append((name, score >= ICON_THRESHOLD))
        if spec.state_glyphs:
            if frame.pixels is None:
                raise FlowError("frame has no pixels")
            bgr = np.frombuffer(frame.pixels, np.uint8).reshape(frame.height, frame.width, 3)
            scale = frame.width / max(1, spec.width)
            for state in spec.states:
                bx, by, bw, bh = _scale_box(state.box, scale)
                patch = bgr[by:by + bh, bx:bx + bw]
                score = state_score(spec.state_glyphs.get(state.name), patch)
                match.state_scores[state.name] = score
                checks.append((state.name, score >= STATE_THRESHOLD))
        texts = self._read_texts(frame, spec, rule.texts)
        for name, expected in rule.texts.items():
            checks.append((name, text_matches(expected, texts.get(name, ""))))
        if home and self.ocr and not any(ok for _, ok in checks) and frame.pixels:
            from .entry import read_entry_button

            rgb = np.frombuffer(frame.pixels, np.uint8).reshape(frame.height, frame.width, 3)
            button = read_entry_button(rgb, width=frame.width)
            checks.append(("sign_ocr_2", button.allowed or button.restart))
        merged = dict(match.texts)
        merged.update(texts)
        ev = StepEvaluation(spec=spec, score=match.score, checks=checks, match=match)
        ev.match.texts = merged
        return ev

    def red_pixels(self, frame: Frame, spec: ScreenSpec, name: str, rule: StepRule) -> int:
        """Count "glowing red" pixels on a ring around a ROI (state, not hover)."""

        box = spec.text_boxes().get(name) or spec.sign_boxes().get(name)
        if box is None:
            raise FlowError(f"画面 {spec.key} 没有名为 {name} 的 ROI")
        if frame.pixels is None:
            raise FlowError("frame has no pixels")
        scale = frame.width / max(1, spec.width)
        x, y, w, h = _scale_box(box, scale)
        cx, cy = x + w / 2, y + h / 2
        array = np.frombuffer(frame.pixels, np.uint8).reshape(frame.height, frame.width, 3).astype(np.int16)
        ys, xs = np.ogrid[: frame.height, : frame.width]
        ring = ((xs - cx) ** 2 + (ys - cy) ** 2 >= rule.red_r_in**2) & (
            (xs - cx) ** 2 + (ys - cy) ** 2 <= rule.red_r_out**2
        )
        red = array[:, :, 0] - np.maximum(array[:, :, 1], array[:, :, 2])
        return int((red[ring] > rule.red_diff).sum())

    def read_texts(self, frame: Frame, spec: ScreenSpec) -> dict[str, str]:
        return self._read_texts(frame, spec)

    def _read_texts(
        self, frame: Frame, spec: ScreenSpec, expected: dict[str, str] | None = None
    ) -> dict[str, str]:
        if not self.ocr or not spec.texts:
            return {}
        scale = frame.width / max(1, spec.width)
        return read_texts_at_scale(frame, spec.text_boxes(), scale, expected)

    # -- retrying locate -------------------------------------------------
    def locate(self, spec: ScreenSpec, rule: StepRule) -> tuple[Frame, StepEvaluation]:
        return self.locate_with(spec, rule, attempts=self.attempts)

    def locate_with(
        self, spec: ScreenSpec, rule: StepRule, *, attempts: int
    ) -> tuple[Frame, StepEvaluation]:
        last: StepEvaluation | None = None
        deadline = active_time() + PAGE_TIMEOUT
        for attempt in range(1, attempts + 1):
            frame = self.grab()
            ev = self.evaluate(frame, spec, rule)
            last = ev
            if ev.passed(rule):
                self._log(f"识别到 {spec.key}（{attempt}/{self.attempts}，{ev.hits}/{len(ev.checks)} 项）")
                return frame, ev
            if active_time() >= deadline:
                break
            self._log(f"第 {attempt}/{attempts} 次未识别到 {spec.key}，{self.interval:.2f}s 后重试")
            time.sleep(self.interval)
        detail = "；".join(f"{name}={'通过' if ok else '未通过'}" for name, ok in (last.checks if last else []))
        raise FlowTimeout(f"{attempts} 次仍未识别到 {spec.key}（{detail}）")

    # -- actions ---------------------------------------------------------
    def click_roi(self, spec: ScreenSpec, frame: Frame, name: str) -> tuple[int, int]:
        box = spec.text_boxes().get(name) or spec.sign_boxes().get(name)
        if box is None:
            raise FlowError(f"画面 {spec.key} 没有名为 {name} 的 ROI")
        scale = frame.width / max(1, spec.width)
        x, y, w, h = _scale_box(box, scale)
        cx, cy = int(x + w / 2), int(y + h / 2)
        try:
            click(self.window, cx, cy)
        except InputError as exc:
            raise FlowError(f"点击失败: {exc}") from exc
        self._log(f"已点击 {name} → ({cx}, {cy})")
        self.park_cursor(frame.width, frame.height)
        return cx, cy

    def park_cursor(self, width: int, height: int) -> None:
        """Move the pointer to a random spot in the bottom-right 10-15 px corner.

        Keeping the pointer off the UI keeps hover glows out of later checks, and a
        small random jitter avoids triggering the same hover target twice in a row.
        """

        x = max(1, width - random.randint(10, 15))
        y = max(1, height - random.randint(10, 15))
        with contextlib.suppress(Exception):
            move_to(self.window, x, y)


def _scale_box(box: tuple[int, int, int, int], scale: float) -> tuple[int, int, int, int]:
    x, y, w, h = box
    return round(x * scale), round(y * scale), round(w * scale), round(h * scale)


def read_texts_at_scale(
    frame: Frame,
    boxes: dict[str, tuple[int, int, int, int]],
    scale: float,
    expected: dict[str, str] | None = None,
) -> dict[str, str]:
    """OCR each ``sign_ocr_*`` region of a frame."""

    from .ocr import read_region

    if frame.pixels is None:
        raise FlowError("frame has no pixels")
    rgb = np.frombuffer(frame.pixels, np.uint8).reshape(frame.height, frame.width, 3)
    out: dict[str, str] = {}
    for name, box in boxes.items():
        x, y, w, h = _scale_box(japanese.box(box), scale)
        crop = rgb[max(0, y) : y + h, max(0, x) : x + w]
        if crop.size == 0:
            out[name] = ""
            continue
        out[name] = read_region(crop, expected=(expected or {}).get(name, ""))
    return out


__all__ = [
    "DEFAULT_ATTEMPTS",
    "DEFAULT_INTERVAL",
    "ICON_THRESHOLD",
    "FlowRunner",
    "FlowTimeout",
    "StepEvaluation",
    "StepRule",
    "load_rules",
    "read_texts_at_scale",
    "text_matches",
]

