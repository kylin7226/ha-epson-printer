"""Last-known-value helpers for a printer that is not always online.

The printer is a household device: it gets switched off, sleeps, or drops off
Wi-Fi. In that case the integration must NOT flip every entity to
``unavailable`` nor log errors — it should keep showing the values from the
last successful poll (ink levels in particular) and simply flag the device as
offline.

These helpers are intentionally free of Home Assistant imports so they can be
unit-tested in isolation.
"""

from __future__ import annotations

from typing import Any

__all__ = ["has_data", "is_empty", "merge_section"]


def is_empty(value: Any) -> bool:
    """Return True for "no information" values (None, "", {}, []).

    ``0`` and ``False`` are *real* values (empty ink tank, zero page count) and
    are therefore NOT considered empty.
    """
    if value is None:
        return True
    if isinstance(value, str):
        return not value.strip()
    if isinstance(value, (dict, list, tuple, set)):
        return not value
    return False


def merge_section(
    cached: dict[str, Any] | None,
    fresh: dict[str, Any] | None,
) -> dict[str, Any]:
    """Overlay ``fresh`` on ``cached``, keeping the cache for empty fields.

    Used per data section (product / maintenance / IPP): a partially readable
    page, or a page that suddenly stops reporting a field, must not blank out
    values that were already known.
    """
    merged: dict[str, Any] = dict(fresh or {})
    for key, old_value in (cached or {}).items():
        if is_empty(merged.get(key)):
            merged[key] = old_value
    return merged


def has_data(section: dict[str, Any] | None) -> bool:
    """Return True when a parsed section contains at least one real value."""
    return any(not is_empty(value) for value in (section or {}).values())
