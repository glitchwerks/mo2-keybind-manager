"""The bind tree: a QStandardItemModel rebuilt from view.group(), and its delegate.

Filtering, grouping and sorting happen in ``view`` (Qt-free); a rebuild is a
few milliseconds even for thousands of binds, so the model stays dumb.
"""
from __future__ import annotations

from dataclasses import dataclass

from PyQt6.QtCore import QModelIndex, QRectF, QSize, Qt
from PyQt6.QtGui import QFont, QFontMetrics, QStandardItem, QStandardItemModel
from PyQt6.QtWidgets import QStyle, QStyledItemDelegate, QStyleOptionViewItem

from .. import view
from ..model import Keybind, ScanResult, Severity
from . import theme
from .paint import paint_chord, paint_icon

KIND_ROLE = Qt.ItemDataRole.UserRole + 1     # "group" or "bind"
ID_ROLE = Qt.ItemDataRole.UserRole + 2       # bind id on every cell of a bind row
GROUP_ROLE = Qt.ItemDataRole.UserRole + 3    # the view.Group on a header's first cell
DEPTH_ROLE = Qt.ItemDataRole.UserRole + 4    # 0 = top-level header, 1 = nested

COL_SEVERITY, COL_KEY, COL_MOD, COL_ACTION, COL_CONTEXT, COL_SOURCE, COL_SET_IN, COL_OPEN = \
    range(8)


@dataclass(frozen=True)
class RowView:
    severity: Severity | None
    modifiers: list[str]
    key: str
    code: str
    note: str               # modifier warning line under the key caps
    bound: bool
    set_in: str
    set_in_gold: bool
    context_known: bool


def row_view(b: Keybind, result: ScanResult) -> RowView:
    mods, key = view.key_parts(b)
    return RowView(view.row_severity(b, result), mods, key, view.code_text(b),
                   view.modifier_note(b, result), b.chord is not None, view.set_in_text(b),
                   view.set_in_text(b) == "Overwrite", b.context_known)


class BindModel(QStandardItemModel):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.rows: dict[int, RowView] = {}
        self.heads: list[QStandardItem] = []        # every header's first cell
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
        self.rows, self.heads = {}, []
        for g in groups:
            self._add(self.invisibleRootItem(), g, 0, result)
        self.blockSignals(False)
        self.endResetModel()

    def _add(self, parent: QStandardItem, g: view.Group, depth: int, result: ScanResult):
        if g.title:
            head = QStandardItem(g.title)
            head.setData("group", KIND_ROLE)
            head.setData(g, GROUP_ROLE)
            head.setData(depth, DEPTH_ROLE)
            head.setEditable(False)
            head.setToolTip(g.sub)
            self.heads.append(head)
            parent.appendRow([head] + [self._blank() for _ in view.COLUMNS[1:]])
            parent, depth = head, depth + 1
        for child in g.children:
            self._add(parent, child, depth, result)
        if not g.children:
            for b in g.binds:
                self.rows[b.id] = row_view(b, result)
                parent.appendRow(self._bind_row(b, self.rows[b.id]))

    @staticmethod
    def _blank() -> QStandardItem:
        item = QStandardItem()
        item.setEditable(False)
        item.setData("group", KIND_ROLE)
        return item

    @staticmethod
    def _bind_row(b: Keybind, rv: RowView) -> list[QStandardItem]:
        texts = ["", view.key_text(b), b.mod, b.action, view.context_text(b), b.source.kind,
                 rv.set_in, ""]
        tips = {
            COL_SEVERITY: rv.severity.name.replace("_", " ").capitalize() if rv.severity else "",
            COL_CONTEXT: "" if b.context_known else
                "Mod files don't record where a key works; Gameplay is assumed.",
            COL_SET_IN: b.status.value,
            COL_SOURCE: b.source.vfs_path,
            COL_OPEN: "Open source file",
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

    ROW_H = 34
    NOTE_H = 50
    HEAD_H = 36

    def sizeHint(self, option, index):
        if index.data(KIND_ROLE) == "group":
            return QSize(option.rect.width(), self.HEAD_H)
        rv = index.model().rows.get(index.data(ID_ROLE))
        return QSize(option.rect.width(), self.NOTE_H if rv and rv.note else self.ROW_H)

    def paint(self, p, option: QStyleOptionViewItem, index: QModelIndex):
        model = index.model()
        if index.data(KIND_ROLE) == "group":
            if index.column() == 0:
                self._paint_group(p, option, index.data(GROUP_ROLE),
                                  index.data(DEPTH_ROLE) or 0)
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
        p.setClipRect(option.rect)          # a narrowed column must not paint into the next
        col = index.column()
        conflict = rv.severity is Severity.CONFLICT
        if col == COL_SEVERITY and rv.severity:
            name = theme.ICONS[rv.severity]
            paint_icon(p, QRectF(r.left() + 12, r.top() + (self.ROW_H - 14) / 2, 14, 14), name,
                       theme.color(theme.SEVERITY[rv.severity][0]))
        elif col == COL_KEY:
            key_fg = theme.color("ember" if conflict else "bone" if rv.bound else "mute")
            border = theme.color("ember_border" if conflict else "line_hi")
            end = paint_chord(p, r.left() + 8, r.top() + 7, rv.modifiers, rv.key, big=False,
                              key_fg=key_fg, key_border=border)
            p.setPen(theme.color("mute"))
            p.setFont(theme.font(theme.BODY, 11))
            p.drawText(QRectF(end + 5, r.top() + 7, max(0.0, r.right() - end - 5), 20),
                       Qt.AlignmentFlag.AlignVCenter, rv.code)
            if rv.note:
                p.setPen(theme.color("stamina_note"))
                p.drawText(QRectF(r.left() + 8, r.top() + 30, r.width() - 10, 16),
                           Qt.AlignmentFlag.AlignVCenter, rv.note)
        elif col == COL_SET_IN:
            f = theme.font(theme.BODY, 11)
            w = QFontMetrics(f).horizontalAdvance(rv.set_in) + 12
            badge = QRectF(r.left() + 8, r.top() + (self.ROW_H - 18) / 2, w, 18)
            p.setRenderHint(p.RenderHint.Antialiasing)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(theme.color("badge_gold" if rv.set_in_gold else "raised"))
            p.drawRoundedRect(badge, 4, 4)
            p.setPen(theme.color("gold_hi" if rv.set_in_gold else "dim"))
            p.setFont(f)
            p.drawText(badge, Qt.AlignmentFlag.AlignCenter, rv.set_in)
        elif col == COL_OPEN:
            box = QRectF(r.left() + 6, r.top() + (self.ROW_H - 26) / 2, 26, 26)
            p.setRenderHint(p.RenderHint.Antialiasing)
            p.setPen(theme.color("line_hi"))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawRoundedRect(box.adjusted(0.5, 0.5, -0.5, -0.5), 4, 4)
            paint_icon(p, box.adjusted(6, 6, -6, -6), "open", theme.color("gold"))
        else:
            fg = "bone" if col == COL_MOD or (col == COL_ACTION and rv.bound) else (
                "mute" if col == COL_ACTION or (col == COL_CONTEXT and not rv.context_known)
                else "dim")
            p.setPen(theme.color(fg))
            p.setFont(theme.font(theme.BODY, 13))
            text_rect = QRectF(r.left() + 8, r.top(), r.width() - 16, self.ROW_H)
            text = QFontMetrics(p.font()).elidedText(index.data() or "", Qt.TextElideMode.ElideRight,
                                                     int(text_rect.width()))
            p.drawText(text_rect, Qt.AlignmentFlag.AlignVCenter, text)
        p.restore()

    def _paint_group(self, p, option, g: view.Group | None, depth: int = 0):
        """A header band; a context header over nested groups gets a gold rule
        on its left, a nested header is indented."""
        if g is None:
            return
        _, bg, fg, _ = theme.SEVERITY.get(g.severity, (None, "head", "soft", None))
        r = QRectF(option.rect)
        outer = bool(g.children)
        p.save()
        p.fillRect(r, theme.color(bg))
        p.setPen(theme.color("line"))
        p.drawLine(r.bottomLeft(), r.bottomRight())
        if outer:
            p.fillRect(QRectF(r.left(), r.top(), 4, r.height()), theme.color("gold"))
        x = r.left() + 16 + 22 * depth
        if g.severity is Severity.CONFLICT:
            paint_icon(p, QRectF(x, r.top() + (r.height() - 15) / 2, 15, 15), "conflict",
                       theme.color("ember"))
            x += 25
        title_font = theme.font(theme.HEADING, 16 if outer else 14 - depth, QFont.Weight.Bold,
                                spacing=6)
        p.setFont(title_font)
        p.setPen(theme.color(fg))
        tw = QFontMetrics(title_font).horizontalAdvance(g.title)
        p.drawText(QRectF(x, r.top(), tw + 2, r.height()), Qt.AlignmentFlag.AlignVCenter, g.title)
        x += tw + 12
        sub_font = theme.font(theme.BODY, 13)
        p.setFont(sub_font)
        sub_color = theme.color(fg)
        sub_color.setAlphaF(0.85)
        p.setPen(sub_color)
        sub = QFontMetrics(sub_font).elidedText(g.sub, Qt.TextElideMode.ElideRight,
                                                int(max(0.0, r.right() - x - 12)))
        p.drawText(QRectF(x, r.top(), r.right() - x, r.height()), Qt.AlignmentFlag.AlignVCenter, sub)
        p.restore()
