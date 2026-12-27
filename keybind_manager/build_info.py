"""Build stamp lookup and window title (no mobase import)."""

from __future__ import annotations

import os

TITLE = "Keybind Manager"


def read_build(package_dir: str | None = None) -> str | None:
    """Return the id in <package_dir>/BUILD, or None if absent or unreadable.

    The file is written by tools/deploy.py; release zips do not have one.
    """
    if package_dir is None:
        package_dir = os.path.dirname(os.path.abspath(__file__))
    try:
        with open(os.path.join(package_dir, "BUILD"), encoding="utf-8") as f:
            return f.read().strip() or None
    except (OSError, UnicodeDecodeError):
        return None


def window_title(version: str | None, build: str | None) -> str:
    """Compose "Keybind Manager [version] [· build]"."""
    title = f"{TITLE} {version}" if version else TITLE
    return f"{title} · {build}" if build else title
