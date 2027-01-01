"""Native MO2 scan state and lifecycle, independent of browsing widgets."""

from __future__ import annotations

import copy
import os
from typing import Callable

from PyQt6.QtCore import QThread, pyqtSignal
from PyQt6.QtGui import QGuiApplication
from PyQt6.QtWidgets import QDialog, QMessageBox

from .. import opener
from ..build_info import read_build, window_title
from ..model import ScanResult
from ..scanner import Overrides, reapply, scan
from ..snapshot import capture
from ..vfs import Vfs
from ..viewer import save_revision
from . import theme
from .save_browser import SaveBrowserDialog

# Workers still running when their dialog closed: kept alive until they finish,
# so closing never blocks MO2 and a running QThread is never destroyed.
_ORPHANS: set["ScanWorker"] = set()


class ScanWorker(QThread):
    """Runs the Qt-free scan over a snapshot; never touches MO2."""

    done = pyqtSignal(object)
    failed = pyqtSignal(str)

    def __init__(
        self, snap, overrides: Overrides, parent=None, *, save_path: str = "", profile: str = ""
    ):
        super().__init__(parent)
        self._snap = snap
        self._overrides = overrides
        self._save_path = save_path
        self._profile = profile

    def run(self):
        try:
            result = scan(self._snap, save_path=self._save_path, profile=self._profile)
            self.done.emit(reapply(result, self._overrides))
        except Exception as exc:  # noqa: BLE001 - shown in the dialog, not raised into Qt
            self.failed.emit(f"{type(exc).__name__}: {exc}")


class Store:
    """Where the dialog keeps geometry and choices; MO2 passes organizer.persistent."""

    def get(self, key: str, default=None):
        return default

    def set(self, key: str, value) -> None:
        pass


class NativeHostDialog(QDialog):
    """Modeless native host with scan lifecycle hooks for its presentation."""

    def __init__(
        self,
        vfs_source: Callable[[], Vfs],
        profile: str,
        store: Store | None = None,
        parent=None,
        editor_command: str = "",
        open_at=opener.open_at,
        version: str | None = None,
        viewer_settings=None,
        saves: Callable[[], list[str]] | None = None,
        publish_viewer=None,
        viewer_selection_changed=None,
    ):
        super().__init__(parent)
        self._editor_command = editor_command
        self._viewer_settings = viewer_settings
        self._publish_viewer = publish_viewer
        self._viewer_selection_changed = viewer_selection_changed
        self._open_at = open_at
        theme.load_fonts()
        self.setObjectName("KeybindDialog")
        self.setWindowTitle(window_title(version, read_build()))
        self.setStyleSheet(theme.stylesheet())
        self.setFont(theme.font(theme.BODY, theme.FS_SM))
        self.resize(1280, 860)
        self._vfs_source = vfs_source
        self._profile = profile
        self._saves = saves
        self.selected_save = ""
        self._scan_save_revision = None
        self._save_browser: SaveBrowserDialog | None = None
        self._save_warning = ""
        self._store = store or Store()
        self.result: ScanResult | None = None  # visible contexts and mods
        self._full: ScanResult | None = None  # the whole scan
        self._hidden: set[str] = set()  # contexts the user hid
        self._hidden_mods: set[str] = set()
        self._overrides: Overrides = {"binds": {}, "mods": {}}
        self._by_id = {}
        self._worker: ScanWorker | None = None
        self._scan_active = False  # includes UI-thread capture before the worker starts
        self._closing = False
        self._status = ""

    def _refresh_saves(self) -> str:
        """Preserve selection by path when saves change order on disk."""
        self._save_warning = ""
        try:
            paths = self._saves() if self._saves else []
        except OSError:
            paths = []
            self._save_warning = "Unable to list saves for this profile."
        if self.selected_save and self.selected_save not in paths:
            if not self._save_warning:
                self._save_warning = (
                    f"{os.path.basename(self.selected_save)} is no longer in this profile."
                )
            self._select_save("")
        return self.selected_save

    def _select_save(self, path: str) -> None:
        """Change the transient selection and invalidate a different published save."""
        self.selected_save = path
        self._scan_save_revision = None
        if self._viewer_selection_changed is not None:
            try:
                self._viewer_selection_changed(path)
            except Exception as exc:  # noqa: BLE001 - organizer or output failure
                QMessageBox.warning(self, "Cannot invalidate viewer snapshot", str(exc))

    def rescan(self) -> None:
        if self._closing or self._scan_active or self._save_browser is not None:
            return
        self._scan_active = True
        self._prepare_scan_controls()
        self._show_message("Scanning…")
        QGuiApplication.processEvents()
        if self._closing:
            return
        try:
            path = self._refresh_saves()
            revision = save_revision(path) if path and self._publish_viewer else None
            if (
                path
                and self._scan_save_revision is not None
                and self._scan_save_revision != revision
            ):
                self._select_save(path)
            self._scan_save_revision = revision
            snap = capture(self._vfs_source(), include_save_sources=bool(path))
        except Exception as exc:  # noqa: BLE001 - an organizer failure must not close MO2
            self._failed(f"{type(exc).__name__}: {exc}")
            self._enable_scan_controls()
            return
        if self._closing:
            return
        self._worker = ScanWorker(
            snap, copy.deepcopy(self._overrides), save_path=path, profile=self._profile
        )
        self._worker.done.connect(self._scanned)
        self._worker.failed.connect(self._failed)
        self._worker.finished.connect(self._enable_scan_controls)
        self._worker.start()

    def _prepare_scan_controls(self) -> None:
        """Disable presentation controls before starting the scan."""

    def _enable_scan_controls(self) -> None:
        """Allow another scan only once the worker exits or capture fails."""
        self._scan_active = False

    def _scanned(self, result: ScanResult) -> None:
        if self._save_warning:
            result.warnings.append(self._save_warning)
        self._status = ""
        self._set_stale(False)
        # The worker saw the overrides as of scan start; keep any made since.
        self._full = reapply(result, self._overrides)

    def _failed(self, message: str) -> None:
        self._show_message(f"The scan failed: {message}")

    def _set_stale(self, stale: bool) -> None:
        """Mark a previous result in the presentation, if one is displayed."""

    def _show_message(self, text: str) -> None:
        self._status = text

    def _save(self) -> None:
        """Persist the presentation's choices before closing, if applicable."""

    def _close_host_ui(self) -> None:
        """Close secondary presentation windows before releasing the worker."""

    def done(self, code: int) -> None:
        self._closing = True
        if self._save_browser is not None:
            self._save_browser.reject()
        self._save()
        self._close_host_ui()
        worker = self._worker
        if worker is not None and worker.isRunning():
            worker.done.disconnect()
            worker.failed.disconnect()
            worker.finished.disconnect(self._enable_scan_controls)
            worker.finished.connect(lambda: _ORPHANS.discard(worker))
            # Prune too, in case one finished before its cleanup was connected.
            _ORPHANS.difference_update([w for w in _ORPHANS if w.isFinished()])
            if not worker.isFinished():
                _ORPHANS.add(worker)
        super().done(code)
