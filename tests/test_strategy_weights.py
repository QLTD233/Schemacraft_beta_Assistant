"""权重策略（schemacraft.pack-weights/1）测试。"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from schemacraft_assistant.app.strategy import (
    SCHEMA,
    PackWeights,
    StrategyError,
    default_weights,
    list_strategies,
    load_weights,
    save_weights,
    strategy_dir,
)

ROSTER = [("a", 3), ("b", 5), ("c", 2), ("d", 0)]
EGOS = ["e1", "e2"]


def test_default_weights_sort_by_cost_and_append_egos() -> None:
    weights = default_weights("s", ROSTER, EGOS)
    assert [(i.identity_id, i.weight) for i in weights.identities] == [
        ("b", 5),
        ("a", 3),
        ("c", 2),
        ("d", 0),
    ]
    assert weights.egos == ["e1", "e2"]


def test_roundtrip_schema(tmp_path: Path) -> None:
    weights = default_weights("my", ROSTER, EGOS)
    path = strategy_dir(tmp_path) / "my.json"
    save_weights(weights, path)
    data = json.loads(path.read_text(encoding="utf-8"))
    assert data["schema"] == SCHEMA
    assert data["name"] == "my"
    loaded = load_weights(path, ROSTER, EGOS)
    assert [(i.identity_id, i.weight) for i in loaded.identities] == [
        (i.identity_id, i.weight) for i in weights.identities
    ]
    assert loaded.egos == EGOS
    assert list_strategies(tmp_path) == [path]


def test_old_json_gets_new_roster_entries(tmp_path: Path) -> None:
    """旧文件只有部分条目：缺失的人格按 cost 补齐、缺失 EGO 排到末尾。"""
    old = {
        "schema": SCHEMA,
        "name": "old",
        "identities": [{"id": "e", "weight": 7}],
        "egos": [{"id": "e2"}],
    }
    path = tmp_path / "old.json"
    path.write_text(json.dumps(old), encoding="utf-8")
    loaded = load_weights(path, ROSTER, EGOS)
    ids = {i.identity_id: i.weight for i in loaded.identities}
    assert ids["e"] == 7
    assert ids["b"] == 5
    assert ids["a"] == 3
    assert ids["d"] == 0
    # e 是未知条目也保留
    assert list(ids).count("e") == 1
    assert loaded.egos[0] == "e2"
    assert "e1" in loaded.egos


def test_bad_schema_rejected() -> None:
    with pytest.raises(StrategyError):
        PackWeights.from_dict({"schema": "other/1", "identities": [], "egos": []})


def test_set_weight_clamps_and_regroups() -> None:
    weights = PackWeights.from_dict(
        {
            "schema": SCHEMA,
            "identities": [
                {"id": "a", "weight": 5},
                {"id": "b", "weight": 5},
                {"id": "c", "weight": 3},
            ],
            "egos": [],
        }
    )
    weights.set_weight("c", 99)
    assert weights.identities[0].weight == 9  # 夹紧到 9，排最前
    assert weights.identities[0].identity_id == "c"
    weights.set_weight("c", -5)
    assert weights.identities[-1].identity_id == "c"
    assert weights.identities[-1].weight == 0


def test_move_identity_only_within_weight_group() -> None:
    weights = PackWeights.from_dict(
        {
            "schema": SCHEMA,
            "identities": [
                {"id": "a", "weight": 5},
                {"id": "b", "weight": 5},
                {"id": "c", "weight": 3},
                {"id": "d", "weight": 3},
            ],
            "egos": [],
        }
    )
    # c(权重3) 拖到最前 → 被夹到权重 3 分组开头（index 2）
    weights.move_identity("c", 0)
    assert [i.identity_id for i in weights.identities] == ["a", "b", "c", "d"]
    # a 拖到最后 → 被夹到权重 5 分组末尾（index 1）
    weights.move_identity("a", 3)
    assert [i.identity_id for i in weights.identities] == ["b", "a", "c", "d"]


def test_move_ego_is_free() -> None:
    weights = default_weights("s", ROSTER, EGOS)
    weights.move_ego("e2", 0)
    assert weights.egos == ["e2", "e1"]
    weights.move_ego("e2", 99)
    assert weights.egos == ["e1", "e2"]


def test_gui_advanced_page_saves(tmp_path: Path) -> None:
    tk = pytest.importorskip("tkinter")
    try:
        root = tk.Tk()
    except tk.TclError:
        pytest.skip("no display")
    from schemacraft_assistant.tools.app_advanced import AdvancedPage

    root.withdraw()
    page = AdvancedPage(
        root,
        root=tmp_path,
        initial_strategy="default",
        on_back=lambda: None,
    )
    page.pack(fill="both", expand=True)
    root.update_idletasks()
    page.open_initial("default")
    names = [row["label"] for row in page._identity_table._rows]
    assert any("李箱" in name for name in names)
    first_id = page._identity_table._rows[0]["id"]
    page._change_weight(first_id, 9)
    assert page._weights.weight_of(first_id) == 9
    page._save()
    saved = strategy_dir(tmp_path) / "default.json"
    assert saved.exists()
    assert page._status.cget("text").startswith("已保存")
    root.destroy()


def test_base_template_is_separate_from_user_default(tmp_path: Path) -> None:
    from schemacraft_assistant.app.strategy import base_dir, load_base_weights, save_weights, strategy_dir

    roster = [("10101", 0), ("10315", 6)]
    egos = ["20101"]
    base = base_dir(tmp_path) / "default.json"
    base.parent.mkdir(parents=True)
    save_weights(default_weights("base", roster, egos), base)
    # 用户自己的 default.json 改过，不影响“新建”拉取的基础配置
    user = default_weights("default", roster, egos)
    user.set_weight("10101", 5)
    save_weights(user, strategy_dir(tmp_path) / "default.json")
    fresh = load_base_weights(tmp_path, "strategy_2", roster, egos)
    assert fresh.name == "strategy_2"
    assert fresh.weight_of("10101") == 0
    assert base.exists()


def _all_widgets(widget: object) -> list[object]:
    out: list[object] = []
    stack = [widget]
    while stack:
        node = stack.pop()
        out.append(node)
        try:
            stack.extend(node.winfo_children())  # type: ignore[attr-defined]
        except Exception:
            continue
    return out


def _make_advanced_page(tk_master, tmp_path: Path):  # type: ignore[no-untyped-def]
    tk = pytest.importorskip("tkinter")
    window = tk.Toplevel(tk_master)
    window.withdraw()
    from schemacraft_assistant.tools.app_advanced import AdvancedPage

    page = AdvancedPage(window, root=tmp_path, initial_strategy="default", on_back=lambda: None)
    page.pack(fill="both", expand=True)
    tk_master.update_idletasks()
    page.open_initial("default")
    return window, page


def test_advanced_page_labels_and_ego_notes(tk_master, tmp_path: Path) -> None:  # type: ignore[no-untyped-def]
    window, page = _make_advanced_page(tk_master, tmp_path)
    texts: list[str] = []
    for w in _all_widgets(page):
        try:
            texts.append(str(w.cget("text")))  # type: ignore[attr-defined]
        except Exception:
            continue
    joined = "\n".join(texts)
    assert "默认策略按人格cost、稀有度、登场日期排序" in joined
    assert "脚本不会调整游戏内的 E.G.O 自动释放设置" in joined
    assert "本脚本不记录及强化 ego 等级" in joined
    assert "每个罪人每个等级 ego 限一个" in joined
    window.destroy()


def test_new_strategy_dialog_duplicate_and_create(
    tk_master, tmp_path: Path, monkeypatch: pytest.MonkeyPatch  # type: ignore[no-untyped-def]
) -> None:
    import schemacraft_assistant.tools.app_advanced as adv

    window, page = _make_advanced_page(tk_master, tmp_path)
    existing = strategy_dir(tmp_path) / "dup.json"
    save_weights(default_weights("dup", page._roster(), page._ego_ids()), existing)
    infos: list[str] = []
    monkeypatch.setattr(adv.messagebox, "showinfo", lambda *a, **k: infos.append(str(a[1])))
    page._new()
    tk_master.update()
    dialogs = [w for w in _all_widgets(window) if str(w.winfo_class()) == "Toplevel"]
    assert dialogs
    dialog = dialogs[-1]
    entries = [w for w in _all_widgets(dialog) if w.winfo_class() == "TEntry"]
    buttons = {
        str(w.cget("text")): w for w in _all_widgets(dialog) if w.winfo_class() == "TButton"
    }
    assert entries and "确定" in buttons
    entry = entries[0]
    entry.delete(0, "end")
    entry.insert(0, "dup")
    buttons["确定"].invoke()
    tk_master.update()
    assert infos and "同名策略已存在" in infos[-1]
    assert dialog.winfo_exists()
    entry.delete(0, "end")
    entry.insert(0, "fresh")
    buttons["确定"].invoke()
    tk_master.update()
    created = strategy_dir(tmp_path) / "fresh.json"
    assert created.exists()
    loaded = load_weights(created, page._roster(), page._ego_ids())
    assert loaded.name == "fresh"
    assert page.current_strategy() == "fresh"
    window.destroy()


def test_import_bad_file_shows_format_error_and_keeps_selection(
    tk_master, tmp_path: Path, monkeypatch: pytest.MonkeyPatch  # type: ignore[no-untyped-def]
) -> None:
    import schemacraft_assistant.tools.app_advanced as adv

    window, page = _make_advanced_page(tk_master, tmp_path)
    bad = tmp_path / "bad.json"
    bad.write_text(json.dumps({"schema": "other/9", "name": "bad"}), encoding="utf-8")
    # 放一个非法策略进 weights 目录：不应出现在下拉列表里
    weights_dir = strategy_dir(tmp_path)
    weights_dir.mkdir(parents=True, exist_ok=True)
    (weights_dir / "bad.json").write_text(json.dumps({"schema": "bogus/1"}), encoding="utf-8")
    assert "bad" not in page._strategy_names()
    errors: list[str] = []
    monkeypatch.setattr(adv.filedialog, "askopenfilename", lambda *a, **k: str(bad))
    monkeypatch.setattr(adv.messagebox, "showerror", lambda *a, **k: errors.append(str(a[0]) + ": " + str(a[1])))
    before_name = page.current_strategy()
    before_weights = page._weights.to_dict()
    page._import()
    tk_master.update()
    assert errors and "格式错误" in errors[-1]
    assert page.current_strategy() == before_name
    assert page._weights.to_dict() == before_weights
    assert page._strategy_var.get() == before_name
    window.destroy()


def test_identity_filter_and_drag_in_filtered_view(
    tk_master, tmp_path: Path  # type: ignore[no-untyped-def]
) -> None:
    window, page = _make_advanced_page(tk_master, tmp_path)
    total = len(page._identity_table._rows)
    assert total > 10
    page._filter_text.set("李箱")
    tk_master.update()
    rows = page._identity_table._rows
    assert 0 < len(rows) < total
    assert all("李箱" in row["label"] for row in rows)
    page._filter_text.set("")
    page._filter_weight.set("6")
    page._rebuild()
    weight_rows = page._identity_table._rows
    assert len(weight_rows) >= 2
    assert all(row["weight"] == 6 for row in weight_rows)
    first, second = weight_rows[0]["id"], weight_rows[1]["id"]
    full_before = [item.identity_id for item in page._weights.identities]
    assert full_before.index(second) == full_before.index(first) + 1
    page._move_identity(first, 1)
    full_after = [item.identity_id for item in page._weights.identities]
    assert full_after.index(first) == full_before.index(second)
    assert full_after.index(second) == full_before.index(first)
    page._clear_filter()
    assert len(page._identity_table._rows) == total
    window.destroy()


def test_ego_priority_roundtrip_and_exclusive(tmp_path: Path) -> None:
    weights = default_weights("s", ROSTER, EGOS)
    assert weights.ego_priority == []
    weights.set_ego_priority("e1", True, ("e2",))
    assert weights.is_ego_priority("e1")
    weights.set_ego_priority("e2", True, ("e1",))
    assert weights.ego_priority == ["e2"]
    assert not weights.is_ego_priority("e1")
    path = strategy_dir(tmp_path) / "s.json"
    save_weights(weights, path)
    data = json.loads(path.read_text(encoding="utf-8"))
    assert data["ego_priority"] == [{"id": "e2"}]
    loaded = load_weights(path, ROSTER, EGOS)
    assert loaded.ego_priority == ["e2"]
    # 旧 JSON（没有 ego_priority 字段）仍能读
    old = {"schema": SCHEMA, "name": "old", "identities": [{"id": "a", "weight": 3}], "egos": [{"id": "e1"}]}
    old_path = tmp_path / "old.json"
    old_path.write_text(json.dumps(old), encoding="utf-8")
    assert load_weights(old_path, ROSTER, EGOS).ego_priority == []
    weights.set_ego_priority("e2", False)
    assert weights.ego_priority == []


def test_merge_roster_appends_new_identity_to_weight_group_end() -> None:
    weights = PackWeights.from_dict(
        {
            "schema": SCHEMA,
            "identities": [{"id": "a", "weight": 5}, {"id": "c", "weight": 3}],
            "egos": [{"id": "e1"}],
        }
    )
    weights.merge_roster([("a", 5), ("c", 3), ("new", 5), ("z", 0)], ["e1", "e2"])
    assert [i.identity_id for i in weights.identities] == ["a", "new", "c", "z"]
    assert weights.egos == ["e1", "e2"]


def test_pack_priority_tab(tk_master, tmp_path):
    from types import SimpleNamespace

    from schemacraft_assistant.app.strategy import PACK_NAMES
    from schemacraft_assistant.tools.app_advanced import ROW_H

    window, page = _make_advanced_page(tk_master, tmp_path)
    page._tabs.select(2)
    window.update_idletasks()
    table = page._pack_table
    assert len(table._rows) == len(set(PACK_NAMES)) == 50
    assert page._pack_enabled.get() and page._reserve.get()
    table._on_press(SimpleNamespace(x=100, y=ROW_H // 2))
    table._canvas.yview_moveto(1)
    drag = SimpleNamespace(x=100, y=table._canvas.winfo_height()-1)
    table._on_motion(drag)
    table._on_release(drag)
    assert page._weights.packs[-1] == "烧伤"
    assert page.is_dirty()
    assert page._save()
    page.open_initial("default")
    assert page._weights.packs[-1] == "烧伤"
    window.destroy()


def test_pack_preference_ties_only():
    from schemacraft_assistant.app.strategy import PackWeights
    from schemacraft_assistant.flow.pack import Pack, PackScreen

    old = PackWeights.from_dict({})
    screen = PackScreen()
    screen.fronts = [Pack(1, False, 3, "震颤", 2), Pack(2, False, 3, "黎明事务所", 2)]
    assert screen.best(old.packs).slot == 1
    pref = PackWeights.from_dict({"packs": ["黎明事务所", "黎明事务所", "未识别"]})
    assert len(pref.packs) == 50
    assert screen.best(pref.packs).slot == 2
    screen.fronts[0].level = 4
    assert screen.best(pref.packs).slot == 1


def test_profile_selectors_are_independent(tk_master, tmp_path, monkeypatch):
    from schemacraft_assistant.app.strategy import save_part
    from schemacraft_assistant.tools import app_advanced as adv

    window, page = _make_advanced_page(tk_master, tmp_path)
    before = page._weights.to_dict()["identities"]
    src = tmp_path / "alternate.json"
    alternate = default_weights("alternate", page._roster(), list(reversed(page._ego_ids())))
    save_part(alternate, "egos", src)
    monkeypatch.setattr(adv.filedialog, "askopenfilename", lambda **kw: str(src))
    page._import("egos")
    assert page.current_strategy("egos") == "alternate"
    assert page.current_strategy("packs") == page.current_strategy() == "default"
    assert page._weights.to_dict()["identities"] == before
    assert page._save()
    page.open_initial("default", ego_name="alternate", pack_name="default")
    assert page._weights.egos == alternate.egos
    page._profile_vars["egos"].set("default")
    page._load_selected("egos")
    assert page._weights.egos != alternate.egos
    assert page._weights.to_dict()["identities"] == before
    window.destroy()


def test_save_only_active_tab(tk_master, tmp_path):
    from schemacraft_assistant.app.strategy import PARTS

    window, page = _make_advanced_page(tk_master, tmp_path)
    assert len(page._tabs.tabs()) == 3
    page._change_weight(page._weights.identities[0].identity_id, 0)
    page._move_ego(page._weights.egos[0], 2)
    page._reserve.set(not page._reserve.get())
    page._sync_packs()
    assert all(page.is_dirty(k) for k in PARTS)
    page._tabs.select(2)
    assert page._save()
    pack_path = strategy_dir(tmp_path, "packs") / "default.json"
    assert pack_path.exists() and not page.is_dirty("packs")
    assert not list(strategy_dir(tmp_path, "egos").glob("*.json"))
    assert not list(strategy_dir(tmp_path).glob("*.json"))
    assert page.is_dirty("identities") and page.is_dirty("egos")
    stamp = pack_path.stat().st_mtime_ns
    assert page._save("egos")
    assert pack_path.stat().st_mtime_ns == stamp
    assert page.is_dirty("identities") and not page.is_dirty("egos")
    assert page._save("identities")
    assert not page.is_dirty()
    window.destroy()


def test_initial_team_event_updates_priority(tmp_path, monkeypatch):
    import tkinter as tk

    from schemacraft_assistant.tools.app_gui import AppWindow

    # AppWindow owns its Tk interpreter, independent of the shared session fixture.
    monkeypatch.setattr(tk, "_default_root", None)
    try:
        app = AppWindow(config_path=tmp_path / "config.json", scenario_root=tmp_path, window_title="", class_name="")
    except tk.TclError as exc:
        pytest.skip(str(exc))
    try:
        app.withdraw()
        for combo in app._sinner_combos:
            combo.current(0)
            combo.event_generate("<<ComboboxSelected>>")
            app.update()
        choices = app._priority_sinner_combo["values"]
        assert len(choices) == 4
        assert tuple(choices) == tuple(var.get() for var in app._sinner_entries)
        app._priority_sinner_combo.current(1)
        app._priority_sinner_combo.event_generate("<<ComboboxSelected>>")
        app.update()
        assert app._priority_identity_combo["values"]
        app._priority_identity_combo.current(0)
        app._priority_identity_combo.event_generate("<<ComboboxSelected>>")
        app.update()
        assert app._collect().priority.sinner == app._team_sinners()[1]
        app._clear_team(1)
        assert app._priority_sinner.get() == app._priority_identity.get() == ""
    finally:
        app.destroy()


def test_ego_search_drag_and_pinned_headers(tk_master, tmp_path):
    window, page = _make_advanced_page(tk_master, tmp_path)
    before = page._weights.egos.copy()
    page._ego_filter.set(page._egos[0].sinner_zh)
    ids = [row["id"] for row in page._ego_table._rows]
    assert 1 < len(ids) < len(before)
    page._move_ego(ids[0], 1)
    i, j = before.index(ids[0]), before.index(ids[1])
    before[i], before[j] = before[j], before[i]
    assert page._weights.egos == before
    page._ego_grade.set(page._egos[0].rarity.upper())
    assert all(r["rarity_text"] == page._ego_grade.get() for r in page._ego_table._rows)
    page._clear_ego_filter()
    assert len(page._ego_table._rows) == len(before)
    for index, table in enumerate((page._identity_table, page._ego_table, page._pack_table)):
        page._tabs.select(index)
        window.update_idletasks()
        pos = table._header.winfo_y()
        table._canvas.yview_moveto(1)
        window.update_idletasks()
        assert table._header.winfo_y() == pos and table._canvas.canvasy(0) > 0
    window.destroy()


def test_custom_pack_choices_stay_disabled(tk_master, tmp_path):
    window, page = _make_advanced_page(tk_master, tmp_path)
    page._pack_enabled.set(False)
    page._reserve.set(False)
    page._sync_packs()
    assert page._save("packs")
    page.open_initial("default")
    assert not page._pack_enabled.get() and not page._reserve.get()
    window.destroy()
