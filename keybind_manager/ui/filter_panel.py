"""One filter picker, shared scope pane, and separate visibility settings."""

from __future__ import annotations

from PyQt6.QtCore import QSignalBlocker, Qt, pyqtSignal
from PyQt6.QtWidgets import (
    QDialog,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from . import theme
from .sidebar import ContextSidebar, ContextVisibilityList, ModList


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


class ScopePane(QWidget):
    """The same lookup and selection tree in the picker and the pinned pane."""

    def __init__(self, sidebar: ContextSidebar):
        super().__init__()
        self.sidebar = sidebar
        self.search = _search("Find a context or mod...", "Search scope")
        self.search.textChanged.connect(sidebar.set_search)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(theme.SP_S)
        layout.addWidget(self.search)
        layout.addWidget(sidebar, 1)


class _LiveEditor(QDialog):
    """Enter only activates controls with a deliberate button focus."""

    def keyPressEvent(self, event) -> None:
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter) and not isinstance(
            self.focusWidget(), QPushButton
        ):
            event.accept()
            return
        super().keyPressEvent(event)


class FilterPanel(_LiveEditor):
    """A nonblocking filter editor with persistent controls and one scope pane."""

    pin_requested = pyqtSignal()
    finding_chosen = pyqtSignal(str)

    def __init__(
        self,
        parent,
        scope_pane: ScopePane,
        keys_widget: QWidget,
        device_widget: QWidget,
        source_widget: QWidget,
        set_in_widget: QWidget,
    ):
        super().__init__(parent)
        self.setObjectName("filterPanel")
        self.setWindowTitle("Add filter")
        self.setWindowModality(Qt.WindowModality.WindowModal)
        self.setMinimumSize(440, 400)
        self.scope_pane = scope_pane
        self.tabs = QTabWidget()
        self.tabs.setObjectName("sidebarTabs")
        self.scope_layout = self._tab("Scope")
        self.scope_layout.addWidget(scope_pane, 1)
        self.pinned_label = _caption("Scope is pinned beside the results.")
        self.scope_layout.addWidget(self.pinned_label)
        self.pinned_label.hide()
        self._tab("Keys").addWidget(keys_widget)
        device_layout = self._tab("Device")
        device_layout.addWidget(device_widget)
        device_layout.addStretch(1)
        self.findings = QListWidget()
        self.findings.setObjectName("findingCategories")
        self.findings.setAccessibleName("Finding category")
        self.findings.currentItemChanged.connect(self._choose_finding)
        self._tab("Findings").addWidget(self.findings, 1)
        source_layout = self._tab("Source")
        source_layout.addWidget(_caption("Kind of evidence for the winning binding."))
        source_layout.addWidget(source_widget, 1)
        set_in_layout = self._tab("Set in")
        set_in_layout.addWidget(
            _caption("File/Disk combines file-backed values. Save game includes saved clears.")
        )
        set_in_layout.addWidget(set_in_widget, 1)

        self.pin_button = QPushButton("Pin scope")
        self.pin_button.clicked.connect(self.pin_requested)
        self.done_button = QPushButton("Done")
        self.done_button.clicked.connect(self.accept)
        buttons = QHBoxLayout()
        buttons.addWidget(self.pin_button)
        buttons.addStretch(1)
        buttons.addWidget(self.done_button)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(theme.SP_M, theme.SP_M, theme.SP_M, theme.SP_M)
        layout.setSpacing(theme.SP_S)
        layout.addWidget(self.tabs, 1)
        layout.addLayout(buttons)
        self.tabs.currentChanged.connect(self._sync_pin_button)
        self._sync_pin_button()

    def _tab(self, name: str) -> QVBoxLayout:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(theme.SP_S, theme.SP_S, theme.SP_S, theme.SP_S)
        self.tabs.addTab(page, name)
        return layout

    def open_tab(self, name: str) -> None:
        """Open the editor with the requested facet active."""
        for index in range(self.tabs.count()):
            if self.tabs.tabText(index) == name:
                self.tabs.setCurrentIndex(index)
                break
        self.open()
        search = self.tabs.currentWidget().findChild(QLineEdit)
        if search is not None:
            search.setFocus()

    def _sync_pin_button(self) -> None:
        self.pin_button.setVisible(self.tabs.tabText(self.tabs.currentIndex()) == "Scope")

    def set_scope_pinned(self, pinned_layout: QVBoxLayout | None) -> None:
        """Move the existing pane between the picker and the main results layout."""
        if pinned_layout is None:
            self.scope_layout.insertWidget(0, self.scope_pane, 1)
        else:
            pinned_layout.addWidget(self.scope_pane, 1)
        self.scope_pane.show()
        self.pinned_label.setVisible(pinned_layout is not None)
        self.pin_button.setText("Unpin scope" if pinned_layout is not None else "Pin scope")

    def set_findings(self, labels: dict[str, str], selected: str) -> None:
        """Refresh category labels and the single selection without dispatching a click."""
        with QSignalBlocker(self.findings):
            self.findings.clear()
            for category, label in labels.items():
                item = QListWidgetItem(label)
                item.setData(Qt.ItemDataRole.UserRole, category)
                self.findings.addItem(item)
                if category == selected:
                    self.findings.setCurrentItem(item)

    def _choose_finding(self, current: QListWidgetItem | None, _previous) -> None:
        if current is not None:
            self.finding_chosen.emit(current.data(Qt.ItemDataRole.UserRole))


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
