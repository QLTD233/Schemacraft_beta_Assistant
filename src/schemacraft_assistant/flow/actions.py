"""Multi-step actions for a scenario (start game, walk menus, ...).

The small interpreter here is intentionally linear: locate a screen, read a
value, click, wait for the next screen (with a couple of retries), click again.
It is enough for the entry flow and keeps the retry rules in one place.
"""

from __future__ import annotations

import re
import time
from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Any

import numpy as np

from ..capture.input import InputError
from ..capture.recovery import active_time
from ..waiting import PAGE_TIMEOUT
from .entry import UNFINISHED_MESSAGE, wait_entry_button
from .runner import FlowRunner, FlowTimeout, StepRule, load_rules, text_matches
from .screens import FlowError, ScreenBook, ScreenSpec

_XP_PATTERN = re.compile(r"(\d+)/(\d+)")
_OCR_DIGITS = str.maketrans(
    {
        "O": "0",
        "Q": "0",
        "D": "0",
        "o": "0",
        "G": "6",
        "b": "6",
        "l": "1",
        "L": "1",
        "I": "1",
        "|": "1",
        "S": "5",
        "s": "5",
        "B": "8",
        "Z": "2",
        "T": "7",
    }
)
WEEKLY_DONE = 20
DEFAULT_WAIT = 0.8
DEFAULT_TIMEOUT = PAGE_TIMEOUT


def weekly_digits(frame: Any) -> tuple[int | None, int | None]:
    """只读取经验行的数字，跳过左侧汉字和上方的通行证等级进度。"""
    import cv2

    from . import digits, formation, japanese

    if not getattr(frame, "pixels", None):
        return None, None
    rgb = np.frombuffer(frame.pixels, np.uint8).reshape(frame.height, frame.width, 3)
    band = cv2.resize(rgb, (2560, 1440))[811:864, 350:590]
    if japanese.enabled():
        current, limit = parse_weekly_xp(japanese.read(band[:, :, ::-1]))
        if current is not None and limit and 0 <= current <= limit:
            return current, limit
    roi = band.max(axis=2)
    slash = digits._load_slash()
    if slash is None:
        return None, None
    readings: list[list[tuple[float, str]]] = []
    for threshold in (90, 100, 80, 110):
        mask = (roi > threshold).astype(np.uint8) * 255
        parts = sorted(cv2.connectedComponentsWithStats(mask)[2][1:].tolist())
        symbols = []
        centers = []
        for x, y, w, h, _ in parts:
            if not 27 <= h <= 36:
                continue
            centers.append(x + w / 2)
            glyph = cv2.resize(mask[y:y+h, x:x+w], (digits.GLYPH_W, digits.GLYPH_H))
            if digits._iou(glyph, slash) >= 0.75:
                symbols.append("/")
            else:
                symbols.append(str(formation._counter_digit(glyph)))
        readings.append(list(zip(centers, symbols, strict=True)))
        match = re.fullmatch(r"(\d+)/(\d+)", "".join(symbols))
        if match and 0 <= int(match[1]) <= int(match[2]) and int(match[2]) > 0:
            return int(match[1]), int(match[2])
    # 小尺寸下左右两侧字色不同。仅在字形位置一致且没有冲突读数时互补。
    for ref in readings:
        if not ref:
            continue
        aligned = [row for row in readings if len(row) == len(ref)
                   and all(abs(a[0]-b[0]) <= 2 for a, b in zip(ref, row, strict=True))]
        if len(aligned) < 2:
            continue
        votes = [{symbol for _, symbol in column if symbol != "None"} for column in zip(*aligned, strict=True)]
        if not all(len(v) == 1 for v in votes):
            continue
        match = re.fullmatch(r"(\d+)/(\d+)", "".join(next(iter(v)) for v in votes))
        if match and 0 <= int(match[1]) <= int(match[2]) and int(match[2]) > 0:
            return int(match[1]), int(match[2])
    return None, None


def parse_weekly_xp(text: str) -> tuple[int | None, int | None]:
    """Parse ``每周经验上限 36/1000`` -> ``(36, 1000)``; unparsable -> (None, None)."""

    compact = text.replace(" ", "").upper().translate(_OCR_DIGITS)
    match = _XP_PATTERN.search(compact)
    if not match:
        return None, None
    try:
        return int(match.group(1)), int(match.group(2))
    except ValueError:  # pragma: no cover - regex guarantees digits
        return None, None


@dataclass
class StepResult:
    screen: str
    hits: int
    checks: int
    texts: dict[str, str] = field(default_factory=dict)


class ScenarioActions:
    """High-level actions for one scenario, backed by :class:`FlowRunner`."""

    def __init__(
        self,
        book: ScreenBook,
        window: Any,
        scenario: str,
        *,
        ocr: bool = True,
        attempts: int = 120,
        interval: float = 0.5,
        log: Any = None,
    ) -> None:
        self.book = book
        self.window = window
        self.scenario = scenario
        self.attempts = attempts
        self.interval = interval
        self._log = log or (lambda _msg: None)
        self.rules = load_rules(book.root / scenario)
        self.runner = FlowRunner(
            book,
            window,
            ocr=ocr,
            attempts=attempts,
            interval=interval,
            log=self._log,
        )

    # -- primitives ------------------------------------------------------
    def rule_for(self, step: str) -> StepRule:
        return self.rules.get(str(step)) or StepRule(key=f"{self.scenario}/{step}")

    def screen(self, step: str) -> ScreenSpec:
        rule = self.rule_for(step)
        name = rule.screen or step
        return self.book.spec_like(f"{self.scenario}/{name}")

    def locate(self, step: str, *, attempts: int | None = None) -> tuple[Any, StepResult]:
        spec = self.screen(step)
        rule = self.rule_for(step)
        if attempts is None:
            frame, ev = self.runner.locate(spec, rule)
        else:
            frame, ev = self.runner.locate_with(spec, rule, attempts=attempts)
        return frame, StepResult(
            screen=spec.key,
            hits=ev.hits,
            checks=len(ev.checks),
            texts=dict(ev.match.texts),
        )

    def click(self, frame: Any, step: str, name: str) -> None:
        self.runner.click_roi(self.screen(step), frame, name)

    def read_texts(self, frame: Any, step: str) -> dict[str, str]:
        """Read every ``sign_ocr_*`` region of ``step`` from ``frame``."""

        spec = self.screen(step)
        return self.runner.read_texts(frame, spec)

    NUMBER_FIELDS = ("sign_ocr4", "sign_ocr5")

    def read_numbers(self, frame: Any, step: str) -> dict[str, Any]:
        """Read the ``X/Y`` labels of the identity screen (4_1)."""

        from .digits import read_number

        spec = self.screen(step)
        if frame.pixels is None:
            raise FlowError("frame has no pixels")
        scale = frame.width / max(1, spec.width)
        rgb = np.frombuffer(frame.pixels, np.uint8).reshape(frame.height, frame.width, 3)
        out: dict[str, Any] = {}
        for text in spec.texts:
            if text.name not in self.NUMBER_FIELDS:
                continue
            x, y, w, h = text.box
            x, y, w, h = (round(v * scale) for v in (x, y, w, h))
            out[text.name] = read_number(rgb[y : y + h, x : x + w])
        return out

    def switch_sinner(self, step: str, index: int, *, attempts: int = 3, wait: float = 0.6) -> tuple[str, str]:
        """Click ``sinner_sign_{index}`` and verify via OCR of ``sign_ocr6``.

        Returns ``(expected_name, last_ocr_text)``; they match on success.
        """

        from .sinners import matches, sign_region, sinner_name

        expected = sinner_name(index)
        frame, _result = self.locate(step)
        got = ""
        for attempt in range(1, attempts + 1):
            self.click(frame, step, sign_region(index))
            time.sleep(wait)
            frame = self.runner.grab()
            got = self.read_texts(frame, step).get("sign_ocr6", "")
            if matches(got, expected):
                self._log(f"已切到罪人 {index} {expected}（第 {attempt} 次点击）")
                return expected, got
            self._log(
                f"点击 {sign_region(index)} 后 OCR 得到 {got!r}，"
                f"与 {expected!r} 不符，重试（{attempt}/{attempts}）"
            )
        return expected, got

    def entry_button(self, *, attempts: int = 120) -> Any:
        """OCR 入口页按钮（进入/继续）与「重新开始」。"""

        def grab() -> tuple[np.ndarray[Any, Any], int]:
            frame = self.runner.grab()
            pixels = frame.pixels or b""
            rgb = np.frombuffer(pixels, np.uint8).reshape(frame.height, frame.width, 3)
            return rgb, frame.width

        return wait_entry_button(
            grab,
            attempts=attempts,
            interval=self.interval,
            log=self._log,
        )

    # -- composite -------------------------------------------------------
    def click_and_wait(
        self,
        frame: Any,
        step: str,
        click_name: str,
        expect_step: str,
        *,
        timeout: float = DEFAULT_TIMEOUT,
        retries: int = 2,
        wait: float = DEFAULT_WAIT,
    ) -> Any:
        """Click ``click_name``; if ``expect_step`` is not seen in ``timeout`` s, click again."""

        expect_spec = self.screen(expect_step)
        expect_rule = self.rule_for(expect_step)
        interval = self.interval
        attempts = max(1, round(timeout / interval))
        for attempt in range(1, retries + 1):
            self.click(frame, step, click_name)
            time.sleep(wait)
            try:
                frame2, _ev = self.runner.locate_with(expect_spec, expect_rule, attempts=attempts)
                self._log(f"已回到 {expect_spec.key}（第 {attempt} 次点击后）")
                return frame2
            except FlowTimeout:
                self._log(f"点击后 {timeout:.0f}s 内未看到 {expect_spec.key}，重试点击（{attempt}/{retries}）")
        raise FlowTimeout(f"{retries} 次点击后仍未回到 {expect_spec.key}")

    def wait_texts_gone(
        self, step: str, gone: tuple[str, ...], expected: dict[str, str], *, timeout: float = DEFAULT_TIMEOUT
    ) -> bool:
        """Wait until every ``gone`` text field stops matching ``expected``."""

        spec = self.screen(step)
        deadline = active_time() + timeout
        while active_time() < deadline:
            frame = self.runner.grab()
            texts = self.runner._read_texts(frame, spec)
            still = [name for name in gone if text_matches(expected.get(name, ""), texts.get(name, ""))]
            if not still:
                return True
            time.sleep(self.interval)
        return False

    def state_signs(self, step: str, frame: Any) -> dict[str, float]:
        """Score the state templates (``sign_*``) of one screen."""

        spec = self.screen(step)
        ev = self.runner.evaluate(frame, spec, self.rule_for(step))
        return dict(ev.match.sign_scores)

    def state_scores(self, step: str, frame: Any) -> dict[str, float]:
        spec = self.screen(step)
        return dict(self.runner.evaluate(frame, spec, self.rule_for(step)).match.state_scores)

    def red_count(self, step: str, frame: Any, name: str) -> int:
        spec = self.screen(step)
        return self.runner.red_pixels(frame, spec, name, self.rule_for(step))

    def wait_red_gone(self, step: str, *, timeout: float = DEFAULT_TIMEOUT) -> bool:
        rule = self.rule_for(step)
        assert rule.red_roi
        spec = self.screen(step)
        deadline = active_time() + timeout
        while active_time() < deadline:
            frame = self.runner.grab()
            if self.runner.red_pixels(frame, spec, rule.red_roi, rule) < rule.red_min:
                return True
            time.sleep(self.interval)
        return False

    def wait_states(self, step: str, expect: dict[str, float], *, timeout: float = DEFAULT_TIMEOUT) -> bool:
        spec = self.screen(step)
        deadline = active_time() + timeout
        while active_time() < deadline:
            frame = self.runner.grab()
            scores = self.runner.evaluate(frame, spec, self.rule_for(step)).match.state_scores
            if all(scores.get(name, 0.0) >= score for name, score in expect.items()):
                return True
            time.sleep(self.interval)
        return False

    def wait_signs(self, step: str, expect: dict[str, float], *, timeout: float = DEFAULT_TIMEOUT) -> bool:
        """Wait until every state template scores at least its threshold."""

        spec = self.screen(step)
        deadline = active_time() + timeout
        while active_time() < deadline:
            frame = self.runner.grab()
            scores = self.runner.evaluate(frame, spec, self.rule_for(step)).match.sign_scores
            if all(scores.get(name, 0.0) >= score for name, score in expect.items()):
                return True
            time.sleep(self.interval)
        return False

    def wait_expect(self, step: str, expect: dict[str, str], *, timeout: float = DEFAULT_TIMEOUT) -> bool:
        """Wait until every ``expect`` text matches the current frame."""

        spec = self.screen(step)
        deadline = active_time() + timeout
        while active_time() < deadline:
            frame = self.runner.grab()
            texts = self.runner._read_texts(frame, spec)
            missing = [n for n, e in expect.items() if not text_matches(e, texts.get(n, ""))]
            if not missing:
                return True
            time.sleep(self.interval)
        return False

    def wait_gone(self, step: str, *, timeout: float = DEFAULT_TIMEOUT) -> bool:
        """Wait until ``step`` no longer matches (e.g. after clicking 进入)."""

        spec = self.screen(step)
        rule = self.rule_for(step)
        deadline = active_time() + timeout
        while active_time() < deadline:
            frame = self.runner.grab()
            ev = self.runner.evaluate(frame, spec, rule)
            if not ev.passed(rule):
                return True
            time.sleep(self.interval)
        return False


def run_start(
    book: ScreenBook,
    window: Any,
    scenario: str,
    *,
    ocr: bool = True,
    log: Any = None,
    dry_run: bool = False,
    max_weekly_xp: int | None = None,
    weekly: bool | None = None,
) -> int:
    """主界面仅 weekly=True 时查看通行证。None 保留独立命令的上限参数行为。"""

    emit = log or print
    actions = ScenarioActions(book, window, scenario, ocr=ocr, log=emit)

    def check_entry(stage: str) -> int:
        reading = actions.entry_button(attempts=1)
        if reading.restart:
            emit(UNFINISHED_MESSAGE)
            return 7
        emit(f"{stage}：{reading.describe()}")
        return 0

    if weekly is False:
        try:
            frame1, _ = actions.locate("1")
        except FlowTimeout as exc:
            emit(f"未识别到图式构筑首页：{exc}")
            return 2
    else:
        try:
            frame2, res2 = actions.locate("2", attempts=1)
        except FlowTimeout:
            # Still on the entry screen: check the button first, then open the pass page.
            try:
                frame1, _res1 = actions.locate("1")
            except FlowTimeout as exc:
                emit(f"未识别到入口页或通行证页：{exc}")
                return 2
            code = check_entry("入口页")
            if code != 0:
                return code
            if dry_run:
                emit("dry-run 停在入口页，未打开通行证，未核验每周经验")
                return 0
            emit("当前在入口页，先打开通行证")
            actions.click(frame1, "1", "sign_ocr_1")
            try:
                frame2, res2 = actions.locate("2")
            except FlowTimeout as exc:
                emit(f"未进入通行证页：{exc}")
                return 2
        xp_text = res2.texts.get("sign_ocr_3", "")
        current, limit = weekly_digits(frame2)
        if current is None:
            current, limit = parse_weekly_xp(xp_text)
        if weekly and (current is None or not limit):
            for _ in range(3):
                time.sleep(0.4)
                frame2 = actions.runner.grab()
                current, limit = weekly_digits(frame2)
                if current is not None and limit:
                    break
        emit(f"每周经验：{current}/{limit}（原文：{xp_text or '未读到'}）")
        if weekly:
            if current is None or not limit:
                emit("未读清每周经验和上限，停止")
                return 9
            if current >= limit:
                emit("已达到每周上限")
                return WEEKLY_DONE
        if max_weekly_xp is not None and current is not None and current >= max_weekly_xp:
            emit(f"已达到设定的每周经验 {max_weekly_xp}，停止")
            return WEEKLY_DONE if weekly else 0
        if dry_run:
            emit("dry-run：到此为止")
            return 0
        try:
            frame1 = actions.click_and_wait(frame2, "2", "sign_1", "1", timeout=DEFAULT_TIMEOUT, retries=2)
        except FlowTimeout as exc:
            emit(f"返回入口失败：{exc}")
            return 3
    code = check_entry("入口页")
    if code != 0:
        return code
    if dry_run:
        return 0
    try:
        actions.click(frame1, "1", "sign_ocr_2")
        emit("已点击入口按钮")
    except (FlowError, InputError) as exc:
        emit(f"点击入口按钮失败：{exc}")
        return 4
    gone = actions.wait_gone("1", timeout=DEFAULT_TIMEOUT)
    emit("入口页已消失，进入下一阶段" if gone else "入口页仍在，请检查点击是否生效")
    return 0 if gone else 5


def run_step(
    book: ScreenBook,
    window: Any,
    scenario: str,
    step: str,
    *,
    ocr: bool = True,
    log: Any = None,
    dry_run: bool = False,
    timeout: float = DEFAULT_TIMEOUT,
) -> int:
    """One flow step from rules.json: locate, optional signal gate, click, verify."""

    emit = log or print
    actions = ScenarioActions(book, window, scenario, ocr=ocr, log=emit)
    return _execute_step(actions, scenario, step, emit=emit, dry_run=dry_run, timeout=timeout)


def run_steps(
    book: ScreenBook,
    window: Any,
    scenario: str,
    steps: Sequence[str],
    *,
    ocr: bool = True,
    log: Any = None,
    dry_run: bool = False,
) -> int:
    """Run several steps in order with one shared :class:`ScenarioActions`."""

    emit = log or print
    actions = ScenarioActions(book, window, scenario, ocr=ocr, log=emit)
    total = len(steps)
    for index, step in enumerate(steps, 1):
        emit(f"[{index}/{total}] 步骤 {scenario}/{step}")
        code = _execute_step(
            actions,
            scenario,
            step,
            emit=emit,
            dry_run=dry_run,
            timeout=DEFAULT_TIMEOUT,
        )
        if code != 0:
            emit(f"步骤 {step} 返回 {code}，停止")
            return code
    emit(f"全部 {total} 步完成")
    return 0


def _execute_step(
    actions: ScenarioActions,
    scenario: str,
    step: str,
    *,
    emit: Any,
    dry_run: bool,
    timeout: float,
) -> int:
    rule = actions.rule_for(step)
    try:
        frame, res = actions.locate(step)
    except FlowTimeout as exc:
        emit(f"未识别到 {scenario}/{step}：{exc}")
        return 2
    emit(f"命中 {res.screen}：{res.hits}/{res.checks} 项")
    for name, text in sorted(res.texts.items()):
        emit(f"  {name}: {text}")
    if rule.signals:
        matched = sum(1 for name, exp in rule.signals.items() if text_matches(exp, res.texts.get(name, "")))
        emit(f"页面信号：{matched}/{len(rule.signals)}（需要 {rule.signal_min}）")
        if matched < rule.signal_min:
            emit("没有该信号，已是目标状态，无需点击")
            return 0
    if dry_run:
        emit("dry-run：到此为止")
        return 0
    if rule.red_roi:
        count = actions.red_count(step, frame, rule.red_roi)
        emit(f"红光状态：{count} 像素（阈值 {rule.red_min}）")
        if count < rule.red_min:
            emit("状态已满足（无红光），无需操作")
            return 0
        if rule.click is None:
            emit("状态不符但未配置点击，结束")
            return 0
        try:
            actions.click(frame, step, rule.click)
        except (FlowError, InputError) as exc:
            emit(f"点击 {rule.click} 失败：{exc}")
            return 4
        time.sleep(rule.wait)
        ok = actions.wait_red_gone(step, timeout=rule.expect_timeout)
        emit("红光已消失，状态已重置" if ok else "等待红光消失超时")
        return 0 if ok else 3
    if rule.expect_states:
        scores = actions.state_scores(step, frame)
        satisfied = [n for n, need in rule.expect_states.items() if scores.get(n, 0.0) >= need]
        emit(f"状态检查：{len(satisfied)}/{len(rule.expect_states)} 项符合")
        if len(satisfied) == len(rule.expect_states):
            emit("状态已满足，无需操作")
            return 0
        if rule.click is None:
            emit("状态不符但未配置点击，结束")
            return 0
        try:
            actions.click(frame, step, rule.click)
        except (FlowError, InputError) as exc:
            emit(f"点击 {rule.click} 失败：{exc}")
            return 4
        time.sleep(rule.wait)
        ok = actions.wait_states(step, rule.expect_states, timeout=rule.expect_timeout)
        emit("状态已变为目标值" if ok else "状态等待超时")
        return 0 if ok else 3
    if rule.expect_signs:
        scores = actions.state_signs(step, frame)
        satisfied = [n for n, need in rule.expect_signs.items() if scores.get(n, 0.0) >= need]
        emit(f"状态模板：{len(satisfied)}/{len(rule.expect_signs)} 项命中")
        if len(satisfied) == len(rule.expect_signs):
            emit("状态已满足，无需操作")
            return 0
        if rule.click is None:
            emit("状态不符但未配置点击，结束")
            return 0
        try:
            actions.click(frame, step, rule.click)
        except (FlowError, InputError) as exc:
            emit(f"点击 {rule.click} 失败：{exc}")
            return 4
        time.sleep(rule.wait)
        ok = actions.wait_signs(step, rule.expect_signs, timeout=rule.expect_timeout)
        emit("状态已变为目标值" if ok else "状态等待超时")
        return 0 if ok else 3
    if rule.expect:
        satisfied = [n for n, e in rule.expect.items() if text_matches(e, res.texts.get(n, ""))]
        emit(f"状态检查：{len(satisfied)}/{len(rule.expect)} 项符合")
        if len(satisfied) == len(rule.expect):
            emit("状态已满足，无需操作")
            return 0
        if rule.click is None:
            emit("状态不符但未配置点击，结束")
            return 0
        try:
            actions.click(frame, step, rule.click)
        except (FlowError, InputError) as exc:
            emit(f"点击 {rule.click} 失败：{exc}")
            return 4
        time.sleep(rule.wait)
        ok = actions.wait_expect(step, rule.expect, timeout=rule.expect_timeout)
        emit("状态已变为目标值" if ok else "状态等待超时")
        return 0 if ok else 3
    if rule.click is None:
        emit("未配置点击，结束")
        return 0
    try:
        actions.click(frame, step, rule.click)
    except (FlowError, InputError) as exc:
        emit(f"点击 {rule.click} 失败：{exc}")
        return 4
    time.sleep(rule.wait)
    if rule.expect_next is not None:
        try:
            _frame2, res2 = actions.locate(rule.expect_next)
        except FlowTimeout as exc:
            emit(f"点击后未到达 {rule.expect_next}：{exc}")
            return 3
        emit(f"已到达 {res2.screen}：{res2.hits}/{res2.checks} 项")
        return 0
    if rule.gone:
        expected = {**rule.texts, **rule.signals}
        ok = actions.wait_texts_gone(step, rule.gone, expected, timeout=timeout)
        emit("页面已切换（信号消失）" if ok else "等待页面切换超时")
        return 0 if ok else 3
    emit("已点击，未配置后续校验")
    return 0


__all__ = [
    "DEFAULT_TIMEOUT",
    "DEFAULT_WAIT",
    "ScenarioActions",
    "StepResult",
    "parse_weekly_xp",
    "run_start",
    "run_step",
    "run_steps",
]
