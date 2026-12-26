"""选队计划与模拟的单元测试。"""

from __future__ import annotations

from schemacraft_assistant.run.selection import (
    Card,
    SelectionError,
    choose_next,
    load_catalog,
    plan_team,
    scroll_for,
    session,
)


def _catalog() -> dict[str, list[Card]]:
    def cards(sinner: str, costs: list[int]) -> list[Card]:
        return [
            Card(f"{sinner}{index:02d}", sinner, f"{sinner}-{index}", cost)
            for index, cost in enumerate(costs)
        ]

    return {
        "01": cards("01", [6, 4, 3, 2, 0]),
        "02": cards("02", [5, 3, 0]),
        "03": cards("03", [6, 5, 4, 3, 0]),
        "04": cards("04", [4, 2, 0]),
    }


def test_choose_next_prefers_exact_budget() -> None:
    cards = _catalog()["01"]
    assert choose_next(cards, 6).cost == 6
    assert choose_next(cards, 5).cost == 4
    assert choose_next(cards, 1).cost == 0
    assert choose_next([Card("x", "01", "x", 3)], 2) is None


def test_plan_picks_priority_first_then_team_order() -> None:
    catalog = _catalog()
    plan = plan_team(
        catalog,
        required_sinner="03",
        required_name="03-0",
        team=["03", "01", "02", "04"],
        budget=6,
        capacity=4,
    )
    assert plan.ok
    assert plan.picks[0].card.identity_id == "0300"
    assert plan.budget_left == 0
    assert [pick.card.sinner for pick in plan.picks] == ["03", "01", "02", "04"]
    # 3 号花完 6 点后，其余都只能选 0 费
    assert all(pick.card.cost == 0 for pick in plan.picks[1:])


def test_plan_rejects_unknown_required_name() -> None:
    try:
        plan_team(
            _catalog(),
            required_sinner="03",
            required_name="不存在",
            team=["03", "01", "02", "04"],
        )
    except SelectionError as exc:
        assert "不存在" in str(exc)
    else:  # pragma: no cover - 必须抛错
        raise AssertionError("应当报错")


def test_scroll_uses_selectable_subset() -> None:
    cards = [Card(f"x{index}", "01", f"c{index}", cost) for index, cost in enumerate([6, 5, 4, 3, 2, 1, 0])]
    assert scroll_for(cards, cards[0], 6) == 0
    costs = [6] * 3 + [5] * 3 + [4] * 3 + [0] * 3
    twelve = [Card(f"y{index}", "01", f"c{index}", cost) for index, cost in enumerate(costs)]
    assert scroll_for(twelve, twelve[-1], 6) == 1
    # 只有买得起的卡参与排序：0 费卡在 budget=6 时仍排最后
    assert scroll_for(twelve, twelve[3], 5) == 0


def test_session_has_basics() -> None:
    plan = plan_team(
        _catalog(),
        required_sinner="03",
        required_name="03-0",
        team=["03", "01", "02", "04"],
        budget=6,
        capacity=4,
    )
    data = session(plan, scenario="入口+初始", plane=1)
    assert data["schema"] == "schemacraft.selection/1"
    assert data["budget"] == {"start": 6, "left": 0}
    assert data["result"] == {"team_size": 4, "budget_left": 0, "ok": True}
    assert len(data["picks"]) == 4
    assert all({"id", "sinner", "name", "cost", "scroll_rows", "budget_after"} <= set(pick) for pick in data["picks"])


def test_real_roster_default_team() -> None:
    catalog = load_catalog()
    plan = plan_team(
        catalog,
        required_sinner="03",
        required_name="高级定制:: 黑派 品牌经理",
        team=["03", "02", "05", "10"],
        budget=6,
        capacity=4,
    )
    assert plan.picks[0].card.identity_id == "10315"
    assert plan.budget_left == 0
    assert [pick.card.identity_id for pick in plan.picks[1:]] == ["10201", "10501", "11001"]


def test_priority_moves_to_front_then_team_order() -> None:
    plan = plan_team(
        _catalog(),
        priority_sinner="04",
        priority_name="04-2",
        team=["01", "02", "03", "04"],
        budget=6,
        capacity=4,
    )
    # 优先人格第一个点（占 slot 1），其余保持队伍相对顺序
    assert [pick.card.sinner for pick in plan.picks] == ["04", "01", "02", "03"]
    assert plan.picks[0].card.identity_id == "0402"


def test_plan_locks_named_identities() -> None:
    plan = plan_team(
        _catalog(),
        team=["03:03-4", "02:02-2"],
        budget=10,
        capacity=2,
    )
    assert plan.picks[0].card.name == "03-4"
    assert plan.picks[1].card.name == "02-2"


def test_priority_uses_named_card_and_budget_first() -> None:
    plan = plan_team(
        _catalog(),
        team=["01", "02", "03", "04"],
        priority_sinner="02",
        priority_name="02-0",
        budget=6,
        capacity=4,
    )
    assert plan.picks[0].card.name == "02-0"
    # 优先 02-0（cost 5）先花掉预算，剩下的 01 只剩 1 点，只能 0 费
    assert plan.picks[1].card.cost == 0
