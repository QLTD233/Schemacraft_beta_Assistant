from __future__ import annotations

from pathlib import Path

import pytest

from schemacraft_assistant.capture.frame import Frame
from schemacraft_assistant.flow.actions import (
    ScenarioActions,
    StepResult,
    parse_weekly_xp,
    run_start,
)
from schemacraft_assistant.flow.entry import EntryReading
from schemacraft_assistant.flow.runner import FlowTimeout


def _fake_entry(*, restart: bool = False) -> EntryReading:
    return EntryReading(text="继续" if restart else "进入", restart=restart)


class DummyWindow:
    def grab(self) -> Frame:
        return Frame(width=4, height=4, pixels=bytes(48), backend="dummy")


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("每周经验上限 36/1000", (36, 1000)),
        ("每 周 经 验 上 限 3G / 1000", (36, 1000)),
        ("每周经验上限 71/1000", (71, 1000)),
        ("经验 3l/1000", (31, 1000)),
        ("没有数字", (None, None)),
        ("", (None, None)),
    ],
)
def test_parse_weekly_xp(text: str, expected: tuple[int | None, int | None]) -> None:
    assert parse_weekly_xp(text) == expected


def _scenario(tmp_path: Path) -> Path:
    root = tmp_path / "flow"
    (root / "入口+初始").mkdir(parents=True)
    return root


def test_run_start_happy_path(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    root = _scenario(tmp_path)
    calls: list[tuple] = []

    class FakeActions:
        def __init__(self, *a, **k) -> None:
            pass

        def locate(self, step: str, *, attempts=None) -> tuple[object, StepResult]:
            calls.append(("locate", step))
            return object(), StepResult(screen="x", hits=3, checks=3, texts={"sign_ocr_3": "每周经验上限 36/1000"})

        def click_and_wait(self, frame, step, click_name, expect_step, **k):
            calls.append(("click_and_wait", step, click_name, expect_step))
            return object()

        def click(self, frame, step, name) -> None:
            calls.append(("click", step, name))

        def wait_gone(self, step, **k) -> bool:
            calls.append(("wait_gone", step))
            return True

        def rule_for(self, step: str):
            return type("Rule", (), {"attempts": 3})()

        def entry_button(self, *, attempts: int = 10):
            calls.append(("entry_button", attempts))
            return _fake_entry()

    monkeypatch.setattr("schemacraft_assistant.flow.actions.ScenarioActions", FakeActions)
    from schemacraft_assistant.flow.screens import ScreenBook

    book = ScreenBook(screens=[], root=root)
    rc = run_start(book, DummyWindow(), "入口+初始", log=lambda _m: None)
    assert rc == 0
    assert calls == [
        ("locate", "2"),
        ("click_and_wait", "2", "sign_1", "1"),
        ("entry_button", 1),
        ("click", "1", "sign_ocr_2"),
        ("wait_gone", "1"),
    ]


def test_run_start_stops_at_xp_ceiling(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    root = _scenario(tmp_path)

    class FakeActions:
        def __init__(self, *a, **k) -> None:
            pass

        def locate(self, step: str, *, attempts=None) -> tuple[object, StepResult]:
            return object(), StepResult(screen="x", hits=3, checks=3, texts={"sign_ocr_3": "每周经验上限 936/1000"})

        def rule_for(self, step: str):
            return type("Rule", (), {"attempts": 3})()

    monkeypatch.setattr("schemacraft_assistant.flow.actions.ScenarioActions", FakeActions)
    from schemacraft_assistant.flow.screens import ScreenBook

    book = ScreenBook(screens=[], root=root)
    assert run_start(book, DummyWindow(), "入口+初始", log=lambda _m: None, max_weekly_xp=900) == 0


def test_run_start_fails_when_pass_screen_missing(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    root = _scenario(tmp_path)

    class FakeActions:
        def __init__(self, *a, **k) -> None:
            pass

        def locate(self, step: str, *, attempts=None):
            raise FlowTimeout("nope")

        def rule_for(self, step: str):
            return type("Rule", (), {"attempts": 3})()

    monkeypatch.setattr("schemacraft_assistant.flow.actions.ScenarioActions", FakeActions)
    from schemacraft_assistant.flow.screens import ScreenBook

    book = ScreenBook(screens=[], root=root)
    assert run_start(book, DummyWindow(), "入口+初始", log=lambda _m: None) == 2


def test_click_and_wait_retries_then_raises(tmp_path: Path) -> None:
    root = _scenario(tmp_path)
    from schemacraft_assistant.flow.screens import ScreenBook, ScreenSpec

    spec = ScreenSpec(key="入口+初始/2", name="入口+初始", image=root / "2.png", width=10, height=10)
    other = ScreenSpec(key="入口+初始/1", name="入口+初始", image=root / "1.png", width=10, height=10)
    book = ScreenBook(screens=[spec, other], root=root)
    actions = ScenarioActions(book, DummyWindow(), "入口+初始", ocr=False)

    clicks: list[str] = []
    actions.runner.click_roi = lambda s, f, n: clicks.append(n)  # type: ignore[method-assign]

    def boom(*a, **k):
        raise FlowTimeout("still there")

    actions.runner.locate_with = boom  # type: ignore[method-assign]
    frame = actions.runner.grab()
    with pytest.raises(FlowTimeout):
        actions.click_and_wait(frame, "2", "sign_1", "1", timeout=0.05, retries=2, wait=0.0)
    assert clicks == ["sign_1", "sign_1"]


def test_click_and_wait_succeeds_after_retry(tmp_path: Path) -> None:
    root = _scenario(tmp_path)
    from schemacraft_assistant.flow.screens import ScreenBook, ScreenSpec

    spec = ScreenSpec(key="入口+初始/2", name="入口+初始", image=root / "2.png", width=10, height=10)
    other = ScreenSpec(key="入口+初始/1", name="入口+初始", image=root / "1.png", width=10, height=10)
    book = ScreenBook(screens=[spec, other], root=root)
    actions = ScenarioActions(book, DummyWindow(), "入口+初始", ocr=False)
    clicks: list[str] = []
    actions.runner.click_roi = lambda s, f, n: clicks.append(n)  # type: ignore[method-assign]

    attempts = {"n": 0}

    def flaky(*a, **k):
        attempts["n"] += 1
        if attempts["n"] == 1:
            raise FlowTimeout("not yet")
        return actions.runner.grab(), object()

    actions.runner.locate_with = flaky  # type: ignore[method-assign]
    frame = actions.runner.grab()
    out = actions.click_and_wait(frame, "2", "sign_1", "1", timeout=0.05, retries=2, wait=0.0)
    assert out is not None
    assert clicks == ["sign_1", "sign_1"]


def test_rules_parse_signals_and_gone(tmp_path: Path) -> None:
    from schemacraft_assistant.flow.runner import load_rules

    folder = tmp_path / "入口+初始"
    folder.mkdir()
    (folder / "rules.json").write_text(
        """{
          "steps": {"3_1": {
            "min_matches": 4,
            "texts": {"a": "初始编队"},
            "signals": {"sp": "刷新随机编队"},
            "signal_min": 1,
            "click": "a",
            "gone": ["sp"],
            "wait": 0.3
          }}
        }""",
        encoding="utf-8",
    )
    rule = load_rules(folder)["3_1"]
    assert rule.signals == {"sp": "刷新随机编队"}
    assert rule.gone == ("sp",)
    assert rule.wait == 0.3


def test_run_step_skips_when_signal_missing(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from schemacraft_assistant.flow.actions import run_step
    from schemacraft_assistant.flow.screens import ScreenBook

    root = tmp_path / "flow"
    (root / "入口+初始").mkdir(parents=True)
    calls: list[str] = []

    class FakeActions:
        def __init__(self, *a, **k) -> None:
            pass

        def rule_for(self, step: str):
            from schemacraft_assistant.flow.runner import StepRule

            return StepRule(key=step, min_matches=4, signals={"sp": "刷新随机编队"}, click="a")

        def locate(self, step: str):
            return object(), StepResult(screen="入口+初始/3_1", hits=4, checks=5, texts={"sp": ""})

        def click(self, *a, **k) -> None:
            calls.append("click")

    monkeypatch.setattr("schemacraft_assistant.flow.actions.ScenarioActions", FakeActions)
    rc = run_step(ScreenBook([], root=root), DummyWindow(), "入口+初始", "3_1", log=lambda _m: None)
    assert rc == 0
    assert calls == []


def test_run_step_clicks_when_signal_present(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from schemacraft_assistant.flow.actions import run_step
    from schemacraft_assistant.flow.screens import ScreenBook

    root = tmp_path / "flow"
    (root / "入口+初始").mkdir(parents=True)
    calls: list[str] = []

    class FakeActions:
        def __init__(self, *a, **k) -> None:
            pass

        def rule_for(self, step: str):
            from schemacraft_assistant.flow.runner import StepRule

            return StepRule(
                key=step,
                min_matches=4,
                signals={"sp": "刷新随机编队"},
                click="sign_ocr_3",
                gone=("sp",),
                wait=0.0,
            )

        def locate(self, step: str):
            return object(), StepResult(screen="入口+初始/3_1", hits=4, checks=5, texts={"sp": "刷新随机编队"})

        def click(self, frame, step, name) -> None:
            calls.append(name)

        def wait_texts_gone(self, step, gone, expected, *, timeout=0.0) -> bool:
            calls.append("gone")
            return True

    monkeypatch.setattr("schemacraft_assistant.flow.actions.ScenarioActions", FakeActions)
    rc = run_step(ScreenBook([], root=root), DummyWindow(), "入口+初始", "3_1", log=lambda _m: None)
    assert rc == 0
    assert calls == ["sign_ocr_3", "gone"]


def test_run_steps_stops_at_first_failure(monkeypatch: pytest.MonkeyPatch) -> None:
    from schemacraft_assistant.flow import actions as actions_mod

    calls: list[str] = []
    monkeypatch.setattr(actions_mod, "ScenarioActions", lambda *a, **k: object())

    def fake_execute(actions, scenario, step, *, emit, dry_run, timeout):
        calls.append(step)
        return 0 if step != "b" else 3

    monkeypatch.setattr(actions_mod, "_execute_step", fake_execute)
    code = actions_mod.run_steps(
        book=None,  # type: ignore[arg-type]
        window=None,  # type: ignore[arg-type]
        scenario="demo",
        steps=["a", "b", "c"],
        log=lambda _msg: None,
    )
    assert code == 3
    assert calls == ["a", "b"]


def test_step_rule_screen_override(tmp_path: Path) -> None:
    from schemacraft_assistant.flow.runner import load_rules

    scenario = tmp_path / "flow" / "入口+初始"
    scenario.mkdir(parents=True)
    (scenario / "rules.json").write_text(
        '{"steps": {"3_3": {"screen": "3_2_1", "min_matches": 2, "click": "sign_ocr_6"}}}',
        encoding="utf-8",
    )
    rules = load_rules(scenario)
    assert rules["3_3"].screen == "3_2_1"


def test_red_pixels_detects_glow() -> None:
    import numpy as np

    from schemacraft_assistant.flow.runner import FlowRunner, StepRule
    from schemacraft_assistant.flow.screens import ScreenSpec, TextField

    class Book:
        root = Path(".")

    def make_frame(red: bool) -> Frame:
        image = np.full((200, 200, 3), 30, np.uint8)
        ys, xs = np.ogrid[:200, :200]
        ring = ((xs - 100) ** 2 + (ys - 100) ** 2 >= 34**2) & (
            (xs - 100) ** 2 + (ys - 100) ** 2 <= 58**2
        )
        if red:
            image[ring] = (220, 40, 40)
        return Frame(width=200, height=200, pixels=image.tobytes(), backend="dummy")

    spec = ScreenSpec(key="入口+初始/3_2", name="入口+初始", image=Path("x.png"), width=200, height=200)
    spec.texts.append(TextField(name="sign_ocr_sp1", box=(88, 88, 24, 24)))
    runner = FlowRunner(Book(), None)  # type: ignore[arg-type]
    rule = StepRule(key="3_2", red_roi="sign_ocr_sp1", red_min=20)
    assert runner.red_pixels(make_frame(True), spec, "sign_ocr_sp1", rule) > 20
    assert runner.red_pixels(make_frame(False), spec, "sign_ocr_sp1", rule) == 0


def test_execute_step_red_ring_clicks_and_waits() -> None:
    from schemacraft_assistant.flow.actions import StepResult, _execute_step
    from schemacraft_assistant.flow.runner import StepRule

    frame = Frame(width=4, height=4, pixels=bytes(48), backend="dummy")

    class Fake:
        def __init__(self, counts: list[int]) -> None:
            self.counts = counts
            self.clicked: list[str] = []

        def rule_for(self, step: str) -> StepRule:
            return StepRule(key=step, red_roi="sign_ocr_sp1", click="sign_ocr_sp1", red_min=20)

        def locate(self, step: str):
            return frame, StepResult(screen="s", hits=3, checks=3, texts={})

        def red_count(self, step: str, frame, name: str) -> int:
            return self.counts.pop(0)

        def click(self, frame, step: str, name: str) -> None:
            self.clicked.append(name)

        def wait_red_gone(self, step: str, *, timeout: float) -> bool:
            return True

    messages: list[str] = []
    actions = Fake([500])
    code = _execute_step(actions, "入口+初始", "3_2", emit=messages.append, dry_run=False, timeout=1.0)
    assert code == 0
    assert actions.clicked == ["sign_ocr_sp1"]

    actions = Fake([0])
    code = _execute_step(actions, "入口+初始", "3_2", emit=messages.append, dry_run=False, timeout=1.0)
    assert code == 0
    assert actions.clicked == []


@pytest.mark.parametrize("weekly", [True, None])
def test_dry_run_never_opens_pass(tmp_path, monkeypatch, weekly):
    from unittest.mock import Mock

    from schemacraft_assistant.flow.screens import ScreenBook

    actions = Mock()
    actions.rule_for.return_value.attempts = 3
    actions.locate.side_effect = [FlowTimeout("entry only"), (object(), None)]
    actions.entry_button.return_value = _fake_entry()
    monkeypatch.setattr("schemacraft_assistant.flow.actions.ScenarioActions", Mock(return_value=actions))
    book = ScreenBook(screens=[], root=_scenario(tmp_path))
    logs = []
    assert run_start(book, DummyWindow(), "入口+初始", log=logs.append, dry_run=True, weekly=weekly) == 0
    actions.click.assert_not_called()
    actions.click_and_wait.assert_not_called()
    assert "未核验每周经验" in logs[-1]
