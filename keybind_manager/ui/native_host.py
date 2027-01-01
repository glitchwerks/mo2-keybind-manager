"""Native MO2 scan state and lifecycle, independent of browsing widgets."""

from __future__ import annotations

import copy
import os
import subprocess
import sys
from typing import Callable

from PyQt6.QtCore import QByteArray, Qt, QThread, QTimer, QUrl, pyqtSignal
from PyQt6.QtGui import QDesktopServices, QGuiApplication
from PyQt6.QtWidgets import QDialog, QMessageBox, QPlainTextEdit, QPushButton, QVBoxLayout

from .. import opener, view
from ..build_info import read_build, window_title
from ..model import ScanResult
from ..scanner import Overrides, dump_overrides, load_overrides, reapply, scan, with_override
from ..snapshot import capture
from ..vfs import Vfs
from ..viewer import save_revision
from . import theme
from .filter_panel import VisibilityDialog
from .mod_contexts import ModContextsWindow
from .save_browser import SaveBrowserDialog
from .sidebar import ModList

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
        self.assumes_defaults = self._store.get("assume_defaults", "") == "1"
        self.visibility_dialog: VisibilityDialog | None = None
        self.contexts_window: ModContextsWindow | None = None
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

    def _build_visibility_window(self) -> None:
        """Construct the native visibility editor, independent of the browse tree."""
        self.mods = ModList()
        self.mods.itemChanged.connect(self._mod_visibility_changed)
        self.visibility_dialog = VisibilityDialog(self, self.mods)
        self.context_visibility = self.visibility_dialog.contexts
        self.context_visibility.itemChanged.connect(self._context_visibility_changed)
        self.visibility_dialog.restore_requested.connect(self._restore_visibility)

    def _open_visibility(self) -> None:
        self.visibility_dialog.open()

    def _open_save_browser(self) -> None:
        if self._closing or self._scan_active or self._save_browser or self._saves is None:
            return
        browser = SaveBrowserDialog(self, self._saves, self.selected_save, self._profile)
        self._save_browser = browser
        browser.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        browser.finished.connect(self._save_browser_finished)
        browser.open()

    def _save_browser_finished(self, code: int) -> None:
        browser = self._save_browser
        self._save_browser = None
        if browser is not None and not self._closing and code == QDialog.DialogCode.Accepted:
            self._select_save(browser.selected_path)
            self.rescan()

    def _publish_viewer_snapshot(self) -> None:
        """Publish the last successful scan only after an explicit user action."""
        if self._publish_viewer is None or self._full is None or self._scan_active or self._status:
            return
        if self.selected_save and (
            self._scan_save_revision is None
            or save_revision(self.selected_save) != self._scan_save_revision
        ):
            self._select_save(self.selected_save)
            QMessageBox.warning(self, "Save changed", "Rescan the selected save before publishing.")
            return
        try:
            self._publish_viewer(
                self._full,
                self.selected_save,
                self._hidden,
                self._hidden_mods,
                self._scan_save_revision,
                assume_defaults=self.assumes_defaults,
            )
        except Exception as exc:  # noqa: BLE001 - organizer or output failure
            if self.selected_save and save_revision(self.selected_save) != self._scan_save_revision:
                self._select_save(self.selected_save)
            QMessageBox.warning(self, "Cannot publish viewer snapshot", str(exc))
            return
        mode = "Selected save" if self.selected_save else "Profile-only"
        QMessageBox.information(
            self,
            "Viewer snapshot published",
            f"{mode} snapshot published. Refresh the viewer to read it or relaunch to rescan.",
        )

    def _open_viewer_key(self):
        from ..viewer_key import load
        from .viewer_key import ViewerKeyDialog

        try:
            settings = load(*self._viewer_settings)
        except (ValueError, OSError) as exc:
            QMessageBox.warning(self, "Cannot read Magelight settings", str(exc))
            return
        notes = [c.picker_note for c in self._full.cant_read if c.picker_note]
        ViewerKeyDialog(self, settings, self._full.binds, " ".join(notes)).open()

    def _build_contexts_window(self) -> None:
        """The hidden Mod contexts window, with the group and filter the store remembers."""
        group = self._store.get("contexts_group", "None")
        only = self._store.get("contexts_overridden_only", "") == "1"
        w = ModContextsWindow(self, group if group in view.MOD_GROUPINGS else "None", only)
        # A dropdown's signal makes a rebuild that destroys that dropdown, so apply it after
        # the signal returns.
        w.mod_chosen.connect(
            lambda mod, context: QTimer.singleShot(
                0, lambda: self.set_mod_override(mod, context or None)
            )
        )
        w.key_chosen.connect(
            lambda key, context: QTimer.singleShot(
                0, lambda: self.set_bind_override(key, context or None)
            )
        )
        w.clear_confirmed.connect(self.clear_overrides)
        self.contexts_window = w

    def open_contexts(self) -> None:
        """Show the Mod contexts window, up to date and scrolled to the top."""
        w = self.contexts_window
        self._update_contexts_window()
        w.scroll_to_top()
        w.show()
        w.raise_()
        w.activateWindow()

    def _update_contexts_window(self) -> None:
        if self._full is not None:
            self.contexts_window.set_binds(
                self._full.binds, self._overrides, view.context_choices(self._full.binds)
            )

    def set_bind_override(self, stable_key: str, context: str | None) -> None:
        """Set one bind's context, or clear it with None."""
        self._set_overrides(with_override(self._overrides, "binds", stable_key, context))

    def set_mod_override(self, mod: str, context: str | None) -> None:
        """Set a whole mod's context, or clear it with None."""
        self._set_overrides(with_override(self._overrides, "mods", mod, context))

    def clear_overrides(self) -> None:
        """Remove every override, stale ones included."""
        self._set_overrides({"binds": {}, "mods": {}})

    def _set_overrides(self, overrides: Overrides) -> None:
        """Keep the overrides and show the scan again with them applied; no rescan."""
        self._overrides = overrides
        # MO2 can launch the game while this modeless window is still open.
        self._store.set("context_overrides", dump_overrides(overrides))
        if self._full is not None:
            self._full = reapply(self._full, overrides)
            self._apply_contexts()

    def _context_visibility_changed(self, item) -> None:
        hidden = set(self._hidden)
        if item.checkState() == Qt.CheckState.Checked:
            hidden.discard(item.text())
        else:
            hidden.add(item.text())
        self.set_hidden(hidden)

    def _restore_visibility(self) -> None:
        self._hidden_mods.clear()
        self._store.set("excluded_mods", "")
        self.set_hidden(())

    def _mod_visibility_changed(self, item) -> None:
        if item.checkState() == Qt.CheckState.Checked:
            self._hidden_mods.discard(item.text())
        else:
            self._hidden_mods.add(item.text())
        self._store.set("excluded_mods", "\n".join(sorted(self._hidden_mods)))
        self._apply_contexts()

    def set_hidden(self, hidden) -> None:
        """Hide exactly these contexts (others shown)."""
        self._hidden = set(hidden)
        self._store.set("hidden_contexts", "\n".join(sorted(self._hidden)))
        self._apply_contexts()

    def _assumed_defaults_changed(self, checked: bool) -> None:
        """Keep launch-time publication aligned with the current analysis choice."""
        self.assumes_defaults = checked
        self._store.set("assume_defaults", "1" if checked else "")
        self._apply_contexts()

    def _open(self, b) -> None:
        """Open the bind's real file at its line: VS Code, the user's editor, or the OS app."""
        if b is None or not b.source.can_open:
            return
        path = b.source.real_path
        if not os.path.isfile(path):
            self._show_source_notice("This file is gone since the scan. Rescan to refresh.")
            return
        line = b.source.line
        done = self._open_at(path, line, self._editor_command)
        if done.ok:
            self._show_source_notice(
                f"Opened in {done.editor}" + (f" at line {line}." if line else ".")
            )
            return
        QDesktopServices.openUrl(QUrl.fromLocalFile(path))
        why = f"{done.editor} could not start ({done.error})" if done.error else "VS Code not found"
        where = f"; look for {b.source.setting} on line {line}" if line else ""
        self._show_source_notice(f"{why}. Opened in the default app{where}.")

    def _show_source_folder(self, source) -> None:
        path = os.path.normpath(source.real_path)
        if sys.platform == "win32" and os.path.exists(path):
            subprocess.Popen(["explorer", "/select,", path])  # noqa: S603,S607
        else:
            QDesktopServices.openUrl(QUrl.fromLocalFile(os.path.dirname(path)))

    def _copy_source_path(self, source) -> None:
        QGuiApplication.clipboard().setText(source.real_path)

    def _show_details(self) -> None:
        """Known limits and every mod skipped or not read, in a scrollable window."""
        box = QDialog(self)
        box.setObjectName("detailsBox")
        box.setWindowTitle("Known limits")
        box.resize(640, 480)
        lay = QVBoxLayout(box)
        text = QPlainTextEdit(view.footer_details(self._full or ScanResult([], [], {})))
        text.setReadOnly(True)
        lay.addWidget(text, 1)
        close = QPushButton("Close")
        close.clicked.connect(box.accept)
        lay.addWidget(close, 0, Qt.AlignmentFlag.AlignRight)
        self.details_box = box
        box.open()

    def _show_warnings(self) -> None:
        if not self._full or not self._full.warnings:
            return
        box = QMessageBox(self)
        box.setWindowTitle("Scan warnings")
        n = len(self._full.warnings)
        box.setText(
            f"{n} file{'s' * (n != 1)} or setting{'s' * (n != 1)} could not be read "
            "as expected. Their other binds are still listed."
        )
        box.setDetailedText("\n".join(self._full.warnings))
        box.exec()

    def _store_names(self, key: str) -> list[str]:
        """Names saved under ``key``: a space-joined string, or a list a settings store kept."""
        value = self._store.get(key, "") or ""
        return value.split() if isinstance(value, str) else [str(v) for v in value]

    def _apply_contexts(self) -> None:
        if self._full is None:
            return
        result = view.visible(
            self._full,
            self._hidden,
            self._hidden_mods,
            assume_defaults=self.assumes_defaults,
        )
        self.result = result
        self._by_id = {b.id: b for b in result.binds}
        if self.visibility_dialog is not None:
            self.visibility_dialog.set_visibility(
                {b.context for b in self._full.binds},
                self._hidden,
                {b.mod for b in self._full.binds},
                self._hidden_mods,
            )
        if self.contexts_window is not None:
            self._update_contexts_window()

    def _restore(self) -> None:
        geometry = self._store.get("geometry", "")
        if geometry:
            self.restoreGeometry(QByteArray.fromHex(geometry.encode("ascii")))
        self._restore_browse_preferences()
        self._hidden = {
            c for c in str(self._store.get("hidden_contexts", "") or "").split("\n") if c
        }
        # Keep the 1.5.0 storage key so existing exclusions become hidden mods.
        self._hidden_mods = set(str(self._store.get("excluded_mods", "") or "").splitlines())
        self._overrides = load_overrides(self._store.get("context_overrides"))

    def _show_source_notice(self, message: str) -> None:
        """Present the source-action outcome, if the presentation has a notice area."""

    def _restore_browse_preferences(self) -> None:
        """Restore presentation-specific preferences between geometry and analysis state."""

    def _save_browse_preferences(self) -> None:
        """Persist presentation-specific browsing choices."""

    def _save(self) -> None:
        self._store.set("assume_defaults", "1" if self.assumes_defaults else "")
        self._store.set("geometry", bytes(self.saveGeometry().toHex()).decode("ascii"))
        self._save_browse_preferences()
        self._store.set("hidden_contexts", "\n".join(sorted(self._hidden)))
        self._store.set("context_overrides", dump_overrides(self._overrides))
        if self.contexts_window is not None:
            self._store.set("contexts_group", self.contexts_window.grouping.value())
            self._store.set(
                "contexts_overridden_only",
                "1" if self.contexts_window.overridden_only.isChecked() else "",
            )

    def _close_host_ui(self) -> None:
        """Close native and presentation-specific secondary windows before releasing the worker."""
        if self.contexts_window is not None:
            self.contexts_window.hide()
        self._close_browse_ui()
        if self.visibility_dialog is not None:
            self.visibility_dialog.reject()

    def _close_browse_ui(self) -> None:
        """Close secondary browsing windows, if the presentation has any."""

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


_SHOWN: dict[str, object] = {}  # "dialog": the open native host dialog, "key": its profile


def show_once(key: object, make: Callable[[], NativeHostDialog]) -> NativeHostDialog:
    """Show the dialog modeless, so MO2 stays usable while it is open.

    Opening it again brings the open one to the front; for another profile
    the old one closes and a new one scans that profile.
    """
    dialog = _SHOWN.get("dialog")
    if dialog is not None and _SHOWN.get("key") == key:
        dialog.showNormal() if dialog.isMinimized() else dialog.show()
        dialog.raise_()
        dialog.activateWindow()
        return dialog
    if dialog is not None:
        dialog.reject()
    dialog = make()
    dialog.setModal(False)
    _SHOWN.update(dialog=dialog, key=key)

    def closed(_code, d=dialog):
        if _SHOWN.get("dialog") is d:
            _SHOWN.clear()
        d.deleteLater()

    dialog.finished.connect(closed)
    dialog.show()
    return dialog
