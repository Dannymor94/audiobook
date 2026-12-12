"""Durable directory-entry synchronization on supported POSIX filesystems."""
import os
from pathlib import Path


def sync_directory(path: Path) -> None:
    """Persist directory entries on POSIX; Windows has no equivalent here."""
    if os.name == "posix":
        fd = os.open(path, os.O_RDONLY | getattr(os, "O_DIRECTORY", 0))
        try:
            os.fsync(fd)
        finally:
            os.close(fd)


