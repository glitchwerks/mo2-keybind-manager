"""The IPluginTool entry for Keybind Manager."""

import logging
from pathlib import Path, PureWindowsPath
from typing import List, Optional

import mobase
from PyQt6.QtGui import QIcon

VERSION = mobase.VersionInfo(1, 5, 0)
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
            from .vfs import OrganizerVfs
            from .viewer import EXPORT, MANIFEST, export_data, publish

            organizer = self._organizer
            if not organizer.getFileOrigins(MANIFEST):
                return True
            root = Path(organizer.overwritePath())
            if not root.is_absolute():
                raise ValueError("Missing absolute MO2 Overwrite path")
            try:
                store = _PersistentStore(organizer, self.name())
                data = export_data(
                    OrganizerVfs(organizer),
                    organizer.profileName(),
                    store.get("context_overrides", ""),
                    store.get("hidden_contexts", ""),
                )
            except Exception:
                LOG.exception("Keybind Manager viewer scan failed")
                data = {"schema": 1, "unavailable": True}
            publish(root / EXPORT, data)
        except Exception:
            LOG.exception("Cannot refresh Keybind Manager viewer. Previous data may remain.")
        return True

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

        organizer = self._organizer
        profile = organizer.profileName()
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
