"""Mod behavior after parsing. Handlers receive immutable rows and return a replacement set."""

from __future__ import annotations

from ..vfs import read_error
from . import extended_hotkeys

HANDLERS = (extended_hotkeys,)


def active(vfs, warnings):
    """Detect by winning file, independent of the name of its MO2 mod folder."""
    enabled = []
    for handler in HANDLERS:
        try:
            copies = vfs.origins(handler.DLL)
            if copies:
                enabled.append((handler, copies[0].origin))
        except Exception as exc:
            warnings.append(f"{handler.NAME}: detection failed ({read_error(exc)})")
    return enabled


def apply(enabled, binds, warnings, cant_read, save_path, profile):
    """Commit each handler's result only after the whole transformation succeeds."""
    for handler, owner in enabled:
        try:
            result = handler.apply(tuple(binds), owner, save_path, profile)
        except Exception as exc:
            warnings.append(f"{handler.NAME}: failed ({type(exc).__name__}: {read_error(exc)})")
            continue
        binds = result.binds
        warnings.extend(result.warnings)
        cant_read.extend(result.cant_read)
    return binds
