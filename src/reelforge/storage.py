"""Bounded source snapshots on the configured workspace filesystem."""

import errno
import fcntl
import os
import shutil
from collections.abc import Callable
from pathlib import Path

from .core import Cancelled, ForgeError

RESERVE = 512 * 1024**2


def require_space(directory: Path, needed: int = 0) -> None:
    free = shutil.disk_usage(directory).free
    if free < needed + RESERVE:
        raise ForgeError(
            f"Insufficient workspace storage at {directory}: need {needed + RESERVE} bytes "
            f"including reserve; available {free}. Choose a disk-backed --root or "
            "REELFORGE_WORKSPACE (avoid /tmp tmpfs), or free space; no existing jobs were deleted."
        )


def snapshot(
    source: Path, destination: Path, max_bytes: int, cancelled: Callable[[], bool] = lambda: False
) -> None:
    """Exclusive copy-on-write snapshot where supported; never hardlink user media."""
    if not source.is_file() or not 0 < source.stat().st_size <= max_bytes:
        raise ForgeError("Source size outside allowed bounds")
    require_space(destination.parent)
    created = False
    try:
        with source.open("rb") as src, destination.open("xb") as dst:
            created = True
            if cancelled():
                raise Cancelled("Job cancelled")
            try:
                fcntl.ioctl(dst.fileno(), 0x40049409, src.fileno())  # Linux FICLONE
                if os.fstat(dst.fileno()).st_size > max_bytes:
                    raise ForgeError("Source grew beyond size limit")
                return
            except OSError as exc:
                if exc.errno not in {errno.EXDEV, errno.EOPNOTSUPP, errno.ENOTTY, errno.EINVAL}:
                    raise
            require_space(destination.parent, os.fstat(src.fileno()).st_size)
            total = 0
            while block := src.read(1024**2):
                if cancelled():
                    raise Cancelled("Job cancelled")
                total += len(block)
                if total > max_bytes:
                    raise ForgeError("Source grew beyond size limit")
                require_space(destination.parent, len(block))
                dst.write(block)
    except BaseException as exc:
        if created:
            destination.unlink(missing_ok=True)
        if isinstance(exc, OSError) and exc.errno in {errno.ENOSPC, errno.EDQUOT}:
            raise ForgeError(
                "Workspace filled during ingestion; choose a disk-backed --root or REELFORGE_WORKSPACE. Partial copy removed; source preserved."
            ) from exc
        raise
