"""The IPluginTool entry for Keybind Manager."""
from typing import List, Optional

import mobase
from PyQt6.QtGui import QIcon
from PyQt6.QtWidgets import QMessageBox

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
        # Preview until the M3 dialog lands: run the core and show the counts.
        if not self._organizer:
            return
        from .model import Severity
        from .scanner import scan
        from .vfs import OrganizerVfs

        result = scan(OrganizerVfs(self._organizer))
        counts = {s: sum(f.severity is s for f in result.findings) for s in Severity}
        lines = [f"{len(result.binds)} binds"]
        lines += [f"{s.name.replace('_', ' ').title()}: {n}" for s, n in counts.items() if n]
        lines += [f"Can't read: {c.mod}" for c in result.cant_read]
        lines += [f"Warning: {w}" for w in result.warnings[:10]]
        QMessageBox.information(self._parent_widget, "Keybind Manager (preview)",
                                "\n".join(lines))
