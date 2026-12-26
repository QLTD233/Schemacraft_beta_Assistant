"""ROI-driven template matching: nested child classification."""

from __future__ import annotations

from pathlib import Path

import pytest

pytest.importorskip("cv2")
pytest.importorskip("numpy")

import cv2
import numpy as np

from schemacraft_assistant.capture.frame import Frame
from schemacraft_assistant.perception.roimatch import RoiMatchError, RoiTemplates
from schemacraft_assistant.tools import roi_tree
from schemacraft_assistant.tools.roi import Region, RoiSet, export_templates


def _frame_from_bgr(bgr: np.ndarray) -> Frame:
    rgb = cv2.cvtColor(bgr, cv2.COLOR_BGR2RGB)
    return Frame(bgr.shape[1], bgr.shape[0], rgb.tobytes())


def build_scene() -> np.ndarray:
    scene = np.full((300, 420, 3), 30, np.uint8)
    for y in range(30, 120):
        for x in range(40, 180):
            scene[y, x] = (60 + (x % 40), 80 + (y % 30), 120)
    cv2.line(scene, (65, 60), (95, 60), (250, 250, 250), 3)
    cv2.line(scene, (80, 52), (80, 75), (250, 250, 250), 3)
    cv2.circle(scene, (129, 64), 15, (10, 10, 240), -1)
    return scene


def prepare(tmp_path: Path, scene: np.ndarray, roiset: RoiSet) -> Path:
    sidecar = tmp_path / "scene.png.roi.json"
    roiset.save(sidecar)
    export_templates(roiset, _frame_from_bgr(scene), sidecar=sidecar)
    roiset.save(sidecar)
    return sidecar


def test_match_with_child_label(tmp_path: Path) -> None:
    scene = build_scene()
    roiset = RoiSet(image="scene.png", width=420, height=300)
    roiset.add(Region("card", roi_tree.rect_points((40, 30, 140, 90)), kind="rect", note="card"))
    roiset.add(
        Region("persona", roi_tree.rect_points((60, 50, 40, 30)), kind="rect", note="persona", parent="card")
    )

    hit = RoiTemplates.load(prepare(tmp_path, scene, roiset)).match(scene)[0]
    assert hit.score > 0.9
    assert hit.label == "persona"
    assert hit.child_score > 0.9
    assert hit.box == (40, 30, 140, 90)


def test_uniform_child_is_unknown(tmp_path: Path) -> None:
    scene = build_scene()
    roiset = RoiSet(image="scene.png", width=420, height=300)
    roiset.add(Region("card", roi_tree.rect_points((40, 30, 140, 90)), kind="rect", note="card"))
    roiset.add(Region("blank", roi_tree.rect_points((260, 200, 20, 20)), kind="rect", note="blank", parent="card"))

    hit = RoiTemplates.load(prepare(tmp_path, scene, roiset)).match(scene, allow_unknown=True)[0]
    assert hit.label == "unknown"
    assert hit.child_score == 0.0


def test_missing_templates_raise(tmp_path: Path) -> None:
    roiset = RoiSet(image="scene.png", width=420, height=300)
    roiset.add(Region("card", roi_tree.rect_points((40, 30, 140, 90)), kind="rect"))
    sidecar = tmp_path / "scene.png.roi.json"
    roiset.save(sidecar)
    with pytest.raises(RoiMatchError):
        RoiTemplates.load(sidecar)


def test_cli_roimatch(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    from schemacraft_assistant.cli import main

    scene = build_scene()
    roiset = RoiSet(image="scene.png", width=420, height=300)
    roiset.add(Region("card", roi_tree.rect_points((40, 30, 140, 90)), kind="rect", note="card"))
    roiset.add(
        Region("persona", roi_tree.rect_points((60, 50, 40, 30)), kind="rect", note="persona", parent="card")
    )
    sidecar = prepare(tmp_path, scene, roiset)
    image = tmp_path / "scene.png"
    cv2.imwrite(str(image), scene)

    code = main(["roimatch", "--image", str(image), "--sidecar", str(sidecar)])
    assert code == 0
    out = capsys.readouterr().out
    assert '"label": "persona"' in out


def test_masked_layout_match_survives_different_content(tmp_path: Path) -> None:
    def scene(portrait: tuple[int, int, int], offset: tuple[int, int] = (0, 0)) -> np.ndarray:
        canvas = np.full((320, 460, 3), 25, np.uint8)
        x, y = 40 + offset[0], 40 + offset[1]
        cv2.rectangle(canvas, (x, y), (x + 160, y + 220), (230, 230, 230), 3)
        cv2.rectangle(canvas, (x + 12, y + 12), (x + 148, y + 148), portrait, -1)
        cv2.putText(canvas, "ABC", (x + 14, y + 200), cv2.FONT_HERSHEY_SIMPLEX, 0.8, (210, 210, 210), 2)
        return canvas

    source = scene((90, 40, 200))
    target = scene((40, 200, 90), offset=(200, 60))
    roiset = RoiSet(image="scene.png", width=460, height=320)
    roiset.add(Region("card", roi_tree.rect_points((40, 40, 160, 220)), kind="rect"))
    roiset.add(
        Region("portrait", roi_tree.rect_points((52, 52, 136, 136)), kind="rect", parent="card")
    )
    sidecar = prepare(tmp_path, source, roiset)

    hits = RoiTemplates.load(sidecar).match(target, threshold=0.7, allow_unknown=True)
    assert hits, "masked layout match should find the card at its shifted position"
    x, y, w, h = hits[0].box
    assert abs(x - 240) <= 4 and abs(y - 100) <= 4
    assert (w, h) == (160, 220)
    assert hits[0].score > 0.7
