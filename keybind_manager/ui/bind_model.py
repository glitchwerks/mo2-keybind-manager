"""The bind tree: a QStandardItemModel rebuilt from view.group(), and its delegate.

Filtering, grouping and sorting happen in ``view`` (Qt-free); a rebuild is a
few milliseconds even for thousands of binds, so the model stays dumb.
"""

from __future__ import annotations

from dataclasses import dataclass

from PyQt6.QtCore import QModelIndex, QPointF, QRectF, QSize, Qt
from PyQt6.QtGui import QFont, QFontMetrics, QStandardItem, QStandardItemModel
from PyQt6.QtWidgets import QStyle, QStyledItemDelegate, QStyleOptionViewItem

from .. import view
from ..model import Keybind, ScanResult, Severity
from . import theme
from .paint import paint_chord, paint_icon

KIND_ROLE = Qt.ItemDataRole.UserRole + 1  # "group" or "bind"
ID_ROLE = Qt.ItemDataRole.UserRole + 2  # bind id on every cell of a bind row

COL_SEVERITY, COL_KEY, COL_MOD, COL_ACTION, COL_CONTEXT, COL_SOURCE, COL_SET_IN, COL_OPEN = range(8)


@dataclass(frozen=True)
class RowView:
    severity: Severity | None
    modifiers: list[str]
    key: str
    code: str
    note: str  # modifier warning line under the key caps
    bound: bool
    set_in: str
    set_in_gold: bool
    context_known: bool
    modifier_tip: str  # tooltip on the key cell: combos that use this key as modifier
    can_open: bool


def row_view(b: Keybind, result: ScanResult) -> RowView:
    mods, key = view.key_parts(b)
    return RowView(
        view.row_severity(b, result),
        mods,
        key,
        view.code_text(b),
        view.modifier_note(b, result),
        b.chord is not None,
        view.set_in_text(b),
        view.set_in_text(b) == "Overwrite",
        b.context_known,
        view.modifier_tip(b, result),
        b.source.can_open,
    )


class BindModel(QStandardItemModel):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.rows: dict[int, RowView] = {}
        self.groups: dict[int, view.Group] = {}  # top-level row -> group
        self.setHorizontalHeaderLabels(list(view.COLUMNS))

    def set_sort(self, column: int, descending: bool) -> None:
        """Show the sort arrow in the header label, as the mockup does."""
        for col, name in enumerate(view.COLUMNS):
            arrow = (" ▼" if descending else " ▲") if col == column else ""
            self.setHeaderData(col, Qt.Orientation.Horizontal, name + arrow)

    def rebuild(self, groups: list[view.Group], result: ScanResult) -> None:
        self.beginResetModel()
        self.blockSignals(True)
        self.removeRows(0, self.rowCount())
        self.rows, self.groups = {}, {}
        root = self.invisibleRootItem()
        for g in groups:
            parent = root
            if g.title:
                head = QStandardItem(g.title)
                head.setData("group", KIND_ROLE)
                head.setEditable(False)
                head.setData(g.accessible_text, Qt.ItemDataRole.AccessibleTextRole)
                head.setToolTip(g.tooltip)
                self.groups[root.rowCount()] = g
                root.appendRow([head] + [self._blank() for _ in view.COLUMNS[1:]])
                parent = head
            for b in g.binds:
                self.rows[b.id] = row_view(b, result)
                parent.appendRow(self._bind_row(b, self.rows[b.id]))
        self.blockSignals(False)
        self.endResetModel()

    @staticmethod
    def _blank() -> QStandardItem:
        item = QStandardItem()
        item.setEditable(False)
        item.setData("group", KIND_ROLE)
        return item

    @staticmethod
    def _bind_row(b: Keybind, rv: RowView) -> list[QStandardItem]:
        texts = [
            "",
            view.key_text(b),
            b.mod,
            b.action,
            view.context_text(b),
            b.source.kind,
            rv.set_in,
            "",
        ]
        tips = {
            COL_SEVERITY: rv.modifier_tip
            or (rv.severity.name.replace("_", " ").capitalize() if rv.severity else ""),
            COL_KEY: rv.modifier_tip,
            COL_CONTEXT: view.context_tip(b),
            COL_SET_IN: b.status.value,
            COL_SOURCE: b.source.vfs_path,
            COL_OPEN: "Open source file" if rv.can_open else "",
        }
        row = []
        for col, text in enumerate(texts):
            item = QStandardItem(text)
            item.setEditable(False)
            item.setData("bind", KIND_ROLE)
            item.setData(b.id, ID_ROLE)
            if tips.get(col):
                item.setToolTip(tips[col])
            row.append(item)
        return row


class BindDelegate(QStyledItemDelegate):
    """Paints every cell: header bands, severity icons, key caps, badges."""

    ROW_H = 36
    NOTE_H = 52
    HEAD_H = 36
    CHIP_H = 20
    CODE_GAP = 6
    MIN_KEY_WIDTH = 140

    @classmethod
    def key_width(cls, result: ScanResult) -> int:
        """Measure the full scan once so filtering cannot resize the column."""
        metrics = QFontMetrics(theme.font(theme.BODY, theme.FS_XS))
        width = cls.MIN_KEY_WIDTH
        for bind in result.binds:
            mods, key = view.key_parts(bind)
            end = paint_chord(
                None,
                0,
                0,
                mods,
                key,
                big=False,
                key_fg=theme.color("bone"),
                key_border=theme.color("line_hi"),
            )
            code = metrics.horizontalAdvance(view.code_text(bind))
            note = metrics.horizontalAdvance(view.modifier_note(bind, result))
            width = max(width, 2 * theme.SP_S + max(int(end) + cls.CODE_GAP + code, note))
        return width

    def sizeHint(self, option, index):
        if index.data(KIND_ROLE) == "group":
            return QSize(option.rect.width(), self.HEAD_H)
        rv = index.model().rows.get(index.data(ID_ROLE))
        return QSize(option.rect.width(), self.NOTE_H if rv and rv.note else self.ROW_H)

    def paint(self, p, option: QStyleOptionViewItem, index: QModelIndex):
        model = index.model()
        if index.data(KIND_ROLE) == "group":
            if index.column() == 0 and not index.parent().isValid():
                self._paint_group(p, option, model.groups.get(index.row()), index)
            return
        rv = model.rows.get(index.data(ID_ROLE))
        if rv is None:
            return
        r = QRectF(option.rect)
        selected = bool(option.state & QStyle.StateFlag.State_Selected)
        hover = bool(option.state & QStyle.StateFlag.State_MouseOver)
        tint = theme.SEVERITY.get(rv.severity, (None,) * 4)[3]
        p.save()
        if selected:
            p.fillRect(r, theme.color("select"))
        elif hover:
            p.fillRect(r, theme.color("hover"))
        elif tint:
            p.fillRect(r, theme.color(tint))
        p.setPen(theme.color("row_line"))
        p.drawLine(r.bottomLeft(), r.bottomRight())
        col = index.column()
        if selected:
            self._paint_selection(p, option, r, col)
        p.setClipRect(option.rect)  # a narrowed column must not paint into the next
        conflict = rv.severity is Severity.CONFLICT
        mid = (self.ROW_H - 14) / 2
        if col == COL_SEVERITY and rv.severity:
            name = theme.ICONS[rv.severity]
            paint_icon(
                p,
                QRectF(r.left() + theme.GUTTER, r.top() + mid, 14, 14),
                name,
                theme.color(theme.SEVERITY[rv.severity][0]),
            )
        elif col == COL_KEY:
            key_fg = theme.color("ember" if conflict else "bone" if rv.bound else "mute")
            border = theme.color("ember_border" if conflict else "line_hi")
            top = r.top() + (self.ROW_H - self.CHIP_H) / 2
            end = paint_chord(
                p,
                r.left() + theme.SP_S,
                top,
                rv.modifiers,
                rv.key,
                big=False,
                key_fg=key_fg,
                key_border=border,
            )
            p.setPen(theme.color("mute"))
            p.setFont(theme.font(theme.BODY, theme.FS_XS))
            code_x = end + self.CODE_GAP
            p.drawText(
                QRectF(code_x, top, max(0.0, r.right() - code_x), self.CHIP_H),
                Qt.AlignmentFlag.AlignVCenter,
                rv.code,
            )
            if rv.note:
                p.setPen(theme.color("stamina_note"))
                p.drawText(
                    QRectF(
                        r.left() + theme.SP_S, r.top() + self.ROW_H - 4, r.width() - theme.SP_L, 16
                    ),
                    Qt.AlignmentFlag.AlignVCenter,
                    rv.note,
                )
        elif col == COL_SET_IN:
            f = theme.font(theme.BODY, theme.FS_XS)
            w = QFontMetrics(f).horizontalAdvance(rv.set_in) + 2 * theme.SP_S
            badge = QRectF(
                r.left() + theme.SP_S, r.top() + (self.ROW_H - self.CHIP_H) / 2, w, self.CHIP_H
            )
            p.setRenderHint(p.RenderHint.Antialiasing)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(theme.color("badge_gold" if rv.set_in_gold else "raised"))
            p.drawRoundedRect(badge, theme.RADIUS, theme.RADIUS)
            p.setPen(theme.color("gold_hi" if rv.set_in_gold else "dim"))
            p.setFont(f)
            p.drawText(badge, Qt.AlignmentFlag.AlignCenter, rv.set_in)
        elif col == COL_OPEN and rv.can_open:
            box = QRectF(r.left() + 6, r.top() + (self.ROW_H - 28) / 2, 28, 28)
            p.setRenderHint(p.RenderHint.Antialiasing)
            p.setPen(theme.color("gold_lo" if selected else "line_hi"))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawRoundedRect(box.adjusted(0.5, 0.5, -0.5, -0.5), theme.RADIUS, theme.RADIUS)
            paint_icon(p, box.adjusted(6, 6, -6, -6), "open", theme.color("gold"))
        else:
            fg = (
                "bone"
                if col == COL_MOD or (col == COL_ACTION and rv.bound)
                else (
                    "mute"
                    if col == COL_ACTION or (col == COL_CONTEXT and not rv.context_known)
                    else "dim"
                )
            )
            p.setPen(theme.color(fg))
            p.setFont(theme.font(theme.BODY, theme.FS_SM))
            text_rect = QRectF(
                r.left() + theme.SP_S, r.top(), r.width() - 2 * theme.SP_S, self.ROW_H
            )
            text = QFontMetrics(p.font()).elidedText(
                index.data() or "", Qt.TextElideMode.ElideRight, int(text_rect.width())
            )
            p.drawText(text_rect, Qt.AlignmentFlag.AlignVCenter, text)
        p.restore()

    @staticmethod
    def _paint_selection(p, option, r: QRectF, col: int) -> None:
        """Selected row: a gold bar on the left edge; a gold outline while the table has focus."""
        focused = option.widget is not None and option.widget.hasFocus()
        edge = theme.color("gold_hi" if focused else "gold_lo")
        if focused:
            p.setPen(edge)
            p.drawLine(QPointF(r.left(), r.top() + 0.5), QPointF(r.right(), r.top() + 0.5))
            p.drawLine(QPointF(r.left(), r.bottom() - 0.5), QPointF(r.right(), r.bottom() - 0.5))
            if col == COL_OPEN:
                p.drawLine(QPointF(r.right() - 0.5, r.top()), QPointF(r.right() - 0.5, r.bottom()))
        if col == COL_SEVERITY:
            p.fillRect(QRectF(r.left(), r.top(), theme.SP_XS, r.height()), edge)

    def _paint_group(self, p, option, g: view.Group | None, index: QModelIndex):
        if g is None:
            return
        _, bg, fg, _ = theme.SEVERITY.get(g.severity, (None, "head", "soft", None))
        r = QRectF(option.rect)
        conflict = g.severity is Severity.CONFLICT
        if conflict:
            bg = "ember_head"
        p.save()
        p.fillRect(r, theme.color(bg))
        p.setPen(theme.color("ember_border" if conflict else "line"))
        p.drawLine(r.bottomLeft(), r.bottomRight())
        if conflict:
            p.fillRect(QRectF(r.left(), r.top(), theme.SP_XS, r.height()), theme.color("ember"))
        x = r.left() + theme.SP_S
        icon_y = r.top() + (r.height() - 16) / 2
        expanded = self.parent().isExpanded(index)
        paint_icon(
            p,
            QRectF(x, icon_y, 16, 16),
            "chevron_down" if expanded else "chevron_right",
            theme.color(fg),
        )
        x += 16 + theme.SP_S
        if conflict:
            paint_icon(
                p,
                QRectF(x, icon_y, 16, 16),
                "conflict",
                theme.color("ember"),
            )
            x += 16 + theme.SP_S
        if g.device:
            paint_icon(p, QRectF(x, icon_y, 16, 16), g.device.lower(), theme.color(fg))
            x += 16 + theme.SP_S

        title_font = theme.font(theme.HEADING, theme.FS_MD, QFont.Weight.Bold, spacing=6)
        sub_font = theme.font(theme.BODY, theme.FS_SM)
        sub_width = QFontMetrics(sub_font).horizontalAdvance(g.sub) + 2
        right = min(r.right(), self.parent().viewport().rect().right()) - theme.SP_S
        title_metrics = QFontMetrics(title_font)
        title = title_metrics.elidedText(
            g.title, Qt.TextElideMode.ElideRight, int(max(0, right - x - sub_width - theme.SP_M))
        )
        tw = title_metrics.horizontalAdvance(title) + 2
        p.setFont(title_font)
        p.setPen(theme.color(fg))
        p.drawText(QRectF(x, r.top(), tw, r.height()), Qt.AlignmentFlag.AlignVCenter, title)
        x += tw + theme.SP_M
        p.setFont(sub_font)
        sub_color = theme.color(fg)
        sub_color.setAlphaF(theme.SUB_ALPHA)
        p.setPen(sub_color)
        p.drawText(QRectF(x, r.top(), sub_width, r.height()), Qt.AlignmentFlag.AlignVCenter, g.sub)
        if option.state & QStyle.StateFlag.State_Selected:
            p.setPen(theme.color("gold_hi"))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawRect(r.adjusted(0.5, 0.5, -0.5, -0.5))
        p.restore()
