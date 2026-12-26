from __future__ import annotations

from pathlib import Path
from typing import Any

from schemacraft_assistant.flow import plane5 as p5
from schemacraft_assistant.flow.mapscan2 import load_bgr

SAMPLE = Path(".agent_work/tools/shots/流程/地图相关/寻路/5层特殊说明/1.png")


def test_offset_from_centroids() -> None:
    off = p5.offset_from_centroids((1595, 618), (1789, 1009), 197)
    assert (off.dcol, off.drow) == (1, 2)
    assert off.dx == 194 and off.dy == 391
    assert p5.boss_grid_position(3, 5, off) == (4, 7)
    left_up = p5.offset_from_centroids((400, 400), (203, 7), 197)
    assert (left_up.dcol, left_up.drow) == (-1, -2)


def test_estimate_step_uses_nearest_aligned_cluster() -> None:
    # 当前 + 4 个蓝格；包含 2 格距(399)与斜向距离，不应被当成格距
    blues = [(1586, 231), (1410, 632), (1809, 627), (1766, 832)]
    step = p5.estimate_step_from_nodes((1595, 618), blues)
    assert 180 <= step <= 220
    # 没有可用格对时回退
    assert p5.estimate_step_from_nodes((100, 100), [], fallback=197) == 197


def test_plane_title_helper() -> None:
    assert p5.plane_title_is_five("第 5 图 式")
    assert not p5.plane_title_is_five("第 4 图 式")


def test_measure_and_record_once(tmp_path: Path) -> None:
    if not SAMPLE.exists():
        return
    bgr = load_bgr(SAMPLE)

    def reader(_rgb: Any, **_kwargs: Any) -> str:
        return "第 5 图 式"

    off, msg = p5.measure_plane5(bgr, reader=reader)
    assert off is not None and msg == "ok"
    assert (off.dcol, off.drow) == (1, 2)
    state = tmp_path / "plane5.json"
    ok1, data1 = p5.record_plane5_hint(state, off)
    assert ok1 and data1["dcol"] == 1 and data1["drow"] == 2
    off2 = p5.offset_from_centroids((0, 0), (197, 0), 197)
    ok2, data2 = p5.record_plane5_hint(state, off2)
    assert not ok2 and data2 == data1  # 只记录一次
    ok3, data3 = p5.record_plane5_hint(state, off2, force=True)
    assert ok3 and data3["dcol"] == 1 and data3["drow"] == 0


def test_measure_rejects_other_plane() -> None:
    if not SAMPLE.exists():
        return
    bgr = load_bgr(SAMPLE)

    def reader(_rgb: Any, **_kwargs: Any) -> str:
        return "第 4 图 式"

    off, msg = p5.measure_plane5(bgr, reader=reader)
    assert off is None and "第5图式" in msg


def test_large_special_boss_hint():
    from types import SimpleNamespace

    import numpy as np

    from schemacraft_assistant.flow.mapscan2 import _red_templates

    assert p5.plane_title_is_five("第 5 图")
    frame = np.zeros((240, 240, 3), np.uint8)
    template = _red_templates()["boss_f5_sp"]
    assert template.shape == (55, 55)
    frame[93:148, 93:148] = template[:, :, None]
    hint = SimpleNamespace(x=120, y=120)
    scan = SimpleNamespace(boss=None, hint=hint)
    assert p5._verified_boss(frame, scan) is hint
    frame.fill(0)
    assert p5._verified_boss(frame, scan) is None
