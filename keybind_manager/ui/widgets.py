"""Native controls shared by the desktop dialogs."""

from __future__ import annotations

from PyQt6.QtCore import Qt, pyqtSignal
from PyQt6.QtWidgets import QButtonGroup, QFrame, QHBoxLayout, QPushButton


class SegmentedControl(QFrame):
    """Exclusive checkable buttons in one bordered strip."""

    changed = pyqtSignal(str)

    def __init__(self, options, current: str, parent=None):
        super().__init__(parent)
        self.setObjectName("segments")
        layout = QHBoxLayout(self)
        layout.setContentsMargins(1, 1, 1, 1)
        layout.setSpacing(0)
        self._group = QButtonGroup(self)
        self.buttons: dict[str, QPushButton] = {}
        for opt in options:
            btn = QPushButton(opt)
            btn.setObjectName("segment")
            btn.setCheckable(True)
            btn.setChecked(opt == current)
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            self._group.addButton(btn)
            layout.addWidget(btn)
            self.buttons[opt] = btn
            btn.clicked.connect(lambda _=False, o=opt: self.changed.emit(o))

    def value(self) -> str:
        return next(o for o, b in self.buttons.items() if b.isChecked())

    def set_value(self, value: str) -> None:
        if value in self.buttons:
            self.buttons[value].setChecked(True)
