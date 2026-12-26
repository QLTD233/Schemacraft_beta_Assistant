"""Saving templates (and optional background masks) from a framed region.

The ROI marker answers *where* something is; this module answers *what* it
looks like.  A saved template is three files sharing one stem::

    templates/node_event_1.png        # RGB, or RGBA when a mask is used
    templates/node_event_1.mask.png   # grayscale mask (only when masked)
    templates/node_event_1.json       # bbox, seeds, tolerance, source

The JSON is deliberately small and stable so a later matcher can rediscover
the template without scanning the folder.
"""

from __future__ import annotations

import json
import re
import time
from dataclasses import dataclass
from pathlib import Path
from typing import cast

from ..capture.frame import Frame
from .masks import DEFAULT_TOLERANCE, build_mask

SCHEMA = "schemacraft.template/1"

_ILLEGAL = re.compile(r'[<>:"/\\|?*\x00-\x1f]')


def _safe_stem(name: str) -> str:
    cleaned = _ILLEGAL.sub("_", name).strip().strip(".")
    cleaned = re.sub(r"\s+", "_", cleaned)
    return cleaned or "template"


@dataclass(frozen=True, slots=True)
class TemplateSaved:
    """Paths and geometry of one saved template."""

    name: str
    template: Path
    mask: Path | None
    meta: Path
    box: tuple[int, int, int, int]
    masked: bool

    def describe(self) -> str:
        extra = " + 蒙版" if self.masked else ""
        return f"{self.template.name} ({self.box[2] - self.box[0]}x{self.box[3] - self.box[1]}{extra})"


def _rgba_from_rgb(pixels: bytes, alpha: bytes) -> bytes:
    """Interleave RGB with an alpha channel into packed RGBA."""
    count = len(alpha)
    try:
        import numpy

        rgb = numpy.frombuffer(pixels, numpy.uint8).reshape(count, 3)
        out = numpy.empty((count, 4), numpy.uint8)
        out[:, :3] = rgb
        out[:, 3] = numpy.frombuffer(alpha, numpy.uint8)
        return bytes(out.tobytes())
    except ImportError:  # pragma: no cover - bare install
        rgba = bytearray(count * 4)
        for index in range(count):
            rgba[index * 4] = pixels[index * 3]
            rgba[index * 4 + 1] = pixels[index * 3 + 1]
            rgba[index * 4 + 2] = pixels[index * 3 + 2]
            rgba[index * 4 + 3] = alpha[index]
        return bytes(rgba)


def _write_rgba_png(path: Path, width: int, height: int, rgba: bytes) -> None:
    from PIL import Image

    image = Image.frombytes("RGBA", (width, height), rgba)
    path.parent.mkdir(parents=True, exist_ok=True)
    image.save(path, format="PNG", optimize=False)


def _write_mask_png(path: Path, width: int, height: int, alpha: bytes) -> None:
    from PIL import Image

    image = Image.frombytes("L", (width, height), alpha)
    path.parent.mkdir(parents=True, exist_ok=True)
    image.save(path, format="PNG", optimize=False)


def save_template(
    frame: Frame,
    box: tuple[int, int, int, int],
    *,
    name: str,
    directory: str | Path,
    seeds: tuple[tuple[int, int], ...] = (),
    tolerance: int = DEFAULT_TOLERANCE,
    masked: bool = False,
    alpha: bytes | None = None,
    mask_source: str | None = None,
    shape: dict[str, object] | None = None,
    source: str = "",
) -> TemplateSaved:
    """Crop *box* from *frame* and save the template (+mask) and metadata.

    ``seeds`` are in **frame** coordinates (the coordinates you clicked on),
    not crop coordinates; they are translated here.  When ``masked`` is true
    and no seed is given, the four corners/edge midpoints are used so the
    common "cut the map background" case still works.

    ``alpha`` is a hand-painted mask cropped to *box* (``width * height`` bytes,
    ``255`` keeps the pixel).  Giving it turns ``masked`` on and takes priority
    over ``seeds``; the metadata records ``mask_source: manual``.
    """
    left, top, right, bottom = box
    if right <= left or bottom <= top:
        raise ValueError(f"template box is empty: {box}")
    width, height = frame.size
    left = max(0, min(left, width - 1))
    top = max(0, min(top, height - 1))
    right = max(left + 1, min(right, width))
    bottom = max(top + 1, min(bottom, height))
    crop = frame.crop(left, top, right, bottom)
    pixels = crop.pixels
    if pixels is None:  # pragma: no cover - guarded by Frame invariants
        raise ValueError("frame has no pixels")

    local_seeds = tuple((x - left, y - top) for x, y in seeds)
    if alpha is not None:
        if len(alpha) != crop.width * crop.height:
            raise ValueError(
                f"alpha holds {len(alpha)} bytes, expected {crop.width * crop.height}"
            )
        masked = True
        mask_source = mask_source or "manual"
    else:
        if masked and not local_seeds:
            from .masks import default_border_seeds

            local_seeds = tuple(default_border_seeds(crop.width, crop.height))
        alpha = (
            build_mask(pixels, crop.width, crop.height, local_seeds, tolerance)
            if masked
            else b""
        )
        mask_source = "auto" if masked else "none"

    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=True)
    stem = _safe_stem(name)
    template_path = directory / f"{stem}.png"
    mask_path = directory / f"{stem}.mask.png" if masked else None
    meta_path = directory / f"{stem}.json"

    if masked:
        _write_rgba_png(template_path, crop.width, crop.height, _rgba_from_rgb(pixels, alpha))
        assert mask_path is not None
        _write_mask_png(mask_path, crop.width, crop.height, alpha)
    else:
        crop.save(template_path)

    meta = {
        "schema": SCHEMA,
        "name": stem,
        "source": source,
        "box": [left, top, right, bottom],
        "size": [crop.width, crop.height],
        "masked": masked,
        "mask_source": mask_source,
        "tolerance": int(tolerance),
        "seeds": [[x, y] for x, y in local_seeds],
        "files": {
            "template": template_path.name,
            "mask": mask_path.name if mask_path is not None else None,
        },
        "created_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
    }
    if shape is not None:
        meta["shape"] = shape
    meta_path.write_text(
        json.dumps(meta, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    return TemplateSaved(
        name=stem,
        template=template_path,
        mask=mask_path,
        meta=meta_path,
        box=(left, top, right, bottom),
        masked=masked,
    )


def load_template_meta(path: str | Path) -> dict[str, object]:
    """Read one template's JSON metadata."""
    payload = json.loads(Path(path).read_text(encoding="utf-8"))
    return cast(dict[str, object], payload)
