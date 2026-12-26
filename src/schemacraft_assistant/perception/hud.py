"""Read the two fixed HUD numbers: the dice point and the remaining rolls.

Both live at fixed spots in the bottom-right corner (2560x1440):

* the dice badge shows the last roll, or ``?`` before the die is thrown;
* the blue banner next to it shows the remaining rolls.

The digits are rendered in one bold face, so a single set of small glyph
templates (``assets/hud/<label>.png``, ``q`` for the question mark) is enough:
each candidate is normalised to 32x48 and compared with normalised correlation.
Brightness/opacity changes (the icons blink) do not matter because the mask is
built from the red/green channels, which the blue banner keeps dark, and the
correlation is invariant to overall brightness.

When the banner reports a value whose glyph was never captured (6-9 today),
the reader returns ``None`` for that number instead of guessing; the template
set can be extended by dropping ``6.png`` ... ``9.png`` into the HUD folder.
"""

from __future__ import annotations

from dataclasses import dataclass
from importlib import resources
from pathlib import Path
from typing import Any, cast

from ..capture.frame import CaptureError, Frame

DICE_ROI = (1990, 990, 2260, 1250)
DICE_DIGIT_ROI = (2109, 1034, 2166, 1126)
THROWS_ROI = (2320, 1020, 2470, 1135)
MIN_CONFIDENCE = 0.80
UNROLLED = "?"

_GLYPH_SIZE = (32, 48)


@dataclass(frozen=True, slots=True)
class HudRead:
    """What the bottom-right HUD says."""

    roll: int | None
    throws: int | None
    roll_glyph: str | None = None
    throws_glyph: str | None = None
    roll_score: float = 0.0
    throws_score: float = 0.0
    extra: int | None = None
    extra_score: float = 0.0

    @property
    def rolled(self) -> bool:
        return self.roll is not None

    def describe(self) -> str:
        roll = "未掷" if self.roll is None and self.roll_glyph in (UNROLLED, "q") else (
            str(self.roll) if self.roll is not None else "?"
        )
        throws = str(self.throws) if self.throws is not None else "?"
        suffix = f" · 额外投掷 +{self.extra}" if self.extra is not None else ""
        return f"骰子 {roll} · 剩余投掷 {throws}{suffix}"

    def to_dict(self) -> dict[str, object]:
        return {
            "roll": self.roll,
            "extra": self.extra,
            "extra_score": round(self.extra_score, 4),
            "throws": self.throws,
            "roll_glyph": self.roll_glyph,
            "throws_glyph": self.throws_glyph,
            "roll_score": round(self.roll_score, 4),
            "throws_score": round(self.throws_score, 4),
        }


class HudError(RuntimeError):
    """The HUD could not be read because the vision extras are missing."""


def _cv2_np() -> tuple[Any, Any]:
    try:
        import cv2
        import numpy
    except ImportError as exc:  # pragma: no cover - depends on the install
        raise HudError(
            "HUD reading needs the vision extra: python -m pip install -e '.[vision]'"
        ) from exc
    return cv2, numpy


def _scaled(frame: Frame, box: tuple[int, int, int, int]) -> tuple[int, int, int, int]:
    """Scale a canonical 2560x1440 ROI to *frame*."""
    sx = frame.width / 2560
    sy = frame.height / 1440
    left, top, right, bottom = box
    return (
        round(left * sx),
        round(top * sy),
        round(right * sx),
        round(bottom * sy),
    )


def _normalise(np: Any, mask: Any, bbox: tuple[int, int, int, int]) -> Any:
    """Crop *mask* to *bbox* and centre it on a 32x48 canvas."""
    import cv2

    x0, y0, x1, y1 = bbox
    crop = mask[y0:y1, x0:x1]
    height, width = crop.shape[:2]
    scale = min(_GLYPH_SIZE[0] / max(1, width), _GLYPH_SIZE[1] / max(1, height))
    resized = cv2.resize(
        crop,
        (max(1, int(width * scale)), max(1, int(height * scale))),
        interpolation=cv2.INTER_AREA,
    )
    canvas = np.zeros((_GLYPH_SIZE[1], _GLYPH_SIZE[0]), np.uint8)
    height, width = resized.shape[:2]
    top = (_GLYPH_SIZE[1] - height) // 2
    left = (_GLYPH_SIZE[0] - width) // 2
    canvas[top : top + height, left : left + width] = resized
    return canvas


def glyphs_in(
    np: Any,
    bgr: Any,
    roi: tuple[int, int, int, int],
    *,
    min_height: int = 32,
    min_area: int = 180,
    ratio: float = 0.62,
) -> list[object]:
    """Return normalised glyphs of digit-like blobs inside *roi* (left to right)."""
    import cv2

    x0, y0, x1, y1 = roi
    patch = bgr[y0:y1, x0:x1]
    if patch.size == 0:
        return []
    # The banner is blue, so the red/green channels keep it dark while the
    # white (or red) digits stay bright.
    bright = patch[:, :, 1:].max(axis=2).astype(np.int16)
    peak = float(np.percentile(bright, 99))
    threshold = max(120.0, ratio * peak)
    mask: Any = (bright > threshold).astype(np.uint8)
    components = cast(Any, cv2.connectedComponentsWithStats)
    count, labels, stats, _ = components(mask, 8)
    found: list[tuple[int, object]] = []
    for index in range(1, count):
        left, top, width, height, area = stats[index]
        if height < min_height or area < min_area or width > 0.8 * height:
            continue
        blob = (labels == index).astype(np.uint8) * 255
        found.append((int(left), _normalise(np, blob, (int(left), int(top), int(left + width), int(top + height)))))
    found.sort(key=lambda item: item[0])
    return [glyph for _, glyph in found]


def _ncc(np: object, a: object, b: object) -> float:
    a_float = a.astype(np.float32)  # type: ignore[attr-defined]
    b_float = b.astype(np.float32)  # type: ignore[attr-defined]
    a_float -= a_float.mean()
    b_float -= b_float.mean()
    denominator = float(np.sqrt((a_float * a_float).sum()) * np.sqrt((b_float * b_float).sum()))  # type: ignore[attr-defined]
    if denominator < 1e-6:
        return 0.0
    return float((a_float * b_float).sum() / denominator)


def _hud_asset_dir() -> Path:
    root = resources.files("schemacraft_assistant.perception")
    return Path(str(root)) / "assets" / "hud"


class HudReader:
    """Digit templates + the two ROIs."""

    def __init__(self, template_dir: str | Path | None = None, *, threshold: float = MIN_CONFIDENCE) -> None:
        self.threshold = threshold
        directory = Path(template_dir) if template_dir is not None else _hud_asset_dir()
        self.templates: list[tuple[str, object]] = []
        self.badge: object | None = None
        if not directory.is_dir():
            return
        cv2, _np = _cv2_np()
        badge_path = directory / "q_badge.png"
        if badge_path.exists():
            self.badge = cv2.imread(str(badge_path), cv2.IMREAD_GRAYSCALE)
        for path in sorted(directory.glob("*.png")):
            if path.name == "q_badge.png":
                continue
            label = path.stem.split("_", 1)[0]
            glyph = cv2.imread(str(path), cv2.IMREAD_GRAYSCALE)
            if glyph is None:
                continue
            if glyph.shape[:2] != (_GLYPH_SIZE[1], _GLYPH_SIZE[0]):
                glyph = cv2.resize(glyph, _GLYPH_SIZE, interpolation=cv2.INTER_AREA)
            self.templates.append((label, glyph))
        self.templates.sort(key=lambda item: item[0])

    @property
    def labels(self) -> tuple[str, ...]:
        return tuple(label for label, _ in self.templates)

    def _best(self, np: Any, glyph: Any) -> tuple[str | None, float]:
        best_label: str | None = None
        best_score = 0.0
        for label, template in self.templates:
            score = _ncc(np, glyph, template)
            if score > best_score:
                best_label, best_score = label, score
        return best_label, best_score

    def read(self, frame: Frame) -> HudRead:
        """Read the dice point and the remaining rolls from one frame."""
        if frame.pixels is None:
            raise CaptureError("cannot read the HUD from an empty frame")
        cv2, np = _cv2_np()
        rgb = np.frombuffer(frame.pixels, np.uint8).reshape(frame.height, frame.width, 3)
        bgr = cv2.cvtColor(rgb, cv2.COLOR_RGB2BGR)

        scale = min(frame.width / 2560, frame.height / 1440)
        min_height = max(8, round(32 * scale))
        min_area = max(20, round(180 * scale * scale))
        dice_roi = _scaled(frame, DICE_ROI)
        roll_glyph = self._read_one(np, bgr, dice_roi, min_height=min_height, min_area=min_area)
        # Bright map fragments can appear beside the die. Check its fixed centre
        # before the whole-badge fallback mistakes a rolled die for a question mark.
        if roll_glyph is None or roll_glyph[0] not in ("1", "2", "3"):
            centre = self._read_one(np, bgr, _scaled(frame, DICE_DIGIT_ROI),
                                    min_height=min_height, min_area=min_area)
            if centre and centre[0] in ("1", "2", "3"):
                roll_glyph = centre
        if roll_glyph is None or roll_glyph[0] not in "0123456789":
            badge = self._read_badge(cv2, np, bgr, dice_roi)
            if badge is not None:
                roll_glyph = badge
        roll = None if roll_glyph is None or roll_glyph[0] == UNROLLED else _number(roll_glyph)
        throws_roi = _scaled(frame, THROWS_ROI)
        throws_glyph = self._read_one(np, bgr, throws_roi, min_height=min_height, min_area=min_area)
        throws = _number(throws_glyph)
        from ..flow.mapread import read_extra

        extra, extra_score = read_extra(bgr)
        return HudRead(
            extra=extra, extra_score=extra_score,
            roll=roll,
            throws=throws,
            roll_glyph=roll_glyph[0] if roll_glyph else None,
            throws_glyph=throws_glyph[0] if throws_glyph else None,
            roll_score=roll_glyph[1] if roll_glyph else 0.0,
            throws_score=throws_glyph[1] if throws_glyph else 0.0,
        )

    def _read_badge(self, cv2: Any, np: Any, bgr: Any, roi: tuple[int, int, int, int]) -> tuple[str, float] | None:
        """Whole-badge fallback: the unrolled die is easier to spot as a badge."""
        if self.badge is None:
            return None
        x0, y0, x1, y1 = roi
        patch = bgr[y0:y1, x0:x1]
        if patch.size == 0:
            return None
        gray = cv2.cvtColor(patch, cv2.COLOR_BGR2GRAY)
        best = 0.0
        for scale in (0.85, 0.95, 1.0, 1.05, 1.15):
            template = cv2.resize(self.badge, None, fx=scale, fy=scale)
            if template.shape[0] >= gray.shape[0] or template.shape[1] >= gray.shape[1]:
                continue
            response = cv2.matchTemplate(gray, template, cv2.TM_CCOEFF_NORMED)
            response = np.nan_to_num(response, nan=0.0, posinf=0.0, neginf=0.0)
            best = max(best, float(response.max()))
        if best < 0.65:
            return None
        return UNROLLED, best

    def _read_one(
        self,
        np: object,
        bgr: Any,
        roi: tuple[int, int, int, int],
        *,
        min_height: int = 32,
        min_area: int = 180,
    ) -> tuple[str, float] | None:
        glyphs = glyphs_in(np, bgr, roi, min_height=min_height, min_area=min_area)
        if not glyphs:
            return None
        labels: list[str] = []
        score = 0.0
        for glyph in glyphs:
            label, confidence = self._best(np, glyph)
            if label is None or confidence < self.threshold:
                return None
            labels.append(label)
            score = min(score, confidence) if score else confidence
        if len(labels) > 2:
            return None
        return "".join(labels), score


def _number(found: tuple[str, float] | None) -> int | None:
    if found is None:
        return None
    label = found[0]
    if not label.isdigit() or len(label) > 2:
        return None
    return int(label)


def read_hud(frame: Frame, *, reader: HudReader | None = None) -> HudRead:
    """Convenience wrapper around :class:`HudReader`."""
    return (reader or HudReader()).read(frame)
