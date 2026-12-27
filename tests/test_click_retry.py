from unittest.mock import Mock, patch

import pytest

from schemacraft_assistant.capture import input as controls
from schemacraft_assistant.flow.formation import fill_order
from schemacraft_assistant.flow.select import CardCandidate, SelectError, Selector


def test_pick_retries_only_unchanged() -> None:
    selector = Mock()
    selector.read_state.side_effect = [(1, 4)] * 9 + [(2, 2)]
    card = CardCandidate("test", 1.0, (0, 0, 2, 2))
    with patch("time.sleep"):
        Selector.pick_card(selector, card, expect_slots=2, expect_budget=2, cost=2)
    assert selector._click.call_count == 2
    selector._click.reset_mock()
    selector.read_state.side_effect = [(2, 4)] * 9
    with patch("time.sleep"), pytest.raises(SelectError):
        Selector.pick_card(selector, card, expect_slots=2, expect_budget=2, cost=2)
    assert selector._click.call_count == 1


def test_fill_order_retries_before_next_card() -> None:
    read = Mock(side_effect=[(0, 2)] * 11 + [(1, 2), (1, 2), (2, 2), (2, 2)])
    click = Mock()
    with patch("time.sleep"):
        assert fill_order([(1, 1), (2, 2)], read, click, 0, print)
    assert [c.args for c in click.call_args_list] == [(1, 1), (1, 1), (2, 2)]


def test_fill_order_unknown_or_stuck() -> None:
    for result, attempts in [(None, 1), ((0, 2), 3)]:
        click = Mock()
        with patch("time.sleep"):
            assert not fill_order([(1, 1), (2, 2)], Mock(return_value=result), click, 0, print)
        assert click.call_count == attempts


def test_mouse_busy_retry_only_before_down() -> None:
    with patch("time.sleep"), patch.object(controls, "_gesture", side_effect=[controls._MouseBusy(), None]) as send:
        controls._raw_click(Mock(), 1, 2)
        assert send.call_count == 2
    with (
        patch.object(controls, "_gesture", side_effect=controls.InputError()) as send,
        pytest.raises(controls.InputError),
    ):
        controls._raw_click(Mock(), 1, 2)
    assert send.call_count == 1


def test_distinct_trash_buttons() -> None:
    import numpy as np

    image = np.zeros((1440, 2560, 3), np.uint8)
    image[325:355, 1300:1330, 0] = 160
    assert Selector.trash_point(image) == (1318, 340)
    image[60:120, 1160:1400, 2] = 150
    assert Selector.trash_point(image) is None
    image[170:195, 2260:2290, 0] = 160
    assert Selector.trash_point(image) == (2275, 184)
    image[60:120, 1160:1400, 2] = 0
    image[325:355, 1300:1330, 0] = 0
    assert Selector.trash_point(image) is None


def test_open_list_with_different_sinner_never_clicks_entry() -> None:
    selector = Mock()
    selector.selection_page.side_effect = ["manual", "", "list"]
    with patch("time.sleep"):
        Selector.ensure_list(selector)
    selector._click.assert_not_called()
    selector.read_panel.assert_not_called()


def test_manual_page_requires_two_consecutive_matches() -> None:
    selector = Mock()
    selector.selection_page.side_effect = ["manual", "manual", "manual", "list"]
    with patch("time.sleep"):
        Selector.ensure_list(selector)
    selector._click.assert_called_once_with(1854, 1319)


def test_uncertain_page_never_clicks_entry() -> None:
    selector = Mock()
    selector.selection_page.return_value = ""
    with patch("time.sleep"), pytest.raises(SelectError):
        Selector.ensure_list(selector)
    selector._click.assert_not_called()
