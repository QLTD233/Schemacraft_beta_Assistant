"""File naming for recordings and screenshots.

Recordings are written into a dedicated folder and named after the source plus
a timestamp, e.g. ``LimbusCompany_20261206_165000.mp4``.  When the name is
already taken (two starts inside the same second) a ``-2``, ``-3`` suffix is
appended instead of overwriting the earlier clip.
"""

from __future__ import annotations

import re
from datetime import datetime
from pathlib import Path

#: Characters Windows does not allow in a file name.
_ILLEGAL = re.compile(r'[<>:"/\\|?*\x00-\x1f]')


def slugify(text: str, *, fallback: str = "capture", max_length: int = 48) -> str:
    """Turn a window title into a safe file name fragment."""
    cleaned = _ILLEGAL.sub("_", text).strip().strip(".")
    cleaned = re.sub(r"\s+", "_", cleaned)
    if not cleaned:
        cleaned = fallback
    return cleaned[:max_length]


def timestamped_path(
    directory: str | Path,
    prefix: str,
    *,
    suffix: str = ".mp4",
    now: datetime | None = None,
) -> Path:
    """Return ``<directory>/<prefix>_<YYYYmmdd_HHMMSS><suffix>`` that is free."""
    directory = Path(directory)
    stamp = (now or datetime.now()).strftime("%Y%m%d_%H%M%S")
    stem = f"{slugify(prefix)}_{stamp}"
    candidate = directory / f"{stem}{suffix}"
    counter = 2
    while candidate.exists():
        candidate = directory / f"{stem}-{counter}{suffix}"
        counter += 1
    return candidate


def next_clip_path(
    directory: str | Path,
    prefix: str,
    *,
    now: datetime | None = None,
) -> Path:
    """Recordings are MP4 when OpenCV is available; the recorder may fall back."""
    return timestamped_path(directory, prefix, suffix=".mp4", now=now)
