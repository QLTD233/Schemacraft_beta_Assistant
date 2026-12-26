"""State-value checks (``6/6`` / ``0/4``) and the expect_states step branch."""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pytest

from schemacraft_assistant.flow import state as flow_state


def _glyph_image(text: str, *, width: int = 96, height: int = 72) -> np.ndarray:
    """Draw a crude bold glyph so shape (not font) drives the score."""

    image = np.zeros((height, width, 3), np.uint8)
    if text == "6/6" or text == "0/6" or text == "0/4":
        image[20:52, 8:28] = 255
        image[26:46, 12:24] = 0
        image[20:52, 34:54] = 255
        image[26:46, 38:50] = 0
        image[16:56, 62:70] = 255
    return image


def _template(text: str) -> np.ndarray:
    glyph = flow_state.glyph(_glyph_image(text))
    assert glyph is not None
    return glyph


def test_same_glyph_scores_one() -> None:
    template = _template("6/6")
    assert flow_state.state_score(template, _glyph_image("6/6")) > 0.99


def test_left_digit_change_is_detected() -> None:
    template = _template("6/6")
    live = _glyph_image("0/6")
    live[20:52, 8:28] = 255
    live[26:46, 12:24] = 0
    live[8:20, 8:28] = 255  # make the left half structurally different
    score = flow_state.state_score(template, live)
    assert score < flow_state.STATE_THRESHOLD


def test_right_digit_change_is_detected() -> None:
    template = _template("0/4")
    live = _glyph_image("0/6")
    live[20:52, 34:54] = 255
    live[26:46, 38:50] = 0
    live[20:52, 34:54] = 128
    score = flow_state.state_score(template, live)
    assert score < 0.99


def test_blank_patch_scores_zero() -> None:
    template = _template("6/6")
    assert flow_state.state_score(template, np.zeros((72, 96, 3), np.uint8)) == 0.0


def test_run_step_skips_when_state_satisfied(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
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

            return StepRule(key=step, min_matches=3, expect_states={"state_6_6": 0.9}, click="sp1")

        def locate(self, step: str):
            from schemacraft_assistant.flow.actions import StepResult

            return object(), StepResult(screen="入口+初始/3_2", hits=3, checks=3, texts={})

        def state_scores(self, step: str, frame):
            return {"state_6_6": 0.95}

        def click(self, *a, **k) -> None:
            calls.append("click")

    monkeypatch.setattr("schemacraft_assistant.flow.actions.ScenarioActions", FakeActions)
    rc = run_step(ScreenBook([], root=root), object(), "入口+初始", "3_2", log=lambda _m: None)
    assert rc == 0
    assert calls == []


def test_run_step_clicks_when_state_differs(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    from schemacraft_assistant.flow.actions import StepResult, run_step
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
                min_matches=3,
                expect_states={"state_6_6": 0.9},
                click="sp1",
                wait=0.0,
            )

        def locate(self, step: str):
            return object(), StepResult(screen="入口+初始/3_2", hits=3, checks=3, texts={})

        def state_scores(self, step: str, frame):
            return {"state_6_6": 0.5}

        def click(self, frame, step, name) -> None:
            calls.append(name)

        def wait_states(self, step, expect, *, timeout=0.0) -> bool:
            calls.append("wait")
            return True

    monkeypatch.setattr("schemacraft_assistant.flow.actions.ScenarioActions", FakeActions)
    rc = run_step(ScreenBook([], root=root), object(), "入口+初始", "3_2", log=lambda _m: None)
    assert rc == 0
    assert calls == ["sp1", "wait"]
