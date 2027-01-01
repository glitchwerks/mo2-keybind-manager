"""MO2 desktop host for the shared browsing application and native pickers."""

from __future__ import annotations

import copy
import json
import logging
import os
from dataclasses import replace
from secrets import token_urlsafe

from PyQt6.QtCore import Qt, QTimer
from PyQt6.QtWidgets import (
    QDialog,
    QInputDialog,
    QLabel,
    QPushButton,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from .. import projection, view
from ..projection_host import HostProjection, HostRequestError, HostStamp
from ..viewer import save_revision
from . import web_diagnostics
from .native_host import NativeHostDialog

LOG = logging.getLogger(__name__)
_ROW_OPERATIONS = ("inspect", "openSource", "copyPath", "showFolder", "setContext")
_SOURCE_OPERATIONS = ("openSource", "copyPath", "showFolder")
_FACETS = {
    "devices": "device",
    "keys": "key_filter",
    "keyGroups": "key_groups",
    "sources": "source_filters",
    "setIns": "set_in_filters",
    "modifiers": "modifiers",
}
_SORTS = ("key", "mod", "action", "context", "source", "setIn")
_GROUPINGS = ("Key", "Mod", "Action", "Context", "Source", "Set in", "None")
_STAMP_FIELDS = {"session", "profile", "saveRevision", "generation"}
_REQUEST_FIELDS = _STAMP_FIELDS | {"operation", "requestId"}


def _valid_columns(columns: object) -> bool:
    return (
        isinstance(columns, list)
        and len(columns) == len(_SORTS)
        and all(isinstance(column, str) for column in columns)
        and set(columns) == set(_SORTS)
    )


def _valid_inspector_width(width: object) -> bool:
    return type(width) in (int, float) and 120 <= width <= 4096


def _validate_preferences(value: object) -> dict:
    """Accept only the bounded read-only browse state exposed by the shared UI."""
    required = {"grouping", "sort", "descending", "facets"}
    if (
        not isinstance(value, dict)
        or not required <= value.keys()
        or not value.keys() <= required | {"columns", "inspectorWidth"}
    ):
        raise HostRequestError("Invalid browsing preferences")
    if (
        value["grouping"] not in _GROUPINGS
        or value["sort"] not in _SORTS
        or type(value["descending"]) is not bool
    ):
        raise HostRequestError("Invalid browsing preferences")
    if "columns" in value and not _valid_columns(value["columns"]):
        raise HostRequestError("Invalid browsing columns")
    if "inspectorWidth" in value and not _valid_inspector_width(value["inspectorWidth"]):
        raise HostRequestError("Invalid inspector width")
    facets = value["facets"]
    if not isinstance(facets, dict) or set(facets) != set(_FACETS):
        raise HostRequestError("Invalid browsing facets")
    for labels in facets.values():
        if (
            not isinstance(labels, list)
            or len(labels) > 512
            or any(not isinstance(label, str) or len(label) > 512 for label in labels)
        ):
            raise HostRequestError("Invalid browsing facet values")
    return copy.deepcopy(value)


class SharedKeybindDialog(NativeHostDialog):
    """One modeless MO2 dialog with an isolated local WebEngine presentation."""

    def __init__(self, *args, runtime, current_profile, web_host_factory=None, **kwargs):
        self._current_profile = current_profile
        self._session = token_urlsafe(24)
        self._generation = 0
        self._bridge: HostProjection | None = None
        self._snapshot: dict | None = None
        self._pending: str | None = None
        self._dispatching = False
        self._request_ids: set[str] = set()
        self._web_unavailable = False
        self.web = None
        self._runtime = runtime
        self._renderer_failure = ""
        super().__init__(*args, **kwargs)
        try:
            layout = QVBoxLayout(self)
            layout.setContentsMargins(0, 0, 0, 0)
            self._pages = QStackedWidget()
            layout.addWidget(self._pages)
            self._build_recovery_page()
            self._build_visibility_window()
            self._build_contexts_window()
            self._restore()
            source = self._vfs_source

            def guarded_vfs_source():
                if not self._profile_matches():
                    raise HostRequestError("Profile changed. Reopen Keybind Manager.")
                return source()

            self._vfs_source = guarded_vfs_source
            self._stamp = HostStamp(self._session, self._profile, "", 0)
            self._preferences = self._load_preferences()
            if web_host_factory is None:
                from .web_host import WebHost

                web_host_factory = WebHost
            self._web_host_factory = web_host_factory
            self._create_web()
            self._profile_timer = QTimer(self)
            self._profile_timer.setInterval(500)
            self._profile_timer.timeout.connect(self._check_profile)
            self._profile_timer.start()
            QTimer.singleShot(0, self.rescan)
        except Exception:
            # show_once has not received this parented dialog, so it cannot dispose of it.
            # Avoid done()/reject(): the shared setup is incomplete and must not save choices.
            self._closing = True
            try:
                if self.web is not None:
                    self.web.shutdown()
            except Exception as exc:  # noqa: BLE001 - preserve the original construction error
                web_diagnostics.record_exception("dialog.incomplete_cleanup_failed", exc)
            finally:
                self.deleteLater()
            raise

    def _build_recovery_page(self) -> None:
        """The minimal native page is shown only when the renderer is unavailable."""
        self._recovery_page = QWidget()
        layout = QVBoxLayout(self._recovery_page)
        layout.addStretch(1)
        self.recovery_status = QLabel()
        self.recovery_status.setTextFormat(Qt.TextFormat.PlainText)
        self.recovery_status.setWordWrap(True)
        self.recovery_status.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(self.recovery_status)
        self.retry_btn = QPushButton("Retry shared viewer")
        self.retry_btn.setAutoDefault(False)
        self.retry_btn.clicked.connect(self._retry_renderer)
        layout.addWidget(self.retry_btn, 0, Qt.AlignmentFlag.AlignHCenter)
        layout.addStretch(1)
        self.close_btn = QPushButton("Close")
        self.close_btn.setAutoDefault(False)
        self.close_btn.clicked.connect(self.reject)
        layout.addWidget(self.close_btn, 0, Qt.AlignmentFlag.AlignRight)
        self._pages.addWidget(self._recovery_page)

    def _create_web(self) -> None:
        """Bind a fresh renderer to this session, isolating partial construction."""
        session = self._session

        def dispatch(request):
            if session != self._session:
                raise HostRequestError("Desktop projection identity changed")
            return self._dispatch(request)

        staging = QWidget(self)
        web = None
        try:
            web = self._web_host_factory(self._runtime, dispatch, staging)
            self.web = web
            web.failed.connect(self._web_failed)
            self._pages.addWidget(web)
            self._pages.setCurrentWidget(web)
        except Exception:
            self.web = None
            if web is not None:
                try:
                    web.shutdown()
                    if self._pages.indexOf(web) >= 0:
                        self._pages.removeWidget(web)
                        web.deleteLater()
                except Exception as exc:  # noqa: BLE001 - preserve original setup error
                    web_diagnostics.record_exception(
                        "dialog.incomplete_renderer_cleanup_failed", exc
                    )
            raise
        finally:
            staging.deleteLater()

    def _profile_matches(self) -> bool:
        try:
            return self._current_profile() == self._profile
        except Exception:  # noqa: BLE001 - organizer may be shutting down
            return False

    def _check_profile(self) -> None:
        if not self._closing and not self._profile_matches():
            self.reject()

    def _invalidate(self) -> None:
        if self._bridge is not None:
            self._bridge.close()
            self._bridge = None

    def _load_preferences(self) -> dict:
        """Migrate durable v1.8 browse choices with an idempotent shared preference record."""
        saved = self._store.get("shared_browse_preferences", None)
        try:
            record = json.loads(saved) if isinstance(saved, str) else saved
            if isinstance(record, dict):
                # Recover each optional stored layout field independently.
                # Untrusted host requests still require the full strict validation.
                record = record.copy()
                if "columns" in record and not _valid_columns(record["columns"]):
                    del record["columns"]
                if "inspectorWidth" in record and not _valid_inspector_width(
                    record["inspectorWidth"]
                ):
                    del record["inspectorWidth"]
            prefs = _validate_preferences(record)
        except (HostRequestError, ValueError):
            prefs = {"sort": "key", "descending": False}
        prefs.setdefault("columns", list(_SORTS))
        # Read the durable keys used by v1.8, including changes after a rollback.
        grouping = self._store.get("group_by", "Key")
        modifiers = {name.casefold() for name in self._store_names("modifiers")}
        prefs.update(
            grouping=grouping if grouping in _GROUPINGS else "Key",
            facets={
                "devices": sorted(set(self._store_names("device")) & set(view.DEVICES)),
                "keys": sorted(set(self._store.get("key_filter", None) or ())),
                "keyGroups": sorted(set(self._store.get("key_groups", None) or ())),
                "sources": sorted(set(self._store.get("source_filters", None) or ())),
                "setIns": sorted(set(self._store.get("set_in_filters", None) or ())),
                "modifiers": [
                    name for name in view.MODIFIER_CHOICES if name.casefold() in modifiers
                ],
            },
        )
        return prefs

    def _store_preferences(self) -> None:
        # Mirror the legacy keys so a rollback to v1.8 retains these choices.
        prefs = self._preferences
        self._store.set("shared_browse_preferences", json.dumps(prefs, ensure_ascii=False))
        self._store.set("group_by", prefs["grouping"])
        for name, legacy in _FACETS.items():
            values = prefs["facets"][name]
            self._store.set(
                legacy, " ".join(values) if name in ("modifiers", "devices") else values
            )

    def _save_browse_preferences(self) -> None:
        self._store_preferences()

    def _capabilities(self) -> dict[str, bool]:
        usable = self._bridge is not None and not self._scan_active and not self._status
        return {
            "rescan": not self._scan_active,
            "close": True,
            "saveBrowsePreferences": True,
            "selectSave": self._saves is not None and not self._scan_active,
            "clearSave": self._saves is not None
            and bool(self.selected_save)
            and not self._scan_active,
            "setAssumedDefaults": usable,
            "setVisibility": usable,
            "contextRules": usable,
            "scanWarnings": usable,
            "coverageDetails": usable,
            "inspect": usable,
            "openSource": usable,
            "copyPath": usable,
            "showFolder": usable,
            "setContext": usable,
            "publish": usable and self._publish_viewer is not None,
            "viewerShortcut": usable and self._viewer_settings is not None,
        }

    def _envelope(self) -> dict:
        return {
            "snapshot": self._snapshot if self._bridge is not None else None,
            "stamp": self._stamp.wire(),
            "handles": self._bridge.handles() if self._bridge is not None else {},
            "capabilities": self._capabilities(),
            "preferences": copy.deepcopy(self._preferences),
            "notice": self._status,
            "error": bool(self._status and not self._scan_active),
        }

    def _new_snapshot(self) -> dict:
        """Bind the visible rows and the portable projection to a new scan generation."""
        self._invalidate()
        generation = self._generation + 1
        stamp = HostStamp(self._session, self._profile, self._scan_save_revision or "", generation)
        snapshot = projection.payload(
            self._full,
            self._profile,
            generation,
            hidden=self._hidden,
            hidden_mods=self._hidden_mods,
            assume_defaults=self.assumes_defaults,
            save=self.selected_save,
        )
        bridge = HostProjection(stamp, self.result)
        self._bridge = bridge
        self._generation = generation
        self._stamp = stamp
        self._snapshot = snapshot
        return self._envelope()

    def _try_snapshot(self) -> dict:
        try:
            return self._new_snapshot()
        except Exception as exc:  # noqa: BLE001 - a bad projection must not crash MO2
            web_diagnostics.record_exception("dialog.projection_failed", exc)
            LOG.exception("Shared desktop projection failed")
            self._invalidate()
            self._failed("Could not prepare the shared viewer. Rescan to retry.")
            return self._envelope()

    def _apply_contexts(self) -> None:
        # Native context/visibility dialogs may update the analysis without a scan.
        super()._apply_contexts()
        if (
            self.web is not None
            and self.result is not None
            and not self._scan_active
            and not self._web_unavailable
            and not self._closing
            and not self._status
            and self._profile_matches()
        ):
            envelope = self._try_snapshot()
            if not self._dispatching:
                self.web.publish(envelope)

    def _set_overrides(self, overrides) -> None:
        if not self._analysis_current():
            return
        super()._set_overrides(overrides)

    def set_hidden(self, hidden) -> None:
        if not self._analysis_current():
            return
        super().set_hidden(hidden)

    def _mod_visibility_changed(self, item) -> None:
        if self._analysis_current():
            super()._mod_visibility_changed(item)

    def _restore_visibility(self) -> None:
        if self._analysis_current():
            super()._restore_visibility()

    def _analysis_current(self) -> bool:
        """Revalidate native callbacks that were opened against last scan."""
        if (
            self._closing
            or self._scan_active
            or self._web_unavailable
            or not self._profile_matches()
        ):
            return False
        return self._bridge is not None and self._save_current()

    def _save_current(self) -> bool:
        if not self.selected_save or (
            self._scan_save_revision is not None
            and save_revision(self.selected_save) == self._scan_save_revision
        ):
            return True
        self._invalidate()
        self._failed("Selected save changed. Rescan or clear it.")
        self.web.publish(self._envelope())
        return False

    def rescan(self) -> None:
        if (
            self._closing
            or self._scan_active
            or self._web_unavailable
            or not self._profile_matches()
        ):
            return
        self._invalidate()
        super().rescan()

    def _refresh_saves(self) -> str:
        if not self._profile_matches():
            raise HostRequestError("Profile changed. Reopen Keybind Manager.")
        path = super()._refresh_saves()
        self._captured_save_revision = save_revision(path) if path else None
        return path

    def _scanned(self, result) -> None:
        if self._closing:
            return
        if not self._profile_matches():
            self._failed("Profile changed. Reopen Keybind Manager.")
            return
        if self.selected_save and (
            self._captured_save_revision is None
            or self._captured_save_revision != save_revision(self.selected_save)
        ):
            self._failed("Selected save changed during scan. Rescan or clear it.")
            return
        self._scan_save_revision = self._captured_save_revision
        super()._scanned(result)
        self._apply_contexts()

    def _enable_scan_controls(self) -> None:
        super()._enable_scan_controls()
        if self._closing:
            return
        if self._web_unavailable:
            self._update_recovery_page()
            return
        if self._status or not self._profile_matches():
            self._invalidate()
            env = self._envelope()
            error = self._status or "Profile changed. Reopen Keybind Manager."
            if self._pending is not None:
                self.web.reply(self._pending, error=error)
                self._pending = None
            self.web.publish(env)
            return
        env = self._try_snapshot()
        if self._pending is not None:
            if self._status:
                self.web.reply(self._pending, error=self._status)
                self.web.publish(env)
            else:
                self.web.reply(self._pending, result=env)
            self._pending = None
        else:
            self.web.publish(env)

    def _save_browser_finished(self, code: int) -> None:
        browser = self._save_browser
        self._save_browser = None
        if self._closing or self._web_unavailable or self._pending is None:
            return
        if not self._profile_matches():
            self.web.reply(self._pending, error="Profile changed. Reopen Keybind Manager.")
        elif browser is not None and code == QDialog.DialogCode.Accepted:
            self._select_save(browser.selected_path)
            self.rescan()
            return
        else:
            self.web.reply(self._pending, result={})
        self._pending = None

    def _web_failed(self, message: str) -> None:
        """Retire the failed renderer; a new one can be requested after the scan exits."""
        if self._closing or self._web_unavailable:
            return
        self._web_unavailable = True
        web_diagnostics.record("dialog.fallback", reason=message)
        self._invalidate()
        self._pending = None
        self._renderer_failure = message
        if self._save_browser is not None:
            self._save_browser.reject()
        self._close_host_ui()
        self._pages.setCurrentWidget(self._recovery_page)
        old = self.web
        self.web = None
        if old is not None:
            old.failed.disconnect(self._web_failed)
            old.shutdown()
            # Failed WebHosts detach themselves and are retained until process exit.
            # Only a still-attached, safely stopped host can be deleted here.
            if self._pages.indexOf(old) >= 0:
                self._pages.removeWidget(old)
                old.deleteLater()
        self._update_recovery_page()

    def _update_recovery_page(self) -> None:
        detail = f"Shared viewer unavailable: {self._renderer_failure}"
        if self._scan_active:
            detail += "\nWaiting for the current scan to finish."
        elif self._status:
            detail += f"\n{self._status}"
        self.recovery_status.setText(detail)
        self.retry_btn.setEnabled(not self._scan_active and not self._closing)

    def _retry_renderer(self) -> None:
        if self._closing or self._scan_active or not self._web_unavailable:
            return
        if not self._profile_matches():
            self.reject()
            return
        self.retry_btn.setEnabled(False)
        self._session = token_urlsafe(24)
        self._generation = 0
        self._stamp = HostStamp(self._session, self._profile, "", 0)
        self._snapshot = None
        self._request_ids.clear()
        try:
            self._web_unavailable = False
            self._create_web()
        except Exception as exc:  # noqa: BLE001 - keep native recovery available
            self._web_unavailable = True
            self._renderer_failure = str(exc)
            web_diagnostics.record_exception("dialog.renderer_retry_failed", exc)
            self._update_recovery_page()
            return
        self.rescan()

    def _validate_request(self, request: dict) -> tuple[str, str]:
        if self._closing or self._web_unavailable or not self._profile_matches():
            raise HostRequestError("Profile changed. Reopen Keybind Manager.")
        operation = request.get("operation")
        request_id = request.get("requestId")
        if (
            not isinstance(operation, str)
            or not isinstance(request_id, str)
            or not request_id.strip()
            or len(request_id) > 128
            or request_id in self._request_ids
        ):
            raise HostRequestError("Invalid desktop request")
        fields = {"operation", "requestId"} if operation == "bootstrap" else _REQUEST_FIELDS.copy()
        if operation in _ROW_OPERATIONS:
            fields.add("rowHandle")
        if operation in _SOURCE_OPERATIONS:
            fields.add("sourceHandle")
        if operation == "setAssumedDefaults":
            fields.add("assumeDefaults")
        if operation == "saveBrowsePreferences":
            fields.add("preferences")
        if request.keys() != fields:
            raise HostRequestError("Invalid desktop request fields")
        if operation != "bootstrap":
            for key, value in self._stamp.wire().items():
                if type(request[key]) is not type(value) or request[key] != value:
                    raise HostRequestError("Desktop projection identity changed")
        self._request_ids.add(request_id)
        return operation, request_id

    def _dispatch(self, request: dict) -> dict | None:
        """Dispatch only current, explicitly allowed host actions."""
        operation, request_id = self._validate_request(request)
        if operation == "bootstrap":
            return self._envelope()
        if operation == "close":
            QTimer.singleShot(0, self.reject)
            return {}
        if operation == "saveBrowsePreferences":
            self._preferences = _validate_preferences(request["preferences"])
            self._store_preferences()
            return {}
        if self._pending is not None or self._dispatching:
            raise HostRequestError("A desktop operation is in progress")
        if not self._capabilities().get(operation):
            raise HostRequestError("Desktop operation unavailable. Rescan first.")
        if operation not in ("rescan", "selectSave", "clearSave") and not self._save_current():
            raise HostRequestError("Selected save changed. Rescan first.")
        self._dispatching = True
        try:
            if operation in ("rescan", "selectSave", "clearSave"):
                self._pending = request_id
                try:
                    if operation == "selectSave":
                        self._open_save_browser()
                    else:
                        if operation == "clearSave":
                            self._select_save("")
                        self.rescan()
                except Exception:
                    self._pending = None
                    raise
                return None
            if operation == "setAssumedDefaults":
                assume = request["assumeDefaults"]
                if type(assume) is not bool:
                    raise HostRequestError("Invalid assumed-default choice")
                self._assumed_defaults_changed(assume)
                return self._envelope()
            if operation in _ROW_OPERATIONS:
                return self._row_operation(request, operation)
            actions = {
                "setVisibility": self._open_visibility,
                "contextRules": self.open_contexts,
                "scanWarnings": self._show_warnings,
                "coverageDetails": self._show_details,
                "publish": self._publish_viewer_snapshot,
                "viewerShortcut": self._open_viewer_key,
            }
            actions[operation]()
            return {}
        finally:
            self._dispatching = False

    def _row_operation(self, request: dict, operation: str) -> dict:
        if self._bridge is None:
            raise HostRequestError("Desktop projection unavailable")
        resolved = self._bridge.resolve(request)
        row, source = resolved.row, resolved.source
        if operation == "inspect":
            detail = view.detail(row, self.result)
            lines = [
                f"{detail.mod} · {detail.action}",
                *[f"{key}: {value}" for key, value in detail.grid],
            ]
            lines.extend(f"Layer: {layer}" for layer in detail.layers)
            lines.extend(
                f"{item.severity.value}: {item.summary}"
                for item in self.result.by_bind.get(row.id, ())
            )
            if detail.path:
                lines.append(f"Path: {detail.path}")
            return {"details": "\n".join(lines)}
        if operation == "setContext":
            choices = ["Use detected/mod setting", *view.context_choices(self._full.binds)]
            current = row.context if row.override == "bind" else choices[0]
            index = choices.index(current) if current in choices else 0
            choice, accepted = QInputDialog.getItem(
                self, "Binding context", row.action, choices, index, False
            )
            if (
                accepted
                and self._analysis_current()
                and self._bridge is not None
                and self._bridge.accepts(resolved)
            ):
                self.set_bind_override(row.stable_key, None if choice == choices[0] else choice)
                return self._envelope()
            return {}
        if source is None:
            raise HostRequestError("Source unavailable")
        selected = replace(row, source=source)
        if operation == "openSource":
            if not os.path.isfile(source.real_path):
                raise HostRequestError("This source is gone. Rescan to refresh.")
            self._open(selected)
        elif operation == "copyPath":
            self._copy_source_path(source)
            return {"notice": "Path copied."}
        elif operation == "showFolder":
            self._show_source_folder(source)
            return {"notice": "Opened source folder."}
        return {}

    def open_contexts(self) -> None:
        self.contexts_window.setWindowModality(Qt.WindowModality.WindowModal)
        super().open_contexts()

    def done(self, code: int) -> None:
        if self._closing:
            return
        self._profile_timer.stop()
        self._invalidate()
        if self.web is not None:
            self.web.shutdown()
        self._pending = None
        super().done(code)
