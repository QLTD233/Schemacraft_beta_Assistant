"""Static game data adapted from the LCWA project (names, identities, keywords)."""

from __future__ import annotations

from schemacraft_assistant.data.identities import (
    DEFAULT_LCWA_DIR,
    IdentityRecord,
    IdentityTable,
    load_identities,
)

__all__ = ["DEFAULT_LCWA_DIR", "IdentityRecord", "IdentityTable", "load_identities"]
