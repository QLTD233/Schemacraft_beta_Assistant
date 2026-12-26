"""初始编队第一页只按「初始编队」判定并直接点「手动编队」。"""

from __future__ import annotations

from pathlib import Path

import pytest

from schemacraft_assistant.app.paths import scenario_root
from schemacraft_assistant.capture.frame import Frame
from schemacraft_assistant.flow.actions import StepResult, _execute_step
from schemacraft_assistant.flow.runner import StepRule, load_rules


def _rules_folder() -> Path:
    return scenario_root() / "入口+初始"


def test_initial_team_rule_uses_only_title_and_clicks_manual() -> None:
    rules = load_rules(_rules_folder())
    rule = rules["3_1"]
    assert rule.min_matches == 1
    assert rule.texts == {"sign_ocr_1": "初始编队"}
    assert rule.click == "sign_ocr_3"
    assert rule.signals == {}
    assert rule.gone == ()
    assert rule.expect_next is None
    # 其余内容继续留给手动编队页：3_2 清队、3_3 点选择出战人格。
    assert rules["3_2"].click == "sign_ocr_sp1"
    assert rules["3_3"].click == "sign_ocr_6"


def test_initial_team_rule_works_even_if_random_team_texts_unreadable() -> None:
    rules = load_rules(_rules_folder())
    rule: StepRule = rules["3_1"]
    frame = Frame(width=4, height=4, pixels=bytes(48), backend="dummy")
    clicked: list[str] = []

    class FakeActions:
        def rule_for(self, step: str) -> StepRule:
            assert step == "3_1"
            return rule

        def locate(self, step: str):
            # 随机编队/手动编队/编队确认/构筑开始等其它文字全部读不到，
            # 只读到左上角「初始编队」也必须判定在此页。
            return frame, StepResult(
                screen="入口+初始/3_1",
                hits=1,
                checks=1,
                texts={"sign_ocr_1": "初始编队", "sign_ocr_2": "", "sign_ocr_3": ""},
            )

        def click(self, frame, step: str, name: str) -> None:
            clicked.append(name)

    code = _execute_step(FakeActions(), "入口+初始", "3_1", emit=lambda _m: None, dry_run=False, timeout=1.0)
    assert code == 0
    assert clicked == ["sign_ocr_3"]


def test_source_and_packaged_rules_stay_in_sync() -> None:
    packaged = _rules_folder() / "rules.json"
    source = Path(".agent_work/tools/shots/流程/入口+初始/rules.json")
    if not source.exists():
        pytest.skip("开发截图目录不存在")
    # 两个目录其它步骤原本就有差异（如 1 的 min_matches、3_2 的 expect_timeout），
    # 这里只保证本轮改动的 3_1 规则一致。
    packaged_rule = load_rules(packaged.parent)["3_1"]
    source_rule = load_rules(source.parent)["3_1"]
    assert packaged_rule == source_rule
