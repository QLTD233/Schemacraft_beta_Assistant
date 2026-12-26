"""Map scanning on a synthetic frame (needs OpenCV + numpy)."""

from __future__ import annotations

import pytest

cv2 = pytest.importorskip("cv2")
np = pytest.importorskip("numpy")

from schemacraft_assistant.capture.frame import Frame  # noqa: E402
from schemacraft_assistant.model.enums import NodeState  # noqa: E402
from schemacraft_assistant.perception.mapscan import (  # noqa: E402
    MapScanError,
    scan_frame,
    scan_frames,
    scan_path,
)

BLUE = (230, 120, 55)  # BGR
CELL = 300
ORIGIN = (700, 300)


def _frame() -> Frame:
    image = np.full((1440, 2560, 3), 40, dtype=np.uint8)
    points = {
        0: (ORIGIN[0], ORIGIN[1]),
        1: (ORIGIN[0] + CELL, ORIGIN[1]),
        2: (ORIGIN[0], ORIGIN[1] + CELL),
        3: (ORIGIN[0] + CELL, ORIGIN[1] + CELL),
    }
    for start, end in ((0, 1), (1, 3), (2, 3)):
        cv2.line(image, points[start], points[end], BLUE, 14)
    for point in points.values():
        cv2.circle(image, point, 62, BLUE, -1)
    # the current position is a white lantern-like emblem, not blue
    cv2.circle(image, points[0], 40, (235, 235, 235), 4)
    cv2.line(image, (points[0][0] - 26, points[0][1]), (points[0][0] + 26, points[0][1]), (235, 235, 235), 4)
    cv2.line(image, (points[0][0], points[0][1] - 26), (points[0][0], points[0][1] + 26), (235, 235, 235), 4)
    rgb = cv2.cvtColor(image, cv2.COLOR_BGR2RGB)
    return Frame(2560, 1440, rgb.tobytes())


def test_scan_finds_nodes_edges_and_current() -> None:
    frame = _frame()
    template = np.frombuffer(frame.pixels or b"", dtype=np.uint8).reshape(1440, 2560, 3)
    gray = cv2.cvtColor(template, cv2.COLOR_RGB2GRAY)
    current = gray[ORIGIN[1] - 60 : ORIGIN[1] + 60, ORIGIN[0] - 60 : ORIGIN[0] + 60].copy()
    detected = scan_frame(frame, current_template=current)
    assert len(detected.nodes) == 4
    assert detected.step == pytest.approx(CELL, abs=25)
    current_nodes = [node for node in detected.nodes if node.state is NodeState.CURRENT]
    assert len(current_nodes) == 1
    cells = detected.cells()
    assert len(set(cells.values())) == 4
    assert len(detected.edges) == 3


def test_scan_path_reports_bad_file() -> None:
    with pytest.raises(MapScanError):
        scan_path("does-not-exist.png")


def _blinky_frames() -> tuple[Frame, Frame]:
    """Same map twice: icons bright, then semi-transparent (blink phase)."""
    base = np.full((1440, 2560, 3), 40, dtype=np.uint8)
    points = {
        0: (ORIGIN[0], ORIGIN[1]),
        1: (ORIGIN[0] + CELL, ORIGIN[1]),
        2: (ORIGIN[0], ORIGIN[1] + CELL),
        3: (ORIGIN[0] + CELL, ORIGIN[1] + CELL),
    }
    for start, end in ((0, 1), (1, 3), (2, 3)):
        cv2.line(base, points[start], points[end], BLUE, 14)
    for point in points.values():
        cv2.circle(base, point, 62, BLUE, -1)
    frames = []
    for ink in ((245, 245, 245), (150, 140, 130)):
        image = base.copy()
        for point in points.values():
            cv2.line(image, (point[0] - 24, point[1]), (point[0] + 24, point[1]), ink, 6)
            cv2.line(image, (point[0], point[1] - 24), (point[0], point[1] + 24), ink, 6)
        rgb = cv2.cvtColor(image, cv2.COLOR_BGR2RGB)
        frames.append(Frame(2560, 1440, rgb.tobytes()))
    return frames[0], frames[1]


def test_scan_frames_reads_icons_through_the_blink(tmp_path) -> None:
    from schemacraft_assistant.capture.png import write_rgb_png
    from schemacraft_assistant.perception.icons import IconTemplates

    bright, dim = _blinky_frames()
    pixels = np.frombuffer(bright.pixels or b"", dtype=np.uint8).reshape(1440, 2560, 3)
    gray = cv2.cvtColor(pixels, cv2.COLOR_RGB2GRAY)
    template = gray[ORIGIN[1] - 40 : ORIGIN[1] + 40, ORIGIN[0] - 40 : ORIGIN[0] + 40]
    template_bgr = cv2.cvtColor(template, cv2.COLOR_GRAY2BGR)
    write_rgb_png(
        tmp_path / "battle.png",
        template.shape[1],
        template.shape[0],
        cv2.cvtColor(template_bgr, cv2.COLOR_BGR2RGB).tobytes(),
    )
    icons = IconTemplates(tmp_path)
    single = scan_frame(dim, icons=icons)
    merged = scan_frames([dim, bright], icons=icons)
    assert merged.nodes
    assert [node.icon for node in merged.nodes] == ["battle"] * len(merged.nodes)
    assert min(node.confidence for node in merged.nodes) >= min(
        node.confidence for node in single.nodes
    )


def test_touching_nodes_are_split_by_opening() -> None:
    image = np.full((900, 1400, 3), 40, dtype=np.uint8)
    left, right = (500, 450), (760, 450)
    cv2.line(image, left, right, BLUE, 16)
    cv2.circle(image, left, 58, BLUE, -1)
    cv2.circle(image, right, 58, BLUE, -1)
    rgb = cv2.cvtColor(image, cv2.COLOR_BGR2RGB)
    detected = scan_frame(Frame(1400, 900, rgb.tobytes()))
    assert len(detected.nodes) == 2
    assert detected.step == pytest.approx(260, abs=30)
    assert len(detected.edges) == 1
    assert {node.state for node in detected.nodes} == {NodeState.REACHABLE}
