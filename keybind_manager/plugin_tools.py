"""The IPluginTool entry for Keybind Manager."""

import logging
from pathlib import Path, PureWindowsPath
from typing import List, Optional

import mobase
from PyQt6.QtGui import QIcon

VERSION = mobase.VersionInfo(1, 7, 0)
LOG = logging.getLogger(__name__)


class KeybindManagerTool(mobase.IPluginTool):
    def __init__(self):
        super().__init__()
        self._organizer: Optional[mobase.IOrganizer] = None
        self._parent_widget = None

    def init(self, organizer: mobase.IOrganizer) -> bool:
        self._organizer = organizer
        organizer.onAboutToRun(self._before_run)
        return True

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
                EXPORT,
                MANIFEST,
                SAVE_CHOICES,
                SAVE_UNAVAILABLE,
                SCHEMA,
                export_data,
                publish,
                resolve_save,
                save_choice,
                saved_revision,
                with_save_choice,
            )

            organizer = self._organizer
            if not organizer.getFileOrigins(MANIFEST):
                return True
            root = Path(organizer.overwritePath())
            if not root.is_absolute():
                raise ValueError("Missing absolute MO2 Overwrite path")
            try:
                store = _PersistentStore(organizer, self.name())
                profile = organizer.profileName()
                choices = store.get(SAVE_CHOICES, "")
                choice = save_choice(choices, profile)
                revision = saved_revision(choices, profile)
                selected = notice = ""
                if choice:
                    try:
                        selected = resolve_save(profile_saves(organizer, profile), choice, revision)
                    except (OSError, ValueError):
                        selected = ""
                    if not selected:
                        notice = SAVE_UNAVAILABLE
                data = export_data(
                    OrganizerVfs(organizer),
                    profile,
                    store.get("context_overrides", ""),
                    store.get("hidden_contexts", ""),
                    hidden_mods=store.get("excluded_mods", ""),
                    save_path=selected,
                    notice=notice,
                    expected_revision=revision,
                )
                if organizer.profileName() != profile:
                    raise ValueError("Profile changed during viewer scan.")
                if choice and data["snapshot"]["mode"] == "profile":
                    store.set(SAVE_CHOICES, with_save_choice(choices, profile, ""))
            except Exception:
                LOG.exception("Keybind Manager viewer scan failed")
                data = {"schema": SCHEMA, "unavailable": True, "reason": "scan_failed"}
            publish(root / EXPORT, data)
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
        if selected and not save_readable(result, selected):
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
        if organizer.profileName() != profile:
            raise ValueError("Profile changed. Reopen Keybind Manager.")
        store = _PersistentStore(organizer, self.name())
        choices = store.get(SAVE_CHOICES, "")
        choice = save_choice(choices, profile)
        if not choice or (
            choice.casefold() == PureWindowsPath(selected).name.casefold()
            and saved_revision(choices, profile) == save_revision(selected)
        ):
            return
        if organizer.profileName() != profile:
            raise ValueError("Profile changed. Reopen Keybind Manager.")
        store.set(SAVE_CHOICES, with_save_choice(choices, profile, ""))
        if organizer.getFileOrigins(MANIFEST):
            publish(
                self._viewer_target(profile),
                {"schema": SCHEMA, "unavailable": True, "reason": "selection_changed"},
            )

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
            )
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
        show_once(
            profile,
            lambda: KeybindDialog(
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
            ),
        )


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
