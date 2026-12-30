"""Small widgets from the mockup: divider, segmented control, key caps, detail pane."""

from __future__ import annotations

from math import ceil

from PyQt6.QtCore import QPointF, QRect, QRectF, QSize, Qt, QTimer, pyqtSignal
from PyQt6.QtGui import QFont, QPainter, QPen, QTextOption
from PyQt6.QtWidgets import (
    QBoxLayout,
    QButtonGroup,
    QComboBox,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QTextEdit,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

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
        width = (
            paint_chord(
                None,
                0,
                0,
                mods,
                key,
                big=True,
                key_fg=theme.color("bone"),
                key_border=theme.color("line_hi"),
            )
            if key
            else 0
        )
        self.setFixedWidth(int(width) + 2)
        self.setVisible(bool(key))  # an empty caps box would indent the name
        self.update()

    def sizeHint(self):
        return QSize(self.width(), 32)

    def paintEvent(self, _):
        if not self._key:
            return
        p = QPainter(self)
        fg = "ember" if self._conflict else "bone" if self._bound else "mute"
        paint_chord(
            p,
            0,
            1,
            self._mods,
            self._key,
            big=True,
            key_fg=theme.color(fg),
            key_border=theme.color("ember_border" if self._conflict else "line_hi"),
        )
        p.end()


def _label(text: str = "", name: str = "", wrap: bool = False) -> QLabel:
    lbl = QLabel(text)
    if name:
        lbl.setObjectName(name)
    lbl.setWordWrap(wrap)
    lbl.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
    return lbl


USE_DETECTED = "Use detected"

TONES = {
    Severity.CONFLICT: "conflict",
    Severity.OVERLAP: "overlap",
    Severity.MODIFIER_WARNING: "modifier",
}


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


class WrappedFact(QTextEdit):
    """A selectable raw setting or value that wraps long unbroken identifiers."""

    def __init__(self, text: str, parent=None):
        super().__init__(parent)
        self.setObjectName("gridMono")
        self.setReadOnly(True)
        self.setTabChangesFocus(True)
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setWordWrapMode(QTextOption.WrapMode.WrapAtWordBoundaryOrAnywhere)
        self.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed)
        self.setMinimumWidth(1)
        self.document().setDocumentMargin(0)
        self.document().documentLayout().documentSizeChanged.connect(
            lambda size: self.setFixedHeight(ceil(size.height()))
        )
        self.setPlainText(text)
        self.setToolTip(text)


class DetailPane(QFrame):
    """Selected bind: caps, callouts, key/value grid, layers, path and actions."""

    open_requested = pyqtSignal()
    folder_requested = pyqtSignal()
    copy_requested = pyqtSignal()
    jump_requested = pyqtSignal(int)  # bind id of a "Used as modifier in" row
    context_chosen = pyqtSignal(str)  # a context for this bind; "" = use detected
    collapse_requested = pyqtSignal()
    _mod_item = False  # the dropdown's first item shows a mod-wide override

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("detail")
        self.setMinimumWidth(280)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        head = QHBoxLayout()
        head.setContentsMargins(theme.SP_M, theme.SP_XS, theme.SP_M, theme.SP_XS)
        heading = _label("INSPECTOR", "detailHead")
        heading.setFont(theme.font(theme.HEADING, theme.FS_XS, QFont.Weight.Bold, spacing=12))
        head.addWidget(heading, 1)
        self.collapse_button = QPushButton("Collapse")
        self.collapse_button.setObjectName("small")
        self.collapse_button.setAccessibleName("Collapse inspector")
        self.collapse_button.clicked.connect(self.collapse_requested)
        head.addWidget(self.collapse_button)
        outer.addLayout(head)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        outer.addWidget(scroll)
        body = QWidget()
        scroll.setWidget(body)
        lay = QVBoxLayout(body)
        lay.setContentsMargins(theme.SP_M, theme.SP_S, theme.SP_M, theme.SP_M)
        lay.setSpacing(theme.SP_M)

        self.binding_section, binding = self._section(lay, "Binding")
        self.binding_header = QBoxLayout(QBoxLayout.Direction.LeftToRight)
        self.binding_header.setSpacing(theme.SP_S)
        binding.addLayout(self.binding_header)
        self.caps = KeyCaps()
        self.binding_header.addWidget(
            self.caps, 0, Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop
        )
        names = QVBoxLayout()
        names.setSpacing(theme.SP_XS)
        self.action = _label(name="actionName", wrap=True)
        self.mod = _label(name="muted", wrap=True)
        names.addWidget(self.action)
        names.addWidget(self.mod)
        self.binding_header.addLayout(names, 1)
        self.grid = self._fact_grid(binding)

        self.findings_section, findings = self._section(lay, "Findings")
        self.callouts = QVBoxLayout()
        self.callouts.setSpacing(theme.SP_S)
        findings.addLayout(self.callouts)
        self.no_findings = _label("No findings for this binding.", "muted", wrap=True)
        findings.addWidget(self.no_findings)

        self.context_section, context = self._section(lay, "Context")
        self.context_grid = self._fact_grid(context)
        self.context_box = QComboBox()
        self.context_box.setObjectName("contextBox")
        self.context_box.setAccessibleName("Binding context override")
        # Long detected or inherited contexts must not widen the inspector.
        self.context_box.setSizeAdjustPolicy(
            QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon
        )
        self.context_box.activated.connect(self._context_activated)
        context.addWidget(self.context_box)
        self.detected_label = _label(name="muted", wrap=True)
        context.addWidget(self.detected_label)

        self.source_section, source = self._section(lay, "Source")
        self.source_grid = self._fact_grid(source)
        self.path_caption = _label(name="caption")
        source.addWidget(self.path_caption)
        self.path = QLineEdit()
        self.path.setObjectName("path")
        self.path.setAccessibleName("Source file path")
        self.path.setReadOnly(True)
        source.addWidget(self.path)

        self.layers_section, layers = self._section(lay, "Overridden sources")
        self.layers = _label(name="muted", wrap=True)
        self.layers.setMinimumWidth(1)
        layers.addWidget(self.layers)
        lay.addStretch(1)

        actions = QFrame()
        actions.setObjectName("detailActions")
        action_layout = QVBoxLayout(actions)
        action_layout.setContentsMargins(theme.SP_M, theme.SP_S, theme.SP_M, theme.SP_M)
        action_layout.setSpacing(theme.SP_S)
        outer.addWidget(actions)

        self.open_btn = QPushButton("Open source file")
        self.open_btn.setObjectName("primary")
        self.open_btn.clicked.connect(self.open_requested)
        action_layout.addWidget(self.open_btn)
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
        action_layout.addLayout(row)
        self.availability = _label(name="caption", wrap=True)
        action_layout.addWidget(self.availability)
        self.notice = _label(name="notice", wrap=True)
        self.notice.hide()
        action_layout.addWidget(self.notice)
        self.show_detail(None)

    def sizeHint(self):
        return QSize(320, super().sizeHint().height())

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._fit_binding_header()

    def _fit_binding_header(self) -> None:
        # A compact ordinary chord leaves room for names on its right. Long chords
        # keep the full-size caps and wrap the title onto its own line instead.
        available = self.width() - 2 * theme.SP_M - theme.METRICS["scrollbar"]
        self.binding_header.setDirection(
            QBoxLayout.Direction.LeftToRight
            if self.caps.width() + theme.SP_S + 120 <= available
            else QBoxLayout.Direction.TopToBottom
        )

    @staticmethod
    def _section(parent: QVBoxLayout, title: str) -> tuple[QFrame, QVBoxLayout]:
        section = QFrame()
        section.setObjectName("detailSection")
        layout = QVBoxLayout(section)
        layout.setContentsMargins(0, theme.SP_XS, 0, 0)
        layout.setSpacing(theme.SP_S)
        layout.addWidget(_label(title, "detailSectionHead"))
        parent.addWidget(section)
        return section, layout

    @staticmethod
    def _fact_grid(parent: QVBoxLayout) -> QGridLayout:
        grid = QGridLayout()
        grid.setHorizontalSpacing(theme.SP_S)
        grid.setVerticalSpacing(theme.SP_XS)
        grid.setColumnMinimumWidth(0, 72)
        grid.setColumnStretch(1, 1)
        parent.addLayout(grid)
        return grid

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
        colors = {"conflict": "ember", "overlap": "magicka", "modifier": "stamina", "muted": "dim"}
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

    def _context_activated(self, index: int) -> None:
        """Emit the picked context; "" for Use detected. A mod-set first item does nothing."""
        if self._mod_item and index == 0:
            return
        last = self.context_box.count() - 1
        text = "" if index == last else self.context_box.itemText(index)
        # Defer: the handler rebuilds context_box, which is unsafe inside its own activated signal.
        QTimer.singleShot(0, lambda: self.context_chosen.emit(text))

    def _fill_context_box(self, d: view.Detail, choices, current: str) -> None:
        box = self.context_box
        self._mod_item = d.override == "mod"
        box.clear()
        if self._mod_item:
            box.addItem(current)
        box.addItems(list(choices))
        box.addItem(USE_DETECTED)
        if d.override:
            box.setCurrentIndex(box.findText(current))
        else:
            box.setCurrentIndex(box.count() - 1)

    def show_detail(
        self,
        d: view.Detail | None,
        conflict: bool = False,
        bound: bool = True,
        choices=(),
        current: str = "",
    ):
        """Show a bind. ``choices`` fill the Context dropdown; ``current`` is its text for an
        overridden bind (``view.override_label``)."""
        self._clear(self.callouts)
        self._clear(self.grid)
        self._clear(self.context_grid)
        self._clear(self.source_grid)
        self.show_notice("")
        has = d is not None
        self.open_btn.setEnabled(has and d.can_open)
        open_reason = "This source is not an editable text file." if d else "Select a binding."
        path_reason = "No source path was located." if d else "Select a binding."
        self.open_btn.setToolTip("Open source file" if self.open_btn.isEnabled() else open_reason)
        for w in (self.folder_btn, self.copy_btn):
            w.setEnabled(has and bool(d.path))
            w.setToolTip(w.text() if w.isEnabled() else path_reason)
        explanation = (
            path_reason if d and not d.path else open_reason if d and not d.can_open else ""
        )
        self.availability.setText(explanation)
        self.availability.setVisible(bool(explanation))
        for section in (self.findings_section, self.context_section, self.source_section):
            section.setVisible(has)
        self.layers_section.setVisible(has and bool(d.layers))
        self.context_box.setVisible(has)
        self.detected_label.setVisible(has and bool(d.detected))
        if has:
            self._fill_context_box(d, choices, current)
            self.detected_label.setText(f"Detected: {d.detected}")
        if not has:
            self.caps.set_chord([], "", False, True)
            self._fit_binding_header()
            self.action.setText("No bind selected")
            self.mod.setText("Pick a row to see where its key comes from.")
            self.layers.hide()
            self.path_caption.setText("File on disk")
            self.path.setText("")
            self.path.setToolTip("")
            return
        self.caps.set_chord(d.modifiers, d.key, conflict, bound)
        self._fit_binding_header()
        self.action.setText(d.action)
        self.mod.setText(d.mod)
        if d.conflicts:
            self._callout("conflict", "Conflicts with", d.conflicts)
        if d.overlaps:
            self._callout(
                "overlap",
                "Overlap warning",
                d.overlaps,
                "Mods that don't check modifiers fire on the bare key too.",
            )
        if d.modifier_of:
            self._jump_list(f"Used as modifier in ({len(d.modifier_of)})", d.modifier_of)
        for severity, text in d.notes:
            self._callout(
                TONES.get(severity, "muted"), severity.name.replace("_", " ").capitalize(), [text]
            )
        self.no_findings.setVisible(not self.callouts.count())
        for k, v in d.grid:
            grid = (
                self.context_grid
                if k == "Context"
                else self.grid
                if k in ("Key code", "Modifier", "Status", "Behavior")
                else self.source_grid
            )
            row = grid.count() // 2
            grid.addWidget(_label(k, "gridKey"), row, 0, Qt.AlignmentFlag.AlignTop)
            if k in ("Setting", "Value"):
                val = WrappedFact(v)
                val.setAccessibleName(k)
            else:
                val = _label(v, wrap=True)
                val.setTextFormat(Qt.TextFormat.PlainText)
                val.setToolTip(v)
                val.setMinimumWidth(1)
            grid.addWidget(val, row, 1)
        self.layers.setVisible(bool(d.layers))
        self.layers.setText("\n".join(d.layers))
        line = f", line {d.line}" if d.line else ""
        self.path_caption.setText(f"File on disk (real path{line})")
        self.path.setText(d.path)
        self.path.setCursorPosition(0)
        self.path.setToolTip(d.path)


def _esc(text: str) -> str:
    return text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


class KeysPopup(QFrame):
    """Key groups and modifier buttons, in a popup or embedded in the filter picker.

    Ticking a box or a button applies at once and the popup stays open. ``changed`` carries the
    checked key labels, the checked modifier names ("shift", "ctrl", "alt", "none") and
    the checked group names. The checks live in ``_keys``, ``_mods`` and ``_groups``, not
    in the items, so a check survives a rebuilt tree and a key the scan no longer has
    (listed under Other with count 0, still filtering). A checked group shows all its
    keys checked; unchecking one of them turns the group off and keeps the others.
    """

    changed = pyqtSignal(frozenset, frozenset, frozenset)

    KEY_W, LIST_H = 340, 280
    MIN_W, MIN_H, MARGIN = 100, 120, 24

    def __init__(self, parent=None, *, embedded: bool = False):
        super().__init__(parent, Qt.WindowType.Widget if embedded else Qt.WindowType.Popup)
        self._embedded = embedded
        self.setObjectName("keysPopup")
        self.setProperty("embedded", embedded)
        self._keys: set[str] = set()
        self._mods: set[str] = set()
        self._groups: set[str] = set()
        outer = QVBoxLayout(self)
        margin = theme.SP_S if embedded else theme.SP_M
        outer.setContentsMargins(margin, margin, margin, margin)
        outer.setSpacing(margin)
        if not embedded:
            outer.addWidget(self._heading("Keys"))
        self.key_search = QLineEdit()
        self.key_search.setPlaceholderText("Search")
        self.key_search.setClearButtonEnabled(True)
        self.key_search.textChanged.connect(self._search_keys)
        outer.addWidget(self.key_search)
        self.key_tree = QTreeWidget()
        self.key_tree.setObjectName("filterList")
        self.key_tree.setHeaderHidden(True)
        self.key_tree.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.key_tree.itemChanged.connect(self._tree_toggled)
        if embedded:
            self.key_tree.setMinimumSize(self.MIN_W, self.MIN_H)
        else:
            self.key_tree.setFixedSize(self.KEY_W, self.LIST_H)
        outer.addWidget(self.key_tree, 1)
        head = QHBoxLayout()
        head.addWidget(self._heading("Modifiers"), 1)
        self.clear_button = QPushButton("Clear")
        self.clear_button.setObjectName("small")
        self.clear_button.clicked.connect(self.clear)
        head.addWidget(self.clear_button)
        outer.addLayout(head)
        row = QHBoxLayout()
        row.setSpacing(theme.SP_S)
        self.modifier_buttons: dict[str, QPushButton] = {}
        for name in view.MODIFIER_CHOICES:
            button = QPushButton(name)
            button.setObjectName("modifierButton")
            button.setCheckable(True)
            # Ignored: the keys tree sets the popup width, so the row never widens it.
            button.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
            button.toggled.connect(lambda on, n=name: self._modifier_toggled(n, on))
            row.addWidget(button, 1)
            self.modifier_buttons[name] = button
        outer.addLayout(row)
        self.set_counts([], [(m, 0) for m in view.MODIFIER_CHOICES])

    @staticmethod
    def _heading(title: str) -> QLabel:
        head = QLabel(title)
        head.setObjectName("jumpHead")
        return head

    def fit_to(self, available: QRect) -> None:
        """Shrink the keys tree so the popup fits ``available``; it never grows past its base.

        The tree is 120-280 px tall and at least 100 px wide; a longer list scrolls.
        """
        if self._embedded:
            return
        self.ensurePolished()  # the dialog's stylesheet changes the chrome's size
        hint = self.sizeHint()
        cur_h = self.key_tree.height()
        cur_w = self.key_tree.width()
        room_h = available.height() - self.MARGIN - (hint.height() - cur_h)
        room_w = available.width() - self.MARGIN - (hint.width() - cur_w)
        scale = min(1.0, room_w / self.KEY_W)
        self.key_tree.setFixedSize(
            max(self.MIN_W, int(self.KEY_W * scale)), max(self.MIN_H, min(self.LIST_H, room_h))
        )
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
        have = [
            (
                self._role(tree.topLevelItem(i)),
                [
                    self._role(tree.topLevelItem(i).child(j))
                    for j in range(tree.topLevelItem(i).childCount())
                ],
            )
            for i in range(tree.topLevelItemCount())
        ]
        if shape != have:  # same shape keeps the scroll position
            open_groups = {
                self._role(tree.topLevelItem(i))
                for i in range(tree.topLevelItemCount())
                if tree.topLevelItem(i).isExpanded()
            }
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
        for label, n in entries:
            self.modifier_buttons[label].setText(f"{label}  {n}")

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
            top.setCheckState(
                0,
                state(True)
                if group_on
                else Qt.CheckState.PartiallyChecked
                if some
                else state(False),
            )
        tree.blockSignals(False)
        for name, button in self.modifier_buttons.items():
            button.blockSignals(True)
            button.setChecked(name.casefold() in self._mods)
            button.blockSignals(False)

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

    # ---- user input ----------------------------------------------------------------

    def _tree_toggled(self, item: QTreeWidgetItem, _column: int) -> None:
        role = self._role(item)
        on = item.checkState(0) == Qt.CheckState.Checked
        parent = item.parent()
        if parent is None:  # a whole group; its own keys fold into it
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

    def _modifier_toggled(self, label: str, on: bool) -> None:
        name = label.casefold()
        if on:
            # None stands alone: it clears the others, and any other clears None.
            self._mods = {name} if name == "none" else (self._mods - {"none"}) | {name}
        else:
            self._mods.discard(name)
        self._show_checks()
        self._emit()

    def _emit(self) -> None:
        self.changed.emit(self.checked_keys(), self.checked_modifiers(), self.checked_groups())
