"""Native context and mod visibility lists."""

from __future__ import annotations

from PyQt6.QtCore import QRect, QRectF, QSignalBlocker, QSize, Qt
from PyQt6.QtGui import QFontMetrics, QPainter
from PyQt6.QtWidgets import (
    QListWidget,
    QListWidgetItem,
    QStyle,
    QStyledItemDelegate,
)

from . import theme
from .paint import paint_icon

ROW_H = 28
ICON = 16
HIDDEN_OPACITY = 0.45


def _icon_rect(rect: QRect, x: int) -> QRect:
    return QRect(x, rect.top() + (rect.height() - ICON) // 2, ICON, ICON)


def eye_rect(rect: QRect) -> QRect:
    """Hit area for the context eye."""
    return _icon_rect(rect, rect.right() - theme.SP_S - ICON + 1)


class ModList(QListWidget):
    """One visibility checkbox per owner, including mods in hidden contexts."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("modVisibility")
        self.setAccessibleName("Visible mods")
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setUniformItemSizes(True)
        # Qt can toggle a checkbox without moving the keyboard cursor to its row.
        self.itemChanged.connect(self.setCurrentItem)

    def set_mods(self, names: set[str], hidden: set[str]) -> None:
        current = self.currentItem().text() if self.currentItem() else None
        with QSignalBlocker(self):
            self.clear()
            for name in sorted(names, key=str.casefold):
                item = QListWidgetItem(name)
                item.setCheckState(
                    Qt.CheckState.Unchecked if name in hidden else Qt.CheckState.Checked
                )
                item.setToolTip(f"{name}\nShow or hide across all contexts (Space or X)")
                self.addItem(item)
                if name == current:
                    self.setCurrentItem(item)

    def keyPressEvent(self, event) -> None:
        item = self.currentItem()
        if item and event.key() == Qt.Key.Key_X and not event.modifiers():
            checked = item.checkState() == Qt.CheckState.Checked
            item.setCheckState(Qt.CheckState.Unchecked if checked else Qt.CheckState.Checked)
        else:
            super().keyPressEvent(event)


class ContextVisibilityDelegate(QStyledItemDelegate):
    """Paint the context list with an eye and strikeout for hidden contexts."""

    def sizeHint(self, option, index) -> QSize:
        return QSize(option.rect.width(), ROW_H)

    def paint(self, p, option, index) -> None:
        rect = option.rect
        selected = bool(option.state & QStyle.StateFlag.State_Selected)
        hovered = bool(option.state & QStyle.StateFlag.State_MouseOver)
        hidden = index.data(Qt.ItemDataRole.CheckStateRole) != Qt.CheckState.Checked.value
        p.save()
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.fillRect(rect, theme.color("select" if selected else "hover" if hovered else "panel"))
        p.setOpacity(HIDDEN_OPACITY if hidden else 1.0)
        icon = eye_rect(rect)
        paint_icon(p, QRectF(icon), "eye_off" if hidden else "eye", theme.color("dim"))
        font = theme.font(theme.BODY, theme.FS_SM)
        font.setStrikeOut(hidden)
        p.setFont(font)
        p.setPen(theme.color("bone" if selected else "soft"))
        text_rect = rect.adjusted(theme.SP_S, 0, -(rect.right() - icon.left()), 0)
        text = QFontMetrics(font).elidedText(
            index.data(Qt.ItemDataRole.DisplayRole), Qt.TextElideMode.ElideRight, text_rect.width()
        )
        p.drawText(text_rect, Qt.AlignmentFlag.AlignVCenter, text)
        if option.state & QStyle.StateFlag.State_HasFocus:
            p.setOpacity(1.0)
            p.setPen(theme.color("gold_hi"))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawRect(rect.adjusted(1, 1, -1, -1))
        p.restore()

    def editorEvent(self, event, model, option, index) -> bool:
        """Let the list handle its own eye hit area and keyboard shortcuts."""
        return False


class ContextVisibilityList(ModList):
    """One eye toggle per context."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("contextVisibility")
        self.setAccessibleName("Visible contexts")
        self.setMouseTracking(True)
        self.setItemDelegate(ContextVisibilityDelegate(self))

    def set_mods(self, names: set[str], hidden: set[str]) -> None:
        with QSignalBlocker(self):
            super().set_mods(names, hidden)
            for i in range(self.count()):
                item = self.item(i)
                item.setToolTip(f"{item.text()}\nShow or hide this context (H or Space)")

    def mousePressEvent(self, event) -> None:
        item = self.itemAt(event.position().toPoint())
        if (
            item is not None
            and event.button() == Qt.MouseButton.LeftButton
            and eye_rect(self.visualItemRect(item)).contains(event.position().toPoint())
        ):
            self.setCurrentItem(item)
            self._toggle(item)
        else:
            super().mousePressEvent(event)

    def keyPressEvent(self, event) -> None:
        item = self.currentItem()
        if (
            item is not None
            and not event.modifiers()
            and event.key() in (Qt.Key.Key_H, Qt.Key.Key_Space, Qt.Key.Key_X)
        ):
            self._toggle(item)
        else:
            super().keyPressEvent(event)

    @staticmethod
    def _toggle(item: QListWidgetItem) -> None:
        checked = item.checkState() == Qt.CheckState.Checked
        item.setCheckState(Qt.CheckState.Unchecked if checked else Qt.CheckState.Checked)
