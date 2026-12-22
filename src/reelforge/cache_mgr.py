"""Unified cache inspection, disk-quota enforcement, and safe LRU eviction."""

from __future__ import annotations

import os
import time
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

CACHE_DIRS = ("cache", "inference_cache", "embedding_cache", "downloads")


@dataclass(frozen=True)
class CacheCategoryStats:
    name: str
    path: str
    exists: bool
    file_count: int
    total_bytes: int
    oldest_mtime: float | None
    newest_mtime: float | None


def _is_safe_regular_file(base: Path, path: Path) -> bool:
    if path.is_symlink() or not path.is_file():
        return False
    try:
        path.resolve().relative_to(base.resolve())
        return True
    except (OSError, ValueError):
        return False


def inspect_caches(root: Path) -> dict[str, Any]:
    """Return per-category and total cache storage statistics (excludes active jobs/)."""
    categories: list[dict[str, Any]] = []
    total_files = 0
    total_bytes = 0
    for name in CACHE_DIRS:
        cdir = root / name
        if not cdir.is_dir() or cdir.is_symlink():
            categories.append(asdict(CacheCategoryStats(name, str(cdir), False, 0, 0, None, None)))
            continue
        count = 0
        size = 0
        oldest: float | None = None
        newest: float | None = None
        for item in cdir.rglob("*"):
            if not _is_safe_regular_file(cdir, item):
                continue
            try:
                st = item.stat()
            except OSError:
                continue
            count += 1
            size += st.st_size
            oldest = st.st_mtime if oldest is None else min(oldest, st.st_mtime)
            newest = st.st_mtime if newest is None else max(newest, st.st_mtime)
        total_files += count
        total_bytes += size
        categories.append(
            asdict(CacheCategoryStats(name, str(cdir), True, count, size, oldest, newest))
        )
    return {
        "root": str(root),
        "total_files": total_files,
        "total_bytes": total_bytes,
        "total_mb": round(total_bytes / (1024 * 1024), 3),
        "categories": categories,
    }


def prune_caches(
    root: Path,
    *,
    max_total_bytes: int | None = None,
    max_age_days: float | None = None,
    dry_run: bool = False,
) -> dict[str, Any]:
    """Safely prune cache directories only (never evicts jobs/ or symlinks)."""
    now = time.time()
    age_cutoff = now - max_age_days * 86400.0 if max_age_days is not None else None
    entries: list[tuple[float, int, Path]] = []
    total_bytes = 0

    for name in CACHE_DIRS:
        cdir = root / name
        if not cdir.is_dir() or cdir.is_symlink():
            continue
        for item in cdir.rglob("*"):
            if not _is_safe_regular_file(cdir, item):
                continue
            try:
                st = item.stat()
            except OSError:
                continue
            access_ts = min(st.st_mtime, st.st_atime) if st.st_atime > 0 else st.st_mtime
            entries.append((access_ts, st.st_size, item))
            total_bytes += st.st_size

    # Oldest accessed/modified first
    entries.sort(key=lambda t: t[0])
    removed_files = 0
    freed_bytes = 0
    remaining_bytes = total_bytes

    for ts, size, path in entries:
        too_old = age_cutoff is not None and ts < age_cutoff
        over_quota = max_total_bytes is not None and remaining_bytes > max_total_bytes
        if not too_old and not over_quota:
            continue
        if not dry_run:
            try:
                os.unlink(path)
            except FileNotFoundError:
                continue
            except OSError:
                continue
        removed_files += 1
        freed_bytes += size
        remaining_bytes -= size

    return {
        "dry_run": dry_run,
        "removed_files": removed_files,
        "freed_bytes": freed_bytes,
        "remaining_bytes": max(0, remaining_bytes),
        "remaining_mb": round(max(0, remaining_bytes) / (1024 * 1024), 3),
    }
