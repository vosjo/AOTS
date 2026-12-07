"""
Flags of a parameter record ``(value, err_l, err_u, unit[, flags])``.

``flags`` is True for a parameter held fixed in the fit (older form) or a dict
``{'fixed': bool, 'limit': int}``; ``limit`` is -1 for an upper limit (e.g. an
abundance whose lines are not detected), +1 for a lower limit, 0 otherwise.
In HDF5 they are the parameter dataset attributes ``fixed`` and ``limit``.
"""

from __future__ import annotations

from typing import Any


def parse_flags(flags: Any) -> tuple[bool, int]:
    """(fixed, limit) of a record's flags element (None, bool or dict)."""
    if isinstance(flags, dict):
        return bool(flags.get('fixed')), _limit(flags.get('limit'))
    return bool(flags), 0


def record_flags(record) -> tuple[bool, int]:
    """(fixed, limit) of a record tuple/list."""
    return parse_flags(record[4] if len(record) > 4 else None)


def flags_value(fixed: bool, limit: int) -> Any:
    """The flags element for a record: None (no flags), True (fixed only) or a dict."""
    limit = _limit(limit)
    if limit:
        return {'fixed': bool(fixed), 'limit': limit}
    return True if fixed else None


def _limit(value: Any) -> int:
    try:
        value = int(value or 0)
    except (TypeError, ValueError):
        return 0
    return (value > 0) - (value < 0)
