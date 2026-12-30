"""Reusable checklist of winning source kinds or Set in provenance."""

from __future__ import annotations

from collections.abc import Iterable

from PyQt6.QtCore import QSignalBlocker, Qt, pyqtSignal
from PyQt6.QtWidgets import (
    QHBoxLayout,
    QHeaderView,
    QPushButton,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from . import theme


class SourceFacet(QWidget):
    """Multi-select checklist with marginal counts and retained checked zero-count choices."""

    changed = pyqtSignal()

    def __init__(self, label: str, parent=None):
        super().__init__(parent)
        self.setAccessibleName(f"{label} filter")
        self._checked: set[str] = set()
        self._counts: dict[str, int] = {}

        self.tree = QTreeWidget()
        self.tree.setObjectName("filterList")
        self.tree.setAccessibleName(f"{label} filter choices")
        self.tree.setColumnCount(2)
        self.tree.setHeaderLabels([label, "Count"])
        self.tree.setHeaderHidden(True)
        self.tree.setRootIsDecorated(False)
        self.tree.setIndentation(0)
        self.tree.setUniformRowHeights(True)
        self.tree.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        header = self.tree.header()
        header.setStretchLastSection(False)
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        self.tree.itemChanged.connect(self._item_changed)

        self.clear_button = QPushButton("Clear")
        self.clear_button.setObjectName("small")
        self.clear_button.setAccessibleName(f"Clear {label} filter")
        self.clear_button.setEnabled(False)
        self.clear_button.clicked.connect(self.clear)
        buttons = QHBoxLayout()
        buttons.addStretch(1)
        buttons.addWidget(self.clear_button)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(theme.SP_S, theme.SP_S, theme.SP_S, theme.SP_S)
        layout.setSpacing(theme.SP_S)
        layout.addWidget(self.tree, 1)
        layout.addLayout(buttons)

    def checked(self) -> frozenset[str]:
        """Return the exact source kind or provenance values selected."""
        return frozenset(self._checked)

    def set_checked(self, values: Iterable[str]) -> None:
        """Set the selected choices without publishing a user change."""
        self._checked = set(values)
        self._refresh()

    def set_counts(self, rows: list[tuple[str, int]]) -> None:
        """Refresh marginal counts while retaining selections absent from the counts."""
        self._counts = dict(rows)
        self._refresh()

    def clear(self) -> None:
        """Remove the selected choices and publish the change."""
        self.set_checked(())
        self.changed.emit()

    @staticmethod
    def _value(item: QTreeWidgetItem) -> str:
        return item.data(0, Qt.ItemDataRole.UserRole)

    def _refresh(self) -> None:
        tree = self.tree
        values = sorted(self._counts.keys() | self._checked, key=str.casefold)
        have = [self._value(tree.topLevelItem(i)) for i in range(tree.topLevelItemCount())]
        with QSignalBlocker(tree):
            if values != have:
                current = tree.currentItem()
                keep = self._value(current) if current is not None else None
                index = tree.indexOfTopLevelItem(current) if current is not None else -1
                scroll = tree.verticalScrollBar().value()
                tree.clear()
                for value in values:
                    item = QTreeWidgetItem([value, ""])
                    item.setFlags(
                        Qt.ItemFlag.ItemIsEnabled
                        | Qt.ItemFlag.ItemIsSelectable
                        | Qt.ItemFlag.ItemIsUserCheckable
                    )
                    item.setData(0, Qt.ItemDataRole.UserRole, value)
                    item.setToolTip(0, value)
                    item.setTextAlignment(
                        1, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter
                    )
                    tree.addTopLevelItem(item)
                if keep in values:
                    tree.setCurrentItem(tree.topLevelItem(values.index(keep)))
                elif index >= 0 and values:
                    tree.setCurrentItem(tree.topLevelItem(min(index, len(values) - 1)))
                tree.verticalScrollBar().setValue(scroll)
            for i, value in enumerate(values):
                item = tree.topLevelItem(i)
                item.setText(1, str(self._counts.get(value, 0)))
                item.setCheckState(
                    0, Qt.CheckState.Checked if value in self._checked else Qt.CheckState.Unchecked
                )
        self.clear_button.setEnabled(bool(self._checked))

    def _item_changed(self, item: QTreeWidgetItem, column: int) -> None:
        if column != 0:
            return
        value = self._value(item)
        if item.checkState(0) == Qt.CheckState.Checked:
            self._checked.add(value)
        else:
            self._checked.discard(value)
        self.clear_button.setEnabled(bool(self._checked))
        self.changed.emit()
