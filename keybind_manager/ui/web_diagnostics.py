"""Bounded local renderer diagnostics independent of MO2's logging bridge."""

from __future__ import annotations

import json
import os
import traceback
from datetime import UTC, datetime
from pathlib import Path
from threading import Lock

_MAX_LOG_BYTES = 256 * 1024
_MAX_TRACEBACK_CHARS = 8192
_log_path: Path | None = None
_lock = Lock()


def configure(application_path: str) -> None:
    """Select the current MO2 installation's log directory, never the Python host's."""
    global _log_path
    with _lock:
        _log_path = None
        executable = Path(application_path)
        if executable.is_absolute() and executable.name.casefold() == "modorganizer.exe":
            _log_path = executable.parent / "logs" / "keybind-manager-webview.log"


def configure_for_application() -> None:
    """Best-effort initialization; unavailable diagnostics must not affect MO2."""
    try:
        from PyQt6.QtCore import QCoreApplication

        if QCoreApplication.instance() is not None:
            configure(QCoreApplication.applicationFilePath())
    except Exception:  # noqa: BLE001 - diagnostics must never prevent fallback
        pass


def record(event: str, **fields: str | int | bool | None) -> None:
    """Append one local JSON record with an event and caller-supplied lifecycle metadata."""
    try:
        with _lock:
            path = _log_path
            if path is None:
                return
            line = (
                json.dumps(
                    {
                        "time": datetime.now(UTC).isoformat(),
                        "process_id": os.getpid(),
                        "event": event,
                        **fields,
                    },
                    ensure_ascii=True,
                )
                + "\n"
            ).encode("utf-8")
            if len(line) > _MAX_LOG_BYTES:
                return
            path.parent.mkdir(parents=True, exist_ok=True)
            if path.exists() and path.stat().st_size + len(line) > _MAX_LOG_BYTES:
                path.replace(path.with_name(path.name + ".1"))
            # Closing each record flushes Python's buffer before a possible renderer crash.
            with path.open("ab") as stream:
                stream.write(line)
    except Exception:  # noqa: BLE001 - disk failure must not enter a Qt callback
        pass


def record_exception(event: str, exc: BaseException, **fields: str | int | bool | None) -> None:
    """Preserve an exception and its chained traceback locally without capturing locals."""
    try:
        detail = "".join(traceback.format_exception(type(exc), exc, exc.__traceback__))
        record(event, traceback=detail[-_MAX_TRACEBACK_CHARS:], **fields)
    except Exception:  # noqa: BLE001 - formatting an unusual exception must remain safe
        pass
