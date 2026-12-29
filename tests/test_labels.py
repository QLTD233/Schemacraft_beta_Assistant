import pytest

from schemacraft_assistant.flow import rewardpick
from schemacraft_assistant.flow.labels import ui_matches


@pytest.mark.parametrize(("expected", "actual"), [
    ("替换E.G.O", "替換 Ｅ·Ｇ·０"), ("E.G.O", "e，c。0"), ("TETH", "TE7H"),
    ("图式通关奖励", "图式通关奖"), ("战斗报告", "战斗报吿"), ("参战人数", "叁战人数"),
    ("确认", "确 I 认"), ("开始战斗", "开始X战斗"), ("拆开卡包", "拆开卡"),
])
def test_noisy_label(expected, actual):
    assert ui_matches(expected, actual)


@pytest.mark.parametrize(("expected", "actual"), [
    ("确认", "取消"), ("替换", "不替换"), ("替换", "换"), ("进入表象", "退出表象"),
    ("重试", "结束"), ("拒绝", "接受"), ("残片+3枚", "残片+2枚"), ("E.G.O", "人格"),
])
def test_wrong_label(expected, actual):
    assert not ui_matches(expected, actual)


def test_ego_selection_with_mixed_separators():
    assert rewardpick.parse_selected_text("替换李箱的Ｅ，Ｇ·０") == ("replace_ego", "李箱")
