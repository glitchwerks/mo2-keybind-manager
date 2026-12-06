"""The IPluginTool entry for Keybind Manager."""
from typing import List, Optional

import mobase
from PyQt6.QtGui import QIcon

VERSION = mobase.VersionInfo(0, 1, 0)


class KeybindManagerTool(mobase.IPluginTool):
    def __init__(self):
        super().__init__()
        self._organizer: Optional[mobase.IOrganizer] = None
        self._parent_widget = None

    def init(self, organizer: mobase.IOrganizer) -> bool:
        self._organizer = organizer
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
        return []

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
        from .ui.dialog import KeybindDialog
        from .vfs import OrganizerVfs

        organizer = self._organizer
        dialog = KeybindDialog(lambda: OrganizerVfs(organizer), organizer.profileName(),
                               _PersistentStore(organizer, self.name()), self._parent_widget)
        dialog.exec()


class _PersistentStore:
    """Dialog geometry and choices in MO2's per-plugin persistent store."""

    def __init__(self, organizer, plugin: str):
        self._org = organizer
        self._plugin = plugin

    def get(self, key: str, default=None):
        return self._org.persistent(self._plugin, key, default)

    def set(self, key: str, value) -> None:
        self._org.setPersistent(self._plugin, key, value, True)
