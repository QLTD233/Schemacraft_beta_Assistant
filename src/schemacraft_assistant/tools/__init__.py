"""Developer tools that run on the host: ROI annotation and template export."""

from __future__ import annotations

from .masks import DEFAULT_TOLERANCE, build_mask, default_border_seeds
from .roi import (
    MAX_POINTS,
    MIN_POINTS,
    NAME_PRESETS,
    SCHEMA,
    Region,
    RoiSet,
    bbox_of,
    export_template,
    export_templates,
    fit_scale,
    next_free_name,
    polygon_contains,
    sidecar_path,
    template_dir,
    template_relpath,
    view_to_image,
)
from .template_io import TemplateSaved, load_template_meta, save_template

__all__ = [
    "DEFAULT_TOLERANCE",
    "MAX_POINTS",
    "MIN_POINTS",
    "NAME_PRESETS",
    "SCHEMA",
    "Region",
    "RoiSet",
    "TemplateSaved",
    "bbox_of",
    "build_mask",
    "default_border_seeds",
    "export_template",
    "export_templates",
    "fit_scale",
    "load_template_meta",
    "next_free_name",
    "polygon_contains",
    "save_template",
    "sidecar_path",
    "template_dir",
    "template_relpath",
    "view_to_image",
]
