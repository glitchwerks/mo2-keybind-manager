"""The IPluginTool entry for Keybind Manager."""

import logging
import os
from pathlib import Path, PureWindowsPath
from tempfile import TemporaryDirectory
from typing import List, Optional
from uuid import uuid4

import mobase
from PyQt6.QtGui import QIcon

from .ui import web_diagnostics

VERSION = mobase.VersionInfo(1, 8, 0)
LOG = logging.getLogger(__name__)


class _LaunchSaveChanged(ValueError):
    """The selected save is no longer the one used by the launch scan."""


class KeybindManagerTool(mobase.IPluginTool):
    def __init__(self):
        super().__init__()
        self._organizer: Optional[mobase.IOrganizer] = None
        self._parent_widget = None
        self._browser_dir: TemporaryDirectory | None = None
        self._shared_runtime = None
        self._shared_runtime_error = ""

    def init(self, organizer: mobase.IOrganizer) -> bool:
        self._organizer = organizer
        organizer.onAboutToRun(self._before_run)
        self._initialize_shared_runtime()
        return True

    def _initialize_shared_runtime(self) -> None:
        """Configure the qualified renderer before opening any tool window.

        Local qualification can supply an explicit support directory without
        changing persisted MO2 settings. Missing or mismatched support leaves
        the existing desktop dialog available.
        """
        web_diagnostics.configure_for_application()
        web_diagnostics.record("runtime.initializing")
        try:
            setting = getattr(self._organizer, "pluginSetting", None)
            support = os.environ.get("KEYBIND_WEBVIEW_SUPPORT") or (
                setting(self.name(), "webview_support") if setting is not None else ""
            )
            if not support:
                web_diagnostics.record("runtime.support_unconfigured")
                return
            from .ui.web_runtime import initialize

            cache = os.environ.get("KEYBIND_WEBVIEW_CACHE") or None
            self._shared_runtime = initialize(support, cache_root=cache)
            web_diagnostics.record("runtime.initialized")
        except Exception as exc:
            self._shared_runtime_error = f"{type(exc).__name__}: {exc}"
            web_diagnostics.record_exception("runtime.initialization_failed", exc)
            LOG.warning(
                "Shared Keybind Manager renderer unavailable; using legacy dialog: %s",
                self._shared_runtime_error,
            )

    def _before_run(self, executable: str) -> bool:
        """MO2 cancels launch on False. Never let the optional viewer prevent it."""
        try:
            if PureWindowsPath(executable).name.casefold() not in {
                "skse64_loader.exe",
                "nolvuslauncher.exe",
            }:
                return True
            from .vfs import OrganizerVfs, profile_saves
            from .viewer import (
                MANIFEST,
                SAVE_CHOICES,
                SAVE_UNAVAILABLE,
                SCHEMA,
                export_data,
                publish,
                resolve_save,
                save_choice,
                save_revision,
                saved_revision,
                with_save_choice,
            )

            organizer = self._organizer
            if not organizer.getFileOrigins(MANIFEST):
                return True
            profile = organizer.profileName()
            target = self._viewer_target(profile)

            def validate_target():
                if not organizer.getFileOrigins(MANIFEST):
                    raise ValueError("Viewer companion no longer enabled for launch.")
                if self._viewer_target(profile) != target:
                    raise ValueError("Viewer output changed during launch scan.")

            def resolve_choice():
                try:
                    return resolve_save(profile_saves(organizer, profile), choice, revision)
                except (OSError, ValueError):
                    return ""

            def refresh(path, notice):
                validate_target()
                return export_data(
                    OrganizerVfs(organizer),
                    profile,
                    store.get("context_overrides", ""),
                    store.get("hidden_contexts", ""),
                    hidden_mods=store.get("excluded_mods", ""),
                    save_path=path,
                    notice=notice,
                    expected_revision=revision,
                )

            failed = {"schema": SCHEMA, "unavailable": True, "reason": "scan_failed"}
            try:
                store = _PersistentStore(organizer, self.name())
                choices = store.get(SAVE_CHOICES, "")
                choice = save_choice(choices, profile)
                revision = saved_revision(choices, profile)
                selected = resolve_choice() if choice else ""
                data = refresh(selected, SAVE_UNAVAILABLE if choice and not selected else "")
            except Exception:
                LOG.exception("Keybind Manager viewer scan failed")
                publish(target, failed, validate=validate_target)
                return True

            def validate_selected():
                validate_target()
                current = resolve_choice()
                validate_target()
                if current != selected or save_revision(selected) != revision:
                    raise _LaunchSaveChanged("Selected save changed during viewer publication.")

            if data["snapshot"]["mode"] == "save":
                try:
                    publish(target, data, validate=validate_selected)
                    return True
                except _LaunchSaveChanged:
                    try:
                        data = refresh("", SAVE_UNAVAILABLE)
                    except Exception:
                        LOG.exception("Keybind Manager viewer fallback scan failed")
                        data = failed
            validate_target()
            if choice:
                try:
                    current = store.get(SAVE_CHOICES, "")
                    if (
                        save_choice(current, profile) == choice
                        and saved_revision(current, profile) == revision
                    ):
                        store.set(SAVE_CHOICES, with_save_choice(current, profile, ""))
                except Exception:
                    # The stale choice can be retried on the next launch, but its
                    # persistence failure must not suppress this safe fallback.
                    LOG.exception("Cannot clear unavailable Keybind Manager viewer save choice")
            publish(target, data, validate=validate_target)
        except Exception:
            LOG.exception("Cannot refresh Keybind Manager viewer. Previous data may remain.")
        return True

    def _viewer_target(self, profile):
        """Resolve the output only for the active profile and configured Overwrite."""
        from .viewer import EXPORT

        organizer = self._organizer
        if organizer.profileName() != profile:
            raise ValueError("Profile changed. Reopen Keybind Manager.")
        root = Path(organizer.overwritePath())
        if not root.is_absolute():
            raise ValueError("Missing absolute MO2 Overwrite path.")
        return root / EXPORT

    def _publish_viewer_snapshot(
        self, profile, result, selected, hidden, hidden_mods, expected_revision
    ):
        """Publish the explicit successful dialog scan and remember its launch choice."""
        from .vfs import profile_saves
        from .viewer import (
            MANIFEST,
            SAVE_CHOICES,
            payload,
            publish,
            resolve_save,
            save_readable,
            save_revision,
            with_save_choice,
        )

        organizer = self._organizer
        target = self._viewer_target(profile)
        if not organizer.getFileOrigins(MANIFEST):
            raise ValueError("Viewer companion is no longer enabled for this profile.")

        def validate():
            if self._viewer_target(profile) != target:
                raise ValueError("Viewer output changed. Reopen Keybind Manager.")
            if selected and (
                expected_revision is None or save_revision(selected) != expected_revision
            ):
                raise ValueError("Selected save changed. Rescan first.")

        validate()
        if (
            selected
            and resolve_save(
                profile_saves(organizer, profile), PureWindowsPath(selected).name, expected_revision
            )
            != selected
        ):
            raise ValueError("Selected save is no longer available. Rescan first.")
        if selected and not save_readable(selected):
            raise ValueError("Selected save could not be read. Rescan or clear it.")
        store = _PersistentStore(organizer, self.name())
        previous = store.get(SAVE_CHOICES, "")
        choices = with_save_choice(previous, profile, selected, expected_revision)
        data = payload(result, profile, hidden, hidden_mods=hidden_mods, save=selected)
        validate()
        store.set(SAVE_CHOICES, choices)
        try:
            validate()
            publish(target, data, validate=validate)
        except Exception:
            try:
                store.set(SAVE_CHOICES, previous)
            except Exception as rollback:
                LOG.exception("Cannot restore previous Keybind Manager viewer choice")
                raise RuntimeError(
                    "Viewer publication failed and the previous save choice could not be restored."
                ) from rollback
            raise

    def _viewer_selection_changed(self, profile, selected):
        """Invalidate a previously published save when the dialog changes selection."""
        from .viewer import (
            MANIFEST,
            SAVE_CHOICES,
            SCHEMA,
            publish,
            save_choice,
            save_revision,
            saved_revision,
            with_save_choice,
        )

        organizer = self._organizer
        store = _PersistentStore(organizer, self.name())
        choices = store.get(SAVE_CHOICES, "")
        choice = save_choice(choices, profile)
        if not choice or (
            choice.casefold() == PureWindowsPath(selected).name.casefold()
            and saved_revision(choices, profile) == save_revision(selected)
        ):
            return
        store.set(SAVE_CHOICES, with_save_choice(choices, profile, ""))
        if organizer.profileName() == profile and organizer.getFileOrigins(MANIFEST):
            target = self._viewer_target(profile)

            def validate():
                if self._viewer_target(profile) != target:
                    raise ValueError("Viewer output changed. Reopen Keybind Manager.")

            publish(
                target,
                {"schema": SCHEMA, "unavailable": True, "reason": "selection_changed"},
                validate=validate,
            )

    def _export_browser_snapshot(
        self, profile, result, selected, hidden, hidden_mods, expected_revision, target=None
    ) -> Path:
        """Export the active dialog scan without changing the in-game publication."""
        from .browser_viewer import export_html
        from .vfs import profile_saves
        from .viewer import payload, resolve_save, save_readable, save_revision

        organizer = self._organizer

        def validate():
            if organizer.profileName() != profile:
                raise ValueError("Profile changed. Reopen Keybind Manager.")
            if selected and (
                expected_revision is None
                or resolve_save(
                    profile_saves(organizer, profile),
                    PureWindowsPath(selected).name,
                    expected_revision,
                )
                != selected
                or save_revision(selected) != expected_revision
            ):
                raise ValueError("Selected save changed or is no longer available. Rescan first.")
            if organizer.profileName() != profile:
                raise ValueError("Profile changed. Reopen Keybind Manager.")

        validate()
        if selected and not save_readable(selected):
            raise ValueError("Selected save could not be read. Rescan or clear it.")
        data = payload(result, profile, hidden, hidden_mods=hidden_mods, save=selected)
        if target is None:
            if self._browser_dir is None:
                self._browser_dir = TemporaryDirectory(prefix="KeybindManager-")
            target = Path(self._browser_dir.name, f"{uuid4().hex}.html")
        path = Path(target)
        export_html(path, data, validate=validate)
        return path

    def name(self) -> str:
        return "Keybind Manager"

    def author(self) -> str:
        return "meteor"

    def description(self) -> str:
        return "List every Skyrim keybind in the profile and flag conflicts."

    def version(self) -> mobase.VersionInfo:
        return VERSION

    def settings(self) -> List[mobase.PluginSetting]:
        return [
            mobase.PluginSetting(
                "editor_command",
                "Command that opens a bind's file at its line, e.g. "
                'notepad++.exe -n{line} "{path}". Empty: VS Code, else the default app.',
                "",
            ),
            mobase.PluginSetting(
                "webview_support",
                "Absolute path to matching local WebView support bundle. Restart MO2 after changing.",
                "",
            ),
            mobase.PluginSetting(
                "legacy_dialog",
                "Use the v1.8 Qt dialog for comparison or recovery.",
                False,
            ),
        ]

    def displayName(self) -> str:
        return "Keybind Manager"

    def tooltip(self) -> str:
        return self.description()

    def icon(self) -> QIcon:
        return QIcon()

    def setParentWidget(self, widget):
        self._parent_widget = widget

    def display(self):
        if not self._organizer:
            return
        from .ui.dialog import KeybindDialog, show_once
        from .vfs import OrganizerVfs, profile_saves
        from .viewer import MANIFEST

        organizer = self._organizer
        profile = organizer.profileName()
        try:
            viewer_enabled = bool(organizer.getFileOrigins(MANIFEST))
        except Exception:
            LOG.warning("Cannot locate viewer companion", exc_info=True)
            viewer_enabled = False
        use_shared = self._shared_runtime is not None and not organizer.pluginSetting(
            self.name(), "legacy_dialog"
        )
        web_diagnostics.record(
            "dialog.route", shared=use_shared, runtime_available=self._shared_runtime is not None
        )

        def make_dialog(dialog_class, **extra):
            return dialog_class(
                lambda: OrganizerVfs(organizer),
                profile,
                _PersistentStore(organizer, self.name()),
                self._parent_widget,
                editor_command=str(organizer.pluginSetting(self.name(), "editor_command") or ""),
                version=VERSION.canonicalString(),
                saves=lambda: profile_saves(organizer, profile),
                viewer_settings=settings_paths(organizer),
                publish_viewer=(
                    (
                        lambda result, save, hidden, mods, revision: self._publish_viewer_snapshot(
                            profile, result, save, hidden, mods, revision
                        )
                    )
                    if viewer_enabled
                    else None
                ),
                viewer_selection_changed=lambda save: self._viewer_selection_changed(profile, save),
                export_browser=lambda result, save, hidden, mods, revision, target: (
                    self._export_browser_snapshot(
                        profile, result, save, hidden, mods, revision, target
                    )
                ),
                **extra,
            )

        if use_shared:
            try:
                from .ui.shared_dialog import SharedKeybindDialog

                web_diagnostics.record("dialog.shared_opening")
                show_once(
                    (profile, "shared"),
                    lambda: make_dialog(
                        SharedKeybindDialog,
                        runtime=self._shared_runtime,
                        current_profile=organizer.profileName,
                    ),
                )
                web_diagnostics.record("dialog.shared_opened")
                return
            except Exception as exc:
                self._shared_runtime_error = f"{type(exc).__name__}: {exc}"
                web_diagnostics.record_exception("dialog.shared_open_failed", exc)
                LOG.error(
                    "Cannot open shared Keybind Manager; using legacy dialog: %s",
                    self._shared_runtime_error,
                )
        web_diagnostics.record("dialog.legacy_opening")
        show_once(profile, lambda: make_dialog(KeybindDialog))


def settings_paths(organizer):
    """Keep the main dialog available even if MO2 cannot locate Magelight settings."""
    try:
        from .viewer import MANIFEST

        if not organizer.getFileOrigins(MANIFEST):
            return None
        docs = Path(organizer.managedGame().documentsDirectory().absolutePath())
        fallback = organizer.resolvePath("SKSE/Plugins/Magelight/Magelight.json")
        if docs.is_absolute():
            return docs / "SKSE/Magelight.json", Path(fallback) if fallback else None
    except Exception:
        LOG.warning("Cannot locate viewer settings", exc_info=True)
    return None


class _PersistentStore:
    """Dialog geometry and choices in MO2's per-plugin persistent store."""

    def __init__(self, organizer, plugin: str):
        self._org = organizer
        self._plugin = plugin

    def get(self, key: str, default=None):
        return self._org.persistent(self._plugin, key, default)

    def set(self, key: str, value) -> None:
        self._org.setPersistent(self._plugin, key, value, True)
