# common/cutoff.py
from __future__ import annotations

from datetime import datetime, timedelta, timezone

"""
Single source of truth for MongoDB → BigQuery cutoff + archive windows.

IMPORTANT:
- This module MUST NOT import anything from workflows, activities, worker, etc.
- It must stay a simple, dependency-free config module to avoid circular imports.
"""

# For TESTING (1 week cutoff)
CUTOFF = timedelta(weeks=1)

# For PRODUCTION (e.g. 6 months), later:
# CUTOFF = timedelta(days=180)

__all__ = [
    "CUTOFF",
    "compute_cutoff_window",
    "compute_archive_end_ts",
    "compute_archive_window",
    "compute_archive_window_24h",
    "parse_iso_z",
]


def compute_cutoff_window(now: datetime, cutoff: timedelta) -> tuple[str, str]:
    """
    Returns (start_ts, end_ts) as ISO strings in UTC with 'Z'.
    Window is [start_ts, end_ts)

    This is a generic helper: start = now - cutoff, end = now
    """
    now_utc = _as_utc(now)
    end = now_utc
    start = end - cutoff
    return _to_iso_z(start), _to_iso_z(end)


def compute_archive_end_ts(now: datetime, cutoff: timedelta) -> str:
    """
    For rolling archival: archive_end = now - cutoff

    Example:
      cutoff=7d => archive_end is the timestamp exactly 7 days behind now.
    """
    now_utc = _as_utc(now)
    archive_end = now_utc - cutoff
    return _to_iso_z(archive_end)


def compute_archive_window(now: datetime, cutoff: timedelta) -> tuple[str, str]:
    """
    Full "old data" window up to archive_end:
      start = 1970-01-01T00:00:00Z
      end   = now - cutoff

    Window is [start, end)
    """
    end_ts = compute_archive_end_ts(now, cutoff)
    return "1970-01-01T00:00:00Z", end_ts


def compute_archive_window_24h(now: datetime, cutoff: timedelta) -> tuple[str, str]:
    """
    24h rolling window of "newly-old" data:
      archive_end   = now - cutoff
      archive_start = archive_end - 24h

    Window is [archive_start, archive_end)
    """
    end = parse_iso_z(compute_archive_end_ts(now, cutoff))
    start = end - timedelta(hours=24)
    return _to_iso_z(start), _to_iso_z(end)


def parse_iso_z(s: str) -> datetime:
    """
    Parse ISO string with optional trailing 'Z' into timezone-aware UTC datetime.
    """
    s = s.strip()
    if s.endswith("Z"):
        s = s[:-1] + "+00:00"
    dt = datetime.fromisoformat(s)
    return _as_utc(dt)


def _as_utc(dt: datetime) -> datetime:
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def _to_iso_z(dt: datetime) -> str:
    dt = _as_utc(dt)
    dt = dt.replace(microsecond=0)
    return dt.isoformat().replace("+00:00", "Z")
