"""Screen book: recognise which game screen the flow is on.

Each flow step is a screenshot with ROI annotations:

* ``sign_*``     -- static parts (buttons, icons); used as templates.
* ``sign_ocr_*`` -- text strips; read with the Windows OCR engine.

A *scenario* is a folder of numbered steps::

    shots/流程/入口+初始/1/1.png        + 1.png.roi.json
    shots/流程/入口+初始/2/2.png        + 2.png.roi.json

``ScreenBook.load`` indexes those folders; ``detect`` matches a frame against
every screen's sign templates and returns the best one; ``texts`` runs OCR on
the screen's text strips so a caller can branch on what is written.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import cv2
import numpy as np

from ..capture.frame import Frame, image_from_file
from ..tools.roi import RoiSet
from . import japanese

SCALES: tuple[float, ...] = (0.9, 0.95, 1.0, 1.05, 1.1)
DEFAULT_THRESHOLD = 0.55
_WS = " -_/\\·．.,，。:：;；!！?？()（）[]【】\t\n\r"


class FlowError(Exception):
    """Raised when a flow screen cannot be loaded or matched."""


@dataclass(slots=True)
class Sign:
    name: str
    box: tuple[int, int, int, int]
    gray: np.ndarray[Any, Any] | None = None


_OCR_PREFIX = re.compile(r"^(?:sign_ocr|ocr)_?\d+$")


@dataclass(slots=True)
class TextField:
    name: str
    box: tuple[int, int, int, int]


def normalize_text(text: str) -> str:
    """Drop whitespace and punctuation so OCR spacing cannot break equality."""

    return "".join(ch for ch in text if ch not in _WS).lower()


@dataclass(slots=True)
class ScreenSpec:
    key: str
    name: str
    image: Path
    width: int = 0
    height: int = 0
    signs: list[Sign] = field(default_factory=list)
    states: list[Sign] = field(default_factory=list)
    state_glyphs: dict[str, Any] = field(default_factory=dict)
    texts: list[TextField] = field(default_factory=list)

    def sign_boxes(self) -> dict[str, tuple[int, int, int, int]]:
        return {sign.name: sign.box for sign in self.signs}

    def text_boxes(self) -> dict[str, tuple[int, int, int, int]]:
        return {field_.name: field_.box for field_ in self.texts}

    def load_templates(self) -> None:
        frame = image_from_file(self.image)
        if frame.pixels is None:
            raise FlowError(f"cannot read {self.image}")
        bgr = np.frombuffer(frame.pixels, np.uint8).reshape(frame.height, frame.width, 3)
        gray = cv2.cvtColor(bgr, cv2.COLOR_RGB2GRAY)
        for sign in self.signs:
            x, y, w, h = sign.box
            sign.gray = gray[y:y + h, x:x + w].copy()
        from .state import glyph

        for state in self.states:
            x, y, w, h = state.box
            state.gray = gray[y:y + h, x:x + w].copy()
            self.state_glyphs[state.name] = glyph(state.gray)


@dataclass(slots=True)
class ScreenMatch:
    spec: ScreenSpec
    score: float
    sign_scores: dict[str, float] = field(default_factory=dict)
    state_scores: dict[str, float] = field(default_factory=dict)
    texts: dict[str, str] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "screen": self.spec.name,
            "key": self.spec.key,
            "score": round(self.score, 4),
            "signs": {k: round(v, 4) for k, v in sorted(self.sign_scores.items())},
            "states": {k: round(v, 4) for k, v in sorted(self.state_scores.items())},
            "texts": dict(sorted(self.texts.items())),
        }


def _score(sign: Sign, gray: np.ndarray[Any, Any]) -> float:
    if sign.gray is None or sign.gray.size == 0:
        return 0.0
    template = sign.gray
    x, y, w, h = sign.box
    best = 0.0
    for scale in SCALES:
        tw = max(6, round(w * scale))
        th = max(6, round(h * scale))
        if tw > gray.shape[1] or th > gray.shape[0] or tw < 6 or th < 6:
            continue
        resized = cv2.resize(template, (tw, th), interpolation=cv2.INTER_AREA)
        scores = cv2.matchTemplate(gray, resized, cv2.TM_CCOEFF_NORMED)
        value = float(np.nanmax(scores))
        best = max(best, value)
        # also check the annotated position directly (scale 1.0 shift of 0)
        if scale == 1.0 and 0 <= x <= gray.shape[1] - w and 0 <= y <= gray.shape[0] - h:
            direct = gray[y:y + h, x:x + w]
            if direct.std() > 1e-6:
                value = float(cv2.matchTemplate(direct, template, cv2.TM_CCOEFF_NORMED)[0, 0])
                best = max(best, value)
    return best


class ScreenBook:
    """All flow screens under one directory."""

    def __init__(self, screens: list[ScreenSpec], root: Path | None = None) -> None:
        self.screens = screens
        self.root = root if root is not None else Path(".")

    @classmethod
    def load(cls, root: Path) -> ScreenBook:
        if not root.is_dir():
            raise FlowError(f"flow directory not found: {root}")
        screens: list[ScreenSpec] = []
        for step in sorted(root.rglob("*.png.roi.json")):
            png = step.with_name(step.name.removesuffix(".roi.json"))
            if not png.is_file():
                fallback = step.parent.parent / png.name
                if not fallback.is_file():
                    continue
                png = fallback
            roiset = RoiSet.load(step)
            rel = png.relative_to(root)
            parts = rel.parts
            scenario = parts[0] if len(parts) > 2 else rel.parent.name
            key = f"{scenario}/{rel.stem}"
            spec = ScreenSpec(key=key, name=scenario, image=png, width=roiset.width, height=roiset.height)
            for region in roiset.regions:
                x, y, w, h = region.bbox
                if region.name.startswith(("sign_ocr_", "ocr_")) or _OCR_PREFIX.match(region.name):
                    spec.texts.append(TextField(name=region.name, box=(x, y, w, h)))
                elif region.name.startswith("state_"):
                    spec.states.append(Sign(name=region.name, box=(x, y, w, h)))
                elif region.name.startswith("sign_") or region.name.startswith("sinner_sign_"):
                    spec.signs.append(Sign(name=region.name, box=(x, y, w, h)))
            if not spec.signs and not spec.states and not spec.texts:
                continue
            screens.append(spec)
        if not screens:
            raise FlowError(f"no annotated screens under {root}")
        return cls(screens, root=root)

    def prepare(self) -> None:
        for spec in self.screens:
            spec.load_templates()

    def match(self, frame: Frame, *, threshold: float = DEFAULT_THRESHOLD, ocr: bool = False) -> ScreenMatch | None:
        if frame.pixels is None:
            raise FlowError("frame has no pixels")
        bgr = np.frombuffer(frame.pixels, np.uint8).reshape(frame.height, frame.width, 3)
        gray = cv2.cvtColor(bgr, cv2.COLOR_RGB2GRAY)
        best: ScreenMatch | None = None
        for spec in self.screens:
            if any(sign.gray is None for sign in spec.signs):
                spec.load_templates()
            scores = {sign.name: _score(sign, gray) for sign in spec.signs}
            total = max(scores.values()) if scores else 0.0
            match = ScreenMatch(spec=spec, score=total, sign_scores=scores)
            if best is None or match.score > best.score:
                best = match
        if best is None or best.score < threshold:
            return None
        if ocr:
            best.texts = read_texts(best.spec, frame)
        return best

    def match_frame(self, frame: Frame, spec: ScreenSpec, *, ocr: bool = False) -> ScreenMatch:
        """Score one specific screen (used by the step runner)."""

        if frame.pixels is None:
            raise FlowError("frame has no pixels")
        bgr = np.frombuffer(frame.pixels, np.uint8).reshape(frame.height, frame.width, 3)
        gray = cv2.cvtColor(bgr, cv2.COLOR_RGB2GRAY)
        if any(sign.gray is None for sign in spec.signs):
            spec.load_templates()
        scores = {sign.name: _score(sign, gray) for sign in spec.signs}
        total = max(scores.values()) if scores else 0.0
        match = ScreenMatch(spec=spec, score=total, sign_scores=scores)
        if ocr:
            match.texts = read_texts(spec, frame)
        return match

    def spec_like(self, fragment: str) -> ScreenSpec:
        """Exact key, else the first key whose step name equals or extends ``fragment``."""

        wanted = fragment.strip("/")
        for candidate in self.screens:
            if candidate.key == wanted:
                return candidate
        last = wanted.split("/")[-1]
        prefix = last + "_"
        matches = [
            c
            for c in self.screens
            if c.key.split("/")[-1] == last or c.key.split("/")[-1].startswith(prefix)
        ]
        if not matches:
            raise FlowError(f"unknown screen: {fragment}")
        matches.sort(key=lambda c: (len(c.key), c.key))
        return matches[0]

    def keys(self) -> list[str]:
        return [spec.key for spec in self.screens]

    def spec(self, key: str) -> ScreenSpec:
        for candidate in self.screens:
            if candidate.key == key:
                return candidate
        raise FlowError(f"unknown screen key: {key}")


def read_texts(spec: ScreenSpec, frame: Frame) -> dict[str, str]:
    from .ocr import read_region

    if frame.pixels is None:
        return {}
    bgr = np.frombuffer(frame.pixels, np.uint8).reshape(frame.height, frame.width, 3)
    rgb = cv2.cvtColor(bgr, cv2.COLOR_BGR2RGB)
    out: dict[str, str] = {}
    scale = frame.width / max(1, spec.width)
    for text_field in spec.texts:
        bx, by, bw, bh = japanese.box(text_field.box)
        x = round(bx * scale)
        y = round(by * scale)
        w = round(bw * scale)
        h = round(bh * scale)
        crop = rgb[y:y + h, x:x + w]
        if crop.size == 0:
            continue
        try:
            out[text_field.name] = read_region(crop)
        except Exception as exc:  # pragma: no cover - OCR backend missing
            out[text_field.name] = f"<ocr error: {exc}>"
    return out


def load_book(root: Path) -> ScreenBook:
    book = ScreenBook.load(root)
    book.prepare()
    return book


__all__ = [
    "DEFAULT_THRESHOLD",
    "FlowError",
    "ScreenBook",
    "ScreenMatch",
    "ScreenSpec",
    "Sign",
    "TextField",
    "load_book",
    "normalize_text",
    "read_texts",
]
