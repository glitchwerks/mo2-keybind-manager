"""The Mod contexts window: set where a whole mod's keys, or any single key, work.

The window only paints ``view`` rows and emits signals; it holds no override data.
The dialog applies each choice and hands the new binds back through ``set_binds``.
"""

from __future__ import annotations

from PyQt6.QtCore import QSize, Qt, pyqtSignal
from PyQt6.QtGui import QFont, QPainter
from PyQt6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from .. import view
from ..model import Keybind
from ..scanner import Overrides
from . import theme
from .paint import paint_chord
from .widgets import SegmentedControl

MOD_ROLE = Qt.ItemDataRole.UserRole
ROW_H = theme.CONTROL_H + theme.SP_S
COMBO_W = 190
DETECTED_ITEM = "Detected"
MOD_SETTING = "Mod setting"


def _plural(n: int, word: str) -> str:
    return f"{n} {word}{'s' * (n != 1)}"


class _Chord(QWidget):
    """A key row's modifier chips and key cap."""

    def __init__(self, mods: tuple[str, ...], key: str, parent=None):
        super().__init__(parent)
        self._mods, self._key = list(mods), key
        self._style = dict(big=False, key_fg=theme.color("bone"), key_border=theme.color("line_hi"))
        width = paint_chord(None, 0, 0, self._mods, key, **self._style) if key else 0
        self.setFixedSize(int(width) + 2, 24)

    def paintEvent(self, _):
        if self._key:
            p = QPainter(self)
            paint_chord(p, 0, 2, self._mods, self._key, **self._style)
            p.end()


class ModContextsWindow(QDialog):
    """Non-modal window listing every mod with a context dropdown per mod and per key."""

    mod_chosen = pyqtSignal(str, str)  # mod, context; "" = Detected (clear)
    key_chosen = pyqtSignal(str, str)  # stable_key, context; "" = Mod setting (clear)
    clear_confirmed = pyqtSignal()
    options_changed = pyqtSignal()  # Group by, filter or Overridden only changed

    def __init__(self, parent=None, group: str = "None", overridden_only: bool = False):
        super().__init__(parent, Qt.WindowType.Tool)
        self.setObjectName("modContexts")
        self.setWindowTitle("Mod contexts")
        self.setModal(False)
        self.resize(780, 600)
        self.open_mods: set[str] = set()
        self._binds: list[Keybind] = []
        self._overrides: Overrides = {"binds": {}, "mods": {}}
        self._choices: list[str] = []
        self._mod_items: dict[str, QTreeWidgetItem] = {}
        self._mod_combos: dict[str, QComboBox] = {}
        self._key_combos: dict[str, QComboBox] = {}
        self._building = False

        root = QVBoxLayout(self)
        root.setContentsMargins(theme.SP_L, theme.SP_L, theme.SP_L, theme.SP_M)
        root.setSpacing(theme.SP_M)

        controls = QHBoxLayout()
        controls.setSpacing(theme.SP_M)
        self.filter_box = QLineEdit()
        self.filter_box.setPlaceholderText("Filter mods and actions…")
        self.filter_box.setClearButtonEnabled(True)
        controls.addWidget(self.filter_box, 1)
        label = QLabel("Group by")
        label.setObjectName("muted")
        controls.addWidget(label)
        self.grouping = SegmentedControl(
            view.MOD_GROUPINGS, group if group in view.MOD_GROUPINGS else "None"
        )
        controls.addWidget(self.grouping)
        self.overridden_only = QCheckBox("Overridden only")
        self.overridden_only.setChecked(overridden_only)
        controls.addWidget(self.overridden_only)
        root.addLayout(controls)

        self.tree = QTreeWidget()
        self.tree.setObjectName("filterList")
        self.tree.setColumnCount(4)
        self.tree.setHeaderLabels(["ACTION", "KEY", "DETECTED", "USE"])
        self.tree.setSelectionMode(QTreeWidget.SelectionMode.NoSelection)
        self.tree.setUniformRowHeights(False)
        header = self.tree.header()
        header.setStretchLastSection(False)
        for col, (mode, width) in enumerate(
            (
                (QHeaderView.ResizeMode.Stretch, 0),
                (QHeaderView.ResizeMode.Interactive, 220),
                (QHeaderView.ResizeMode.Interactive, 120),
                (QHeaderView.ResizeMode.Fixed, COMBO_W + 2 * theme.SP_S),
            )
        ):
            header.setSectionResizeMode(col, mode)
            if width:
                header.resizeSection(col, width)
        self.tree.itemExpanded.connect(self._expanded)
        self.tree.itemCollapsed.connect(self._collapsed)
        root.addWidget(self.tree, 1)

        foot = QHBoxLayout()
        foot.setSpacing(theme.SP_M)
        self.summary = QLabel()
        self.summary.setObjectName("muted")
        foot.addWidget(self.summary, 1)
        self.clear_button = QPushButton("Clear all")
        self.clear_button.clicked.connect(self._clear_clicked)
        foot.addWidget(self.clear_button)
        self.close_button = QPushButton("Close")
        self.close_button.clicked.connect(self.hide)
        foot.addWidget(self.close_button)
        root.addLayout(foot)

        self.filter_box.textChanged.connect(lambda _: self._options_changed())
        self.grouping.changed.connect(lambda _: self._options_changed())
        self.overridden_only.toggled.connect(lambda _: self._options_changed())
        self._rebuild()

    # ---- data in ---------------------------------------------------------------

    def set_binds(self, binds: list[Keybind], overrides: Overrides, choices: list[str]) -> None:
        """Show these binds (after overrides were applied) and their overrides."""
        self._binds, self._overrides, self._choices = binds, overrides, choices
        self._rebuild()

    def scroll_to_top(self) -> None:
        self.tree.verticalScrollBar().setValue(0)

    def mod_combo(self, mod: str) -> QComboBox:
        """The live dropdown in this mod's band."""
        return self._mod_combos[mod]

    def key_combo(self, stable_key: str) -> QComboBox:
        """The live USE dropdown of this key's row."""
        return self._key_combos[stable_key]

    # ---- events ----------------------------------------------------------------

    def _options_changed(self) -> None:
        self._rebuild()
        self.options_changed.emit()

    def _expanded(self, item: QTreeWidgetItem) -> None:
        mod = item.data(0, MOD_ROLE)
        if mod is not None and not self._building:
            self.open_mods.add(mod)

    def _collapsed(self, item: QTreeWidgetItem) -> None:
        mod = item.data(0, MOD_ROLE)
        if mod is not None and not self._building:
            self.open_mods.discard(mod)

    def _clear_clicked(self) -> None:
        answer = QMessageBox.question(
            self,
            "Clear all overrides",
            "Remove every context you set, for all mods and keys (including mods that are "
            "not installed now)?",
        )
        if answer == QMessageBox.StandardButton.Yes:
            self.clear_confirmed.emit()

    # ---- building --------------------------------------------------------------

    def _rebuild(self) -> None:
        """Rebuild the tree, keeping the open mods and the scroll position."""
        bar = self.tree.verticalScrollBar()
        pos = bar.value()
        self._building = True
        self.tree.clear()
        self._mod_items.clear()
        self._mod_combos.clear()
        self._key_combos.clear()
        rows = view.mod_rows(
            self._binds, self._overrides, self.filter_box.text(), self.overridden_only.isChecked()
        )
        root = self.tree.invisibleRootItem()
        for group in view.group_mods(rows, self.grouping.value()):
            parent = self._add_group(group) if group.name else root
            for row in group.mods:
                self._add_mod(parent, row)
            if group.name:
                parent.setExpanded(True)
        for mod, item in self._mod_items.items():
            item.setExpanded(mod in self.open_mods)
        self._building = False
        mods, keys = view.override_counts(self._binds, self._overrides)
        self.summary.setText(f"{_plural(mods, 'mod')} and {_plural(keys, 'key')} overridden")
        self.tree.doItemsLayout()
        bar.setValue(pos)

    def _spanned(self, parent: QTreeWidgetItem, widget: QWidget) -> QTreeWidgetItem:
        item = QTreeWidgetItem()
        item.setFlags(Qt.ItemFlag.ItemIsEnabled)
        item.setSizeHint(0, QSize(0, ROW_H))
        parent.addChild(item)
        item.setFirstColumnSpanned(True)
        self.tree.setItemWidget(item, 0, widget)
        return item

    def _add_group(self, group: view.ModGroup) -> QTreeWidgetItem:
        widget = QWidget()
        lay = QHBoxLayout(widget)
        lay.setContentsMargins(theme.SP_S, 0, theme.SP_S, 0)
        name = QLabel(group.name)
        name.setObjectName("detailHead")  # Cinzel, gold
        font = theme.font(theme.HEADING, theme.FS_XS, QFont.Weight.Bold, spacing=6)
        font.setCapitalization(QFont.Capitalization.AllUppercase)
        name.setFont(font)
        lay.addWidget(name)
        count = QLabel(view.group_label(group))
        count.setObjectName("muted")
        lay.addWidget(count)
        lay.addStretch(1)
        return self._spanned(self.tree.invisibleRootItem(), widget)

    def _options(self, extra: str = "") -> list[str]:
        """Global, then the other contexts, plus one a stored override names but no bind has."""
        names = ["Global"] + [c for c in self._choices if c != "Global"]
        if extra and extra not in names:
            names.append(extra)
        return names

    def _add_mod(self, parent: QTreeWidgetItem, row: view.ModRow) -> None:
        widget = QWidget()
        lay = QHBoxLayout(widget)
        lay.setContentsMargins(theme.SP_S, 0, theme.SP_S, 0)
        lay.setSpacing(theme.SP_M)
        name = QLabel(row.mod)
        name.setFont(theme.font(theme.BODY, theme.FS_MD, QFont.Weight.DemiBold))
        lay.addWidget(name)
        lay.addWidget(self._muted(_plural(len(row.keys), "key")))
        lay.addWidget(self._muted("detected " + ", ".join(row.detected)))
        if row.mod_override:
            badge = QLabel("mod set")
            badge.setObjectName("modBadge")
            lay.addWidget(badge)
        lay.addStretch(1)
        lay.addWidget(self._muted("All keys"))
        combo = self._combo()
        combo.addItem(DETECTED_ITEM, "")
        for context in self._options(row.mod_override):
            combo.addItem(context, context)
        combo.setCurrentIndex(max(combo.findData(row.mod_override), 0))
        combo.activated.connect(
            lambda i, c=combo, m=row.mod: self.mod_chosen.emit(m, c.itemData(i) or "")
        )
        lay.addWidget(combo)
        item = self._spanned(parent, widget)
        item.setData(0, MOD_ROLE, row.mod)
        self._mod_items[row.mod] = item
        self._mod_combos[row.mod] = combo
        for key in row.keys:
            self._add_key(item, key)

    @staticmethod
    def _muted(text: str) -> QLabel:
        label = QLabel(text)
        label.setObjectName("muted")
        return label

    @staticmethod
    def _combo() -> QComboBox:
        combo = QComboBox()
        combo.setFixedWidth(COMBO_W)
        return combo

    def _add_key(self, parent: QTreeWidgetItem, key: view.KeyRow) -> None:
        item = QTreeWidgetItem([key.action, "", key.detected, ""])
        item.setFlags(Qt.ItemFlag.ItemIsEnabled)
        item.setSizeHint(0, QSize(0, ROW_H))
        parent.addChild(item)
        self.tree.setItemWidget(item, 1, _Chord(key.mods, key.key))
        combo = self._combo()
        combo.setProperty("tone", "gold" if key.own else "muted")
        mod_setting = f"{MOD_SETTING} · {key.effective}" if not key.own else MOD_SETTING
        combo.addItem(mod_setting, "")
        for context in self._options(key.own):
            combo.addItem(f"{context} (you)" if context == key.own else context, context)
        combo.setCurrentIndex(combo.findData(key.own) if key.own else 0)
        combo.activated.connect(
            lambda i, c=combo, k=key.stable_key: self.key_chosen.emit(k, c.itemData(i) or "")
        )
        self.tree.setItemWidget(item, 3, combo)
        self._key_combos[key.stable_key] = combo
