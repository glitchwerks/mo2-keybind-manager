"""The IPluginTool entry for Keybind Manager."""
from pathlib import Path
from typing import List, Optional

import mobase
from PyQt6.QtGui import QIcon

VERSION = mobase.VersionInfo(1, 2, 0)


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
        from .viewer import before_run
        return before_run(self._organizer, executable)

    def name(self) -> str:
        return "Keybind Manager"

    def author(self) -> str:
        return "meteor"

    def description(self) -> str:
        return "List every Skyrim keybind in the profile and flag conflicts."

    def version(self) -> mobase.VersionInfo:
        return VERSION

    def settings(self) -> List[mobase.PluginSetting]:
        return [mobase.PluginSetting(
            "editor_command",
            "Command that opens a bind's file at its line, e.g. "
            'notepad++.exe -n{line} "{path}". Empty: VS Code, else the default app.',
            "")]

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
        from .vfs import OrganizerVfs
        from .viewer import MANIFEST

        organizer = self._organizer
        profile = organizer.profileName()
        viewer_settings = None
        if organizer.getFileOrigins(MANIFEST):
            docs = Path(organizer.managedGame().documentsDirectory().absolutePath())
            fallback = organizer.resolvePath("SKSE/Plugins/Magelight/Magelight.json")
            if docs.is_absolute():
                viewer_settings = (docs / "SKSE/Magelight.json", Path(fallback) if fallback else None)
        show_once(profile, lambda: KeybindDialog(
            lambda: OrganizerVfs(organizer), profile,
            _PersistentStore(organizer, self.name()), self._parent_widget,
            editor_command=str(organizer.pluginSetting(self.name(), "editor_command") or ""),
            version=VERSION.canonicalString(),
            viewer_settings=viewer_settings,
        ))


class _PersistentStore:
    """Dialog geometry and choices in MO2's per-plugin persistent store."""

    def __init__(self, organizer, plugin: str):
        self._org = organizer
        self._plugin = plugin

    def get(self, key: str, default=None):
        return self._org.persistent(self._plugin, key, default)

    def set(self, key: str, value) -> None:
        self._org.setPersistent(self._plugin, key, value, True)
