"""The sidebar's context tree and mod visibility list.

Selection, hiding and the row numbers are Qt-free and live in ``view``; this
file keeps the widget state, turns mouse and key input into ``view.click``
calls, and paints each row (eye, badge, partial bar) from the palette.
"""

from __future__ import annotations

from PyQt6.QtCore import QModelIndex, QRect, QRectF, QSignalBlocker, QSize, Qt, pyqtSignal
from PyQt6.QtGui import QFont, QFontMetrics, QPainter, QStandardItem, QStandardItemModel
from PyQt6.QtWidgets import (
    QAbstractItemView,
    QListWidget,
    QListWidgetItem,
    QStyle,
    QStyledItemDelegate,
    QTreeView,
)

from .. import view
from . import theme
from .paint import paint_icon

ROW_ROLE = Qt.ItemDataRole.UserRole + 1  # the view.TreeRow behind every item

ROW_H = 28
ICON = 16
BAR_W = 3
HIDDEN_OPACITY = 0.45
PARTIAL_BAR_ALPHA = 110
TEXT_X = theme.SP_XS + ICON + theme.SP_XS  # label start; chevron sits left of it
MOD_INDENT = theme.SP_M
BADGE_H = 18


def _icon_rect(rect: QRect, x: int) -> QRect:
    return QRect(x, rect.top() + (rect.height() - ICON) // 2, ICON, ICON)


def eye_rect(rect: QRect) -> QRect:
    """Hit area for the context eye."""
    return _icon_rect(rect, rect.right() - theme.SP_S - ICON + 1)


def chevron_rect(rect: QRect) -> QRect:
    return _icon_rect(rect, rect.left() + theme.SP_XS)


class SidebarDelegate(QStyledItemDelegate):
    """Paints a whole row: selection bar, chevron, label, count or badge, eye."""

    def __init__(self, sidebar: "ContextSidebar"):
        super().__init__(sidebar)
        self.sidebar = sidebar

    def sizeHint(self, option, index) -> QSize:
        return QSize(option.rect.width(), ROW_H)

    def paint(self, p, option, index: QModelIndex) -> None:
        row: view.TreeRow = index.data(ROW_ROLE)
        sb = self.sidebar
        rect = option.rect
        state = sb.state_of(row)
        p.save()
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        if state != "none":
            p.fillRect(rect, theme.color("select"))
        elif option.state & QStyle.StateFlag.State_MouseOver and not row.hidden:
            p.fillRect(rect, theme.color("hover"))
        bar = theme.color("gold")
        if state == "partial":
            bar.setAlpha(PARTIAL_BAR_ALPHA)
        if state != "none":
            p.fillRect(QRect(rect.left(), rect.top(), BAR_W, rect.height()), bar)
        if row.hidden:
            p.setOpacity(HIDDEN_OPACITY)

        is_context = row.kind == "context"
        right = rect.right() - theme.SP_S
        if is_context:
            right = eye_rect(rect).left() - theme.SP_XS
            icon = "chevron_down" if sb.isExpanded(index) else "chevron_right"
            if index.model().rowCount(index):
                paint_icon(p, QRectF(chevron_rect(rect)), icon, theme.color("mute"))
            paint_icon(
                p,
                QRectF(eye_rect(rect)),
                "eye_off" if row.hidden else "eye",
                theme.color("mute" if row.hidden else "dim"),
            )

        small = theme.font(theme.BODY, theme.FS_XS)
        if not row.hidden:
            right = self._paint_counts(p, rect, right, row, state, small)

        font = theme.font(
            theme.BODY, theme.FS_SM, QFont.Weight.DemiBold if is_context else QFont.Weight.Normal
        )
        font.setStrikeOut(row.hidden)
        x = rect.left() + TEXT_X + (MOD_INDENT if row.kind == "mod" else 0)
        label = "All" if row.kind == "all" else (row.mod if row.kind == "mod" else row.context)
        shade = "bone" if state == "whole" else ("soft" if row.kind != "mod" else "dim")
        p.setFont(font)
        p.setPen(theme.color(shade))
        text = QFontMetrics(font).elidedText(
            label, Qt.TextElideMode.ElideRight, max(right - theme.SP_S - x, 0)
        )
        p.drawText(
            QRect(x, rect.top(), max(right - x, 0), rect.height()),
            Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
            text,
        )

        if sb.hasFocus() and index == sb.currentIndex():
            p.setOpacity(1.0)
            p.setPen(theme.color("gold_hi"))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawRect(rect.adjusted(1, 1, -1, -1))
        p.restore()

    def _paint_counts(self, p, rect: QRect, right: int, row: view.TreeRow, state: str, font) -> int:
        """Badge (or plain count) and the partial "n/m" from ``right`` leftwards; the new edge."""
        fm = QFontMetrics(font)
        p.setFont(font)
        text = str(row.conflicts or row.binds)
        w = fm.horizontalAdvance(text) + 2 * theme.SP_S
        box = QRect(right - w, rect.top() + (rect.height() - BADGE_H) // 2, w, BADGE_H)
        if row.conflicts:
            p.setPen(theme.color("ember_border"))
            p.setBrush(theme.color("ember_bg"))
            p.drawRoundedRect(
                QRectF(box).adjusted(0.5, 0.5, -0.5, -0.5), theme.RADIUS, theme.RADIUS
            )
            p.setPen(theme.color("ember_text"))
        else:
            p.setPen(theme.color("dim"))
        p.drawText(box, Qt.AlignmentFlag.AlignCenter, text)
        right = box.left() - theme.SP_XS
        if state == "partial" and row.kind == "context":
            picked, total = view.partial_count(
                self.sidebar.selection, self.sidebar.rows, row.context
            )
            note = f"{picked}/{total}"
            nw = fm.horizontalAdvance(note)
            p.setPen(theme.color("gold_hi"))
            p.drawText(
                QRect(right - nw, rect.top(), nw, rect.height()), Qt.AlignmentFlag.AlignCenter, note
            )
            right -= nw + theme.SP_XS
        return right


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


class ContextSidebar(QTreeView):
    """All, Global, then each context with its mods; owns the selection."""

    selection_changed = pyqtSignal()
    hide_requested = pyqtSignal(str)  # a context whose eye was toggled

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("contextSidebar")
        self.setModel(QStandardItemModel(self))
        self.setItemDelegate(SidebarDelegate(self))
        self.setHeaderHidden(True)
        self.setIndentation(0)
        self.setRootIsDecorated(False)
        self.setExpandsOnDoubleClick(False)
        self.setUniformRowHeights(True)
        self.setMouseTracking(True)
        self.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.setSelectionMode(QAbstractItemView.SelectionMode.NoSelection)
        self.rows: list[view.TreeRow] = []
        self.selection = view.EMPTY_SELECTION
        self.anchor: view.Key | None = None
        self.folded: set[str] = set()  # contexts the user collapsed
        self.expanded.connect(lambda i: self.folded.discard(i.data(ROW_ROLE).context))
        self.collapsed.connect(lambda i: self.folded.add(i.data(ROW_ROLE).context))
        self.setContextMenuPolicy(Qt.ContextMenuPolicy.ActionsContextMenu)
        self.addAction("Expand All").triggered.connect(lambda: self._expand_contexts(True))
        self.addAction("Collapse All").triggered.connect(lambda: self._expand_contexts(False))

    def _expand_contexts(self, expanded: bool) -> None:
        """Use the same signals as individual folds and keep focus on a visible row."""
        parent = self.currentIndex().parent()
        if not expanded and parent.isValid():
            self.setCurrentIndex(parent)
        model = self.model()
        for i in range(model.rowCount()):
            index = model.index(i, 0)
            if index.data(ROW_ROLE).kind == "context":
                self.setExpanded(index, expanded)

    # ---- state ---------------------------------------------------------------

    def state_of(self, row: view.TreeRow) -> str:
        """ "whole", "partial" or "none" for painting a row."""
        s = self.selection
        if row.kind == "all":
            return "whole" if not (s.wholes or s.mods) else "none"
        if row.kind == "context":
            return view.context_state(s, self.rows, row.context)
        return "whole" if row.context in s.wholes or (row.context, row.mod) in s.mods else "none"

    def set_rows(self, rows: list[view.TreeRow]) -> None:
        """Rebuild after a scan or a hide; the selection survives what still exists."""
        sel = view.reconcile(self.selection, rows)
        for r in rows:
            if r.kind == "context" and r.hidden:
                sel = view.hide_context(sel, r.context)
        self.selection = sel
        live = {r.key for r in rows if not r.hidden}
        if self.anchor not in live:
            self.anchor = None
        keep = self.current_key()
        self.rows = rows
        model: QStandardItemModel = self.model()
        model.clear()
        for r in rows:
            item = QStandardItem()
            item.setData(r, ROW_ROLE)
            item.setText(
                r.mod if r.kind == "mod" else r.context
            )  # accessible name; the delegate paints its own
            item.setFlags(Qt.ItemFlag.ItemIsEnabled)
            if r.kind == "context":
                item.setToolTip(
                    f"{r.context}: click the eye to {'show' if r.hidden else 'hide'} (H)"
                )
                top = item
                model.appendRow(item)
            elif r.kind == "mod":
                item.setToolTip(f"{r.mod} ({r.context})")
                top.appendRow(item)
            else:
                item.setToolTip("All binds")
                model.appendRow(item)
        self.blockSignals(True)
        for i in range(model.rowCount()):
            idx = model.index(i, 0)
            row = idx.data(ROW_ROLE)
            if row.kind == "context":
                self.setExpanded(idx, row.context not in self.folded)
        self.blockSignals(False)
        self.set_current_key(keep if keep in {r.key for r in rows} else view.ALL_KEY)
        self.viewport().update()

    def current_key(self) -> view.Key | None:
        row = self.currentIndex().data(ROW_ROLE) if self.currentIndex().isValid() else None
        return row.key if row else None

    def set_current_key(self, key: view.Key) -> None:
        for idx in self._indexes():
            if idx.data(ROW_ROLE).key == key:
                self.setCurrentIndex(idx)
                return

    def _indexes(self):
        model = self.model()
        for i in range(model.rowCount()):
            top = model.index(i, 0)
            yield top
            for j in range(model.rowCount(top)):
                yield model.index(j, 0, top)

    # ---- input ---------------------------------------------------------------

    def select(self, key: view.Key, *, ctrl: bool = False, shift: bool = False) -> None:
        """Click a row by key, as the mouse does: plain, ctrl or shift."""
        sel, anchor = view.click(
            self.selection,
            self.anchor,
            key,
            self.rows,
            ctrl=ctrl,
            shift=shift,
            collapsed=self.folded,
        )
        changed = sel != self.selection
        self.selection, self.anchor = sel, anchor
        self.viewport().update()
        if changed:
            self.selection_changed.emit()

    def mousePressEvent(self, e) -> None:
        index = self.indexAt(e.position().toPoint())
        if e.button() != Qt.MouseButton.LeftButton or not index.isValid():
            return
        row: view.TreeRow = index.data(ROW_ROLE)
        rect = self.visualRect(index)
        pos = e.position().toPoint()
        self.setCurrentIndex(index)
        if row.kind == "context" and eye_rect(rect).contains(pos):
            self.hide_requested.emit(row.context)
        elif row.kind == "context" and pos.x() < rect.left() + TEXT_X:
            self.setExpanded(index, not self.isExpanded(index))
        else:
            mods = e.modifiers()
            self.select(
                row.key,
                ctrl=bool(mods & Qt.KeyboardModifier.ControlModifier),
                shift=bool(mods & Qt.KeyboardModifier.ShiftModifier),
            )

    def mouseDoubleClickEvent(self, e) -> None:
        self.mousePressEvent(e)  # a fast second click on the eye must still count

    def keyPressEvent(self, e) -> None:
        """H toggles the context. Enter and Space change the selection."""
        row = self.currentIndex().data(ROW_ROLE) if self.currentIndex().isValid() else None
        if row is not None and e.key() == Qt.Key.Key_H and row.kind != "all":
            self.hide_requested.emit(row.context)
        elif row is not None and e.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_Space):
            mods = e.modifiers()
            space = e.key() == Qt.Key.Key_Space  # Space toggles, Enter replaces
            self.select(
                row.key,
                ctrl=space or bool(mods & Qt.KeyboardModifier.ControlModifier),
                shift=bool(mods & Qt.KeyboardModifier.ShiftModifier),
            )
        else:
            super().keyPressEvent(e)
