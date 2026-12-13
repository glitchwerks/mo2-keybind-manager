"""Small widgets from the mockup: divider, segmented control, key caps, detail pane."""
from __future__ import annotations

from PyQt6.QtCore import QPointF, QRect, QRectF, QSize, Qt, pyqtSignal
from PyQt6.QtGui import QFont, QPainter, QPen
from PyQt6.QtWidgets import (QButtonGroup, QFrame, QGridLayout, QHBoxLayout, QLabel,
                             QLineEdit, QListWidget, QListWidgetItem, QPushButton, QScrollArea,
                             QSizePolicy, QTreeWidget, QTreeWidgetItem, QVBoxLayout,
                             QWidget)

from .. import view
from ..model import Severity
from . import theme
from .paint import paint_chord


class DiamondDivider(QWidget):
    """Two rules and a gold diamond between them."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedHeight(12)

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        mid_x, mid_y = self.width() / 2, self.height() / 2
        p.setPen(QPen(theme.color("rule"), 1))
        p.drawLine(QPointF(0, mid_y), QPointF(mid_x - 10, mid_y))
        p.drawLine(QPointF(mid_x + 10, mid_y), QPointF(self.width(), mid_y))
        p.setPen(QPen(theme.color("gold"), 1))
        p.translate(mid_x, mid_y)
        p.rotate(45)
        p.drawRect(QRectF(-3.5, -3.5, 7, 7))
        p.end()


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


class KeyCaps(QWidget):
    """The detail pane's large key caps."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._mods, self._key, self._conflict, self._bound = [], "", False, True
        self.setFixedHeight(32)
        self.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)

    def set_chord(self, mods, key, conflict: bool, bound: bool):
        self._mods, self._key, self._conflict, self._bound = mods, key, conflict, bound
        width = paint_chord(None, 0, 0, mods, key, big=True, key_fg=theme.color("bone"),
                            key_border=theme.color("line_hi")) if key else 0
        self.setFixedWidth(int(width) + 2)
        self.setVisible(bool(key))      # an empty caps box would indent the name
        self.update()

    def sizeHint(self):
        return QSize(self.width(), 32)

    def paintEvent(self, _):
        if not self._key:
            return
        p = QPainter(self)
        fg = "ember" if self._conflict else "bone" if self._bound else "mute"
        paint_chord(p, 0, 1, self._mods, self._key, big=True, key_fg=theme.color(fg),
                    key_border=theme.color("ember_border" if self._conflict else "line_hi"))
        p.end()


def _label(text: str = "", name: str = "", wrap: bool = False) -> QLabel:
    lbl = QLabel(text)
    if name:
        lbl.setObjectName(name)
    lbl.setWordWrap(wrap)
    lbl.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
    return lbl


TONES = {Severity.CONFLICT: "conflict", Severity.OVERLAP: "overlap",
         Severity.MODIFIER_WARNING: "modifier"}


class JumpRow(QLabel):
    """A wrapped line in the detail pane that selects the bind it names."""

    clicked = pyqtSignal()

    def __init__(self, text: str, parent=None):
        super().__init__(text, parent)
        self.setObjectName("jumpRow")
        self.setWordWrap(True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setToolTip("Select this bind")

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self.clicked.emit()
        super().mouseReleaseEvent(event)


class DetailPane(QFrame):
    """Selected bind: caps, callouts, key/value grid, layers, path and actions."""

    open_requested = pyqtSignal()
    folder_requested = pyqtSignal()
    copy_requested = pyqtSignal()
    jump_requested = pyqtSignal(int)      # bind id of a "Used as modifier in" row

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("detail")
        self.setFixedWidth(340)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        outer.addWidget(scroll)
        body = QWidget()
        scroll.setWidget(body)
        lay = QVBoxLayout(body)
        lay.setContentsMargins(theme.SP_L, theme.SP_L, theme.SP_L, theme.SP_L)
        lay.setSpacing(theme.SP_M)

        head = _label("SELECTED BIND", "detailHead")
        head.setFont(theme.font(theme.HEADING, theme.FS_XS, QFont.Weight.Bold, spacing=12))
        lay.addWidget(head)

        top = QHBoxLayout()
        top.setSpacing(theme.SP_M)
        self.caps = KeyCaps()
        top.addWidget(self.caps, 0, Qt.AlignmentFlag.AlignVCenter)
        names = QVBoxLayout()
        names.setSpacing(theme.SP_XS)
        self.action = _label(name="actionName", wrap=True)
        self.mod = _label(name="muted", wrap=True)
        names.addWidget(self.action)
        names.addWidget(self.mod)
        top.addLayout(names, 1)
        lay.addLayout(top)

        self.callouts = QVBoxLayout()
        self.callouts.setSpacing(theme.SP_S)
        lay.addLayout(self.callouts)

        self.grid = QGridLayout()
        self.grid.setHorizontalSpacing(theme.SP_M)
        self.grid.setVerticalSpacing(theme.SP_S)
        self.grid.setColumnMinimumWidth(0, 88)
        self.grid.setColumnStretch(1, 1)
        lay.addLayout(self.grid)

        self.layers = _label(name="muted", wrap=True)
        lay.addWidget(self.layers)

        self.path_caption = _label(name="caption")
        lay.addWidget(self.path_caption)
        self.path = QLineEdit()
        self.path.setObjectName("path")
        self.path.setReadOnly(True)
        lay.addWidget(self.path)

        self.open_btn = QPushButton("Open source file")
        self.open_btn.setObjectName("primary")
        self.open_btn.clicked.connect(self.open_requested)
        lay.addWidget(self.open_btn)
        row = QHBoxLayout()
        row.setSpacing(theme.SP_S)
        self.folder_btn = QPushButton("Show in folder")
        self.folder_btn.setObjectName("small")
        self.folder_btn.clicked.connect(self.folder_requested)
        self.copy_btn = QPushButton("Copy path")
        self.copy_btn.setObjectName("small")
        self.copy_btn.clicked.connect(self.copy_requested)
        row.addWidget(self.folder_btn)
        row.addWidget(self.copy_btn)
        lay.addLayout(row)
        self.notice = _label(name="notice", wrap=True)
        self.notice.hide()
        lay.addWidget(self.notice)

        lay.addStretch(1)
        reserved = QFrame()
        reserved.setObjectName("reserved")
        rl = QVBoxLayout(reserved)
        rl.setContentsMargins(theme.SP_M, theme.SP_M, theme.SP_M, theme.SP_M)
        rl.setSpacing(theme.SP_S)
        cap = _label("Reserved for editing (stretch)", "caption")
        rl.addWidget(cap)
        change = QPushButton("Change key…")
        change.setEnabled(False)
        rl.addWidget(change)
        lay.addWidget(reserved)
        self.show_detail(None)

    def show_notice(self, text: str) -> None:
        self.notice.setText(text)
        self.notice.setVisible(bool(text))

    def _clear(self, layout):
        while layout.count():
            w = layout.takeAt(0).widget()
            if w is not None:
                w.setParent(None)
                w.deleteLater()

    def _callout(self, tone: str, title: str, lines: list[str], footnote: str = ""):
        colors = {"conflict": "ember", "overlap": "magicka", "modifier": "stamina",
                  "muted": "dim"}
        html = f"<b style='color:{theme.PALETTE[colors[tone]]}'>{_esc(title)}</b>"
        html += "".join(f"<br>{_esc(line)}" for line in lines)
        if footnote:
            note_color = theme.PALETTE["magicka_note"]
            html += f"<br><span style='color:{note_color}'>{_esc(footnote)}</span>"
        lbl = _label(html, "callout", wrap=True)
        lbl.setTextFormat(Qt.TextFormat.RichText)
        lbl.setProperty("tone", tone)
        self.callouts.addWidget(lbl)

    def _jump_list(self, title: str, rows: list[tuple[int, str]]):
        """A Modifier warning callout whose rows select the combo they name."""
        box = QFrame()
        box.setObjectName("callout")
        box.setProperty("tone", "modifier")
        lay = QVBoxLayout(box)
        lay.setContentsMargins(theme.SP_M, theme.SP_S, theme.SP_M, theme.SP_S)
        lay.setSpacing(theme.SP_S)
        head = _label(title, "jumpHead")
        lay.addWidget(head)
        for bind_id, text in rows:
            row = JumpRow(text)
            row.clicked.connect(lambda i=bind_id: self.jump_requested.emit(i))
            lay.addWidget(row)
        self.callouts.addWidget(box)

    def show_detail(self, d: view.Detail | None, conflict: bool = False, bound: bool = True):
        self._clear(self.callouts)
        self._clear(self.grid)
        self.show_notice("")
        has = d is not None
        for w in (self.open_btn, self.folder_btn, self.copy_btn):
            w.setEnabled(has and bool(d.path))
        if not has:
            self.caps.set_chord([], "", False, True)
            self.action.setText("No bind selected")
            self.mod.setText("Pick a row to see where its key comes from.")
            self.layers.hide()
            self.path_caption.setText("File on disk")
            self.path.setText("")
            return
        self.caps.set_chord(d.modifiers, d.key, conflict, bound)
        self.action.setText(d.action)
        self.mod.setText(d.mod)
        if d.conflicts:
            self._callout("conflict", "Conflicts with", d.conflicts)
        if d.overlaps:
            self._callout("overlap", "Overlap warning", d.overlaps,
                          "Mods that don't check modifiers fire on the bare key too.")
        if d.modifier_of:
            self._jump_list(f"Used as modifier in ({len(d.modifier_of)})", d.modifier_of)
        for severity, text in d.notes:
            self._callout(TONES.get(severity, "muted"),
                          severity.name.replace("_", " ").capitalize(), [text])
        for row, (k, v) in enumerate(d.grid):
            self.grid.addWidget(_label(k, "gridKey"), row, 0, Qt.AlignmentFlag.AlignTop)
            val = _label(v, wrap=True)
            if k in ("Setting", "Value"):
                val.setObjectName("gridMono")
            self.grid.addWidget(val, row, 1)
        self.layers.setVisible(bool(d.layers))
        self.layers.setText("Overridden copies:\n" + "\n".join(d.layers) if d.layers else "")
        line = f", line {d.line}" if d.line else ""
        self.path_caption.setText(f"File on disk (real path{line})")
        self.path.setText(d.path)
        self.path.setCursorPosition(0)
        self.path.setToolTip(d.path)


def _esc(text: str) -> str:
    return text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


class KeysPopup(QFrame):
    """The Keys button's popup: a tree of key groups and a Modifiers list, each searchable.

    Ticking a box applies at once and the popup stays open. ``changed`` carries the
    checked key labels, the checked modifier names ("shift", "ctrl", "alt", "none") and
    the checked group names. The checks live in ``_keys``, ``_mods`` and ``_groups``, not
    in the items, so a check survives a rebuilt tree and a key the scan no longer has
    (listed under Other with count 0, still filtering). A checked group shows all its
    keys checked; unchecking one of them turns the group off and keeps the others.
    """

    changed = pyqtSignal(frozenset, frozenset, frozenset)

    KEY_W, MOD_W, LIST_H = 200, 140, 280
    MIN_W, MIN_H, MARGIN = 100, 120, 24

    def __init__(self, parent=None):
        super().__init__(parent, Qt.WindowType.Popup)
        self.setObjectName("keysPopup")
        self._keys: set[str] = set()
        self._mods: set[str] = set()
        self._groups: set[str] = set()
        outer = QVBoxLayout(self)
        outer.setContentsMargins(theme.SP_M, theme.SP_M, theme.SP_M, theme.SP_M)
        outer.setSpacing(theme.SP_M)
        lay = QHBoxLayout()
        lay.setSpacing(theme.SP_L)
        outer.addLayout(lay)
        self.key_tree = QTreeWidget()
        self.key_tree.setHeaderHidden(True)
        self.key_tree.itemChanged.connect(self._tree_toggled)
        left, self.key_search = self._column("Keys", self.key_tree, self._search_keys)
        self.modifier_list = QListWidget()
        self.modifier_list.itemChanged.connect(self._modifier_toggled)
        right, self.modifier_search = self._column(
            "Modifiers", self.modifier_list, self._search_modifiers)
        lay.addLayout(left)
        lay.addLayout(right)
        self.key_tree.setFixedSize(self.KEY_W, self.LIST_H)
        self.modifier_list.setFixedSize(self.MOD_W, self.LIST_H)
        self.clear_button = QPushButton("Clear")
        self.clear_button.setObjectName("small")
        self.clear_button.clicked.connect(self.clear)
        outer.addWidget(self.clear_button, 0, Qt.AlignmentFlag.AlignRight)
        self.set_counts([], [(m, 0) for m in view.MODIFIER_CHOICES])

    @staticmethod
    def _column(title: str, widget, search_slot):
        """A heading, search box and list in one layout."""
        col = QVBoxLayout()
        col.setSpacing(theme.SP_S)
        head = QLabel(title)
        head.setObjectName("jumpHead")
        col.addWidget(head)
        search = QLineEdit()
        search.setPlaceholderText("Search")
        search.setClearButtonEnabled(True)
        search.textChanged.connect(search_slot)
        col.addWidget(search)
        widget.setObjectName("filterList")
        widget.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        col.addWidget(widget, 1)
        return col, search

    def fit_to(self, available: QRect) -> None:
        """Shrink the lists so the popup fits ``available``; it never grows past its base.

        Lists are 120-280 px tall and the columns at least 100 px wide; longer lists scroll.
        """
        self.ensurePolished()           # the dialog's stylesheet changes the chrome's size
        hint = self.sizeHint()
        cur_h = self.key_tree.height()
        cur_w = self.key_tree.width() + self.modifier_list.width()
        room_h = available.height() - self.MARGIN - (hint.height() - cur_h)
        room_w = available.width() - self.MARGIN - (hint.width() - cur_w)
        scale = min(1.0, room_w / (self.KEY_W + self.MOD_W))
        self.key_tree.setFixedSize(
            max(self.MIN_W, int(self.KEY_W * scale)), max(self.MIN_H, min(self.LIST_H, room_h)))
        self.modifier_list.setFixedSize(
            max(self.MIN_W, int(self.MOD_W * scale)), self.key_tree.height())
        self.layout().invalidate()
        self.layout().activate()
        self.resize(self.sizeHint())

    # ---- state ---------------------------------------------------------------------

    def checked_keys(self) -> frozenset[str]:
        return frozenset(self._keys)

    def checked_modifiers(self) -> frozenset[str]:
        return frozenset(self._mods)

    def checked_groups(self) -> frozenset[str]:
        return frozenset(self._groups)

    def set_checked(self, keys, modifiers, groups) -> None:
        """Check exactly these keys, modifier names and groups; does not emit ``changed``."""
        self._keys = set(keys)
        self._mods = {m.casefold() for m in modifiers}
        self._groups = set(groups)
        self._show_checks()

    def clear(self) -> None:
        """Uncheck everything and emit ``changed``."""
        self.set_checked((), (), ())
        self._emit()

    def set_counts(self, groups, modifiers) -> None:
        """List groups as [(name, count, [(key label, count), ...])] and the modifiers.

        Checked keys the groups lack are added under Other at 0.
        """
        groups = [(g, n, list(kids)) for g, n, kids in groups]
        listed = {k for _, _, kids in groups for k, _ in kids}
        missing = [(k, 0) for k in sorted(self._keys - listed, key=str.casefold)]
        if missing:
            other = next((g for g in groups if g[0] == "Other"), None)
            if other is None:
                groups.append(("Other", 0, missing))
            else:
                other[2].extend(missing)
        self._fill_tree(groups)
        self._fill_modifiers(modifiers)

    def _fill_tree(self, groups) -> None:
        tree = self.key_tree
        tree.blockSignals(True)
        shape = [(g, [k for k, _ in kids]) for g, _, kids in groups]
        have = [(self._role(tree.topLevelItem(i)),
                 [self._role(tree.topLevelItem(i).child(j))
                  for j in range(tree.topLevelItem(i).childCount())])
                for i in range(tree.topLevelItemCount())]
        if shape != have:                       # same shape keeps the scroll position
            open_groups = {self._role(tree.topLevelItem(i))
                           for i in range(tree.topLevelItemCount())
                           if tree.topLevelItem(i).isExpanded()}
            tree.clear()
            for name, _, kids in groups:
                top = self._item(name)
                tree.addTopLevelItem(top)
                top.setExpanded(name in open_groups)
                for label, _n in kids:
                    top.addChild(self._item(label))
        for i, (name, n, kids) in enumerate(groups):
            top = tree.topLevelItem(i)
            top.setText(0, f"{name}   {n}")
            for j, (label, count) in enumerate(kids):
                top.child(j).setText(0, f"{label}   {count}")
        tree.blockSignals(False)
        self._show_checks()
        self._search_keys(self.key_search.text())

    @staticmethod
    def _item(role: str) -> QTreeWidgetItem:
        item = QTreeWidgetItem()
        item.setData(0, Qt.ItemDataRole.UserRole, role)
        item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
        return item

    @staticmethod
    def _role(item) -> str:
        return item.data(0, Qt.ItemDataRole.UserRole)

    def _fill_modifiers(self, entries) -> None:
        lst = self.modifier_list
        lst.blockSignals(True)
        if [lst.item(i).data(Qt.ItemDataRole.UserRole) for i in range(lst.count())] \
                != [label for label, _ in entries]:
            lst.clear()
            for label, _ in entries:
                item = QListWidgetItem()
                item.setData(Qt.ItemDataRole.UserRole, label)
                item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
                lst.addItem(item)
        for i, (label, n) in enumerate(entries):
            lst.item(i).setText(f"{label}   {n}")
        lst.blockSignals(False)
        self._show_checks()
        self._search_modifiers(self.modifier_search.text())

    def _show_checks(self) -> None:
        """Paint the check boxes from the three sets, without emitting."""
        def state(on: bool) -> Qt.CheckState:
            return Qt.CheckState.Checked if on else Qt.CheckState.Unchecked

        tree = self.key_tree
        tree.blockSignals(True)
        for i in range(tree.topLevelItemCount()):
            top = tree.topLevelItem(i)
            group_on = self._role(top) in self._groups
            kids = [top.child(j) for j in range(top.childCount())]
            for kid in kids:
                kid.setCheckState(0, state(group_on or self._role(kid) in self._keys))
            some = any(k.checkState(0) == Qt.CheckState.Checked for k in kids)
            top.setCheckState(0, state(True) if group_on else
                              Qt.CheckState.PartiallyChecked if some else state(False))
        tree.blockSignals(False)
        lst = self.modifier_list
        lst.blockSignals(True)
        for i in range(lst.count()):
            item = lst.item(i)
            item.setCheckState(state(item.data(Qt.ItemDataRole.UserRole).casefold()
                                     in self._mods))
        lst.blockSignals(False)

    def _search_keys(self, text: str) -> None:
        """Show the keys with ``text`` in them and expand their groups; checks are untouched."""
        needle = text.strip().casefold()
        tree = self.key_tree
        for i in range(tree.topLevelItemCount()):
            top = tree.topLevelItem(i)
            hits = 0
            for j in range(top.childCount()):
                kid = top.child(j)
                hit = needle in self._role(kid).casefold()
                kid.setHidden(not hit)
                hits += hit
            top.setHidden(bool(needle) and not hits)
            if needle and hits:
                top.setExpanded(True)

    def _search_modifiers(self, text: str) -> None:
        needle = text.strip().casefold()
        lst = self.modifier_list
        for i in range(lst.count()):
            item = lst.item(i)
            item.setHidden(needle not in item.data(Qt.ItemDataRole.UserRole).casefold())

    # ---- user input ----------------------------------------------------------------

    def _tree_toggled(self, item: QTreeWidgetItem, _column: int) -> None:
        role = self._role(item)
        on = item.checkState(0) == Qt.CheckState.Checked
        parent = item.parent()
        if parent is None:                      # a whole group; its own keys fold into it
            self._keys -= {self._role(item.child(j)) for j in range(item.childCount())}
            (self._groups.add if on else self._groups.discard)(role)
        elif on:
            self._keys.add(role)
        elif self._role(parent) in self._groups:
            # One key out of a checked group: the group goes off, the others stay as keys.
            self._groups.discard(self._role(parent))
            self._keys |= {self._role(parent.child(j)) for j in range(parent.childCount())}
            self._keys.discard(role)
        else:
            self._keys.discard(role)
        self._show_checks()
        self._emit()

    def _modifier_toggled(self, item: QListWidgetItem) -> None:
        name = item.data(Qt.ItemDataRole.UserRole).casefold()
        if item.checkState() == Qt.CheckState.Checked:
            # None stands alone: it clears the others, and any other clears None.
            self._mods = {name} if name == "none" else (self._mods - {"none"}) | {name}
        else:
            self._mods.discard(name)
        self._show_checks()
        self._emit()

    def _emit(self) -> None:
        self.changed.emit(self.checked_keys(), self.checked_modifiers(), self.checked_groups())
