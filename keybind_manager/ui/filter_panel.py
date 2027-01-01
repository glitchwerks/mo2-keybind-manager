"""Native visibility settings for the shared viewer."""

from __future__ import annotations

from PyQt6.QtCore import Qt, pyqtSignal
from PyQt6.QtWidgets import (
    QDialog,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QTabWidget,
    QVBoxLayout,
)

from . import theme
from .sidebar import ContextVisibilityList, ModList


def _search(placeholder: str, name: str) -> QLineEdit:
    search = QLineEdit()
    search.setPlaceholderText(placeholder)
    search.setAccessibleName(name)
    search.setClearButtonEnabled(True)
    return search


def _caption(text: str) -> QLabel:
    label = QLabel(text)
    label.setObjectName("caption")
    label.setWordWrap(True)
    return label


class _LiveEditor(QDialog):
    """Enter only activates controls with a deliberate button focus."""

    def keyPressEvent(self, event) -> None:
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter) and not isinstance(
            self.focusWidget(), QPushButton
        ):
            event.accept()
            return
        super().keyPressEvent(event)


class VisibilityDialog(_LiveEditor):
    """Persistent exclusions from the entire analysis, including hidden owners."""

    restore_requested = pyqtSignal()

    def __init__(self, parent, mods: ModList):
        super().__init__(parent)
        self.setObjectName("visibilityDialog")
        self.setWindowTitle("Visibility")
        self.setWindowModality(Qt.WindowModality.WindowModal)
        self.setMinimumSize(380, 460)
        self.mods = mods
        self.contexts = ContextVisibilityList()
        self.tabs = QTabWidget()
        self.tabs.setObjectName("sidebarTabs")
        self.tabs.addTab(self.contexts, "Contexts")
        self.tabs.addTab(self.mods, "Mods")
        self.search = _search("Find a context or mod...", "Search visibility")
        self.search.textChanged.connect(self._filter)
        self.counts = _caption("")
        self.restore_button = QPushButton("Restore all")
        self.restore_button.clicked.connect(self.restore_requested)
        self.restore_button.setEnabled(False)
        self.done_button = QPushButton("Done")
        self.done_button.clicked.connect(self.accept)

        buttons = QHBoxLayout()
        buttons.addWidget(self.restore_button)
        buttons.addStretch(1)
        buttons.addWidget(self.done_button)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(theme.SP_M, theme.SP_M, theme.SP_M, theme.SP_M)
        layout.setSpacing(theme.SP_S)
        layout.addWidget(
            _caption("Hidden contexts and mods are excluded from the analysis and its findings.")
        )
        layout.addWidget(self.counts)
        layout.addWidget(self.search)
        layout.addWidget(self.tabs, 1)
        layout.addLayout(buttons)

    def open(self) -> None:
        super().open()
        self.search.setFocus()

    def _filter(self, text: str) -> None:
        needle = text.strip().casefold()
        for items in (self.contexts, self.mods):
            first_visible = -1
            for i in range(items.count()):
                item = items.item(i)
                matches = needle in item.text().casefold()
                item.setHidden(not matches)
                if matches and first_visible == -1:
                    first_visible = i
            current = items.currentItem()
            if (current is not None and current.isHidden()) or (needle and current is None):
                items.setCurrentRow(first_visible)

    def set_visibility(
        self, contexts: set[str], hidden_contexts: set[str], mods: set[str], hidden_mods: set[str]
    ) -> None:
        """Populate the full list from the scan, blocking incidental change signals."""
        self.contexts.set_mods(contexts, hidden_contexts)
        self.mods.set_mods(mods, hidden_mods)
        self.counts.setText(
            f"Contexts hidden: {len(contexts & hidden_contexts)} of {len(contexts)}"
            f"  ·  Mods hidden: {len(mods & hidden_mods)} of {len(mods)}"
        )
        self.restore_button.setEnabled(bool(hidden_contexts or hidden_mods))
        self._filter(self.search.text())
