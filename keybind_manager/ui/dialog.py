"""KeybindDialog: the main window, laid out as the approved mockup.

The VFS is captured on the UI thread (``snapshot.capture``), then the
parsers and the conflict engine run on a ``ScanWorker`` thread; the dialog
only ever reads the one ScanResult the worker hands back.
"""

from __future__ import annotations

import copy
import os
import subprocess
import sys
from pathlib import Path
from typing import Callable

from PyQt6.QtCore import (
    QByteArray,
    QEvent,
    QModelIndex,
    QSignalBlocker,
    Qt,
    QThread,
    QTimer,
    QUrl,
    pyqtSignal,
)
from PyQt6.QtGui import (
    QDesktopServices,
    QFont,
    QFontMetrics,
    QGuiApplication,
    QKeySequence,
    QShortcut,
)
from PyQt6.QtWidgets import (
    QAbstractItemView,
    QBoxLayout,
    QCheckBox,
    QComboBox,
    QDialog,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLayout,
    QLineEdit,
    QMenu,
    QMessageBox,
    QPlainTextEdit,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QSplitter,
    QStackedWidget,
    QToolButton,
    QTreeView,
    QVBoxLayout,
    QWidget,
)

from .. import opener, view
from ..build_info import read_build, window_title
from ..model import ScanResult, Severity
from ..scanner import (
    Overrides,
    dump_overrides,
    load_overrides,
    reapply,
    scan,
    summary_with_rows,
    with_override,
)
from ..snapshot import capture
from ..vfs import Vfs
from ..viewer import save_revision
from . import theme
from .bind_model import (
    COL_ACTION,
    COL_CONTEXT,
    COL_KEY,
    COL_MOD,
    COL_OPEN,
    COL_SET_IN,
    COL_SOURCE,
    ID_ROLE,
    KIND_ROLE,
    BindDelegate,
    BindModel,
)
from .filter_panel import FilterPanel, ScopePane, VisibilityDialog
from .mod_contexts import ModContextsWindow
from .paint import make_icon
from .save_browser import SaveBrowserDialog
from .sidebar import ContextSidebar, ModList
from .source_filters import SourceFacet
from .widgets import DetailPane, DiamondDivider, KeysPopup

# Workers still running when their dialog closed: kept alive until they finish,
# so closing never blocks MO2 and a running QThread is never destroyed.
_ORPHANS: set["ScanWorker"] = set()


class ScanWorker(QThread):
    """Runs the Qt-free scan over a snapshot; never touches MO2."""

    done = pyqtSignal(object)
    failed = pyqtSignal(str)

    def __init__(
        self, snap, overrides: Overrides, parent=None, *, save_path: str = "", profile: str = ""
    ):
        super().__init__(parent)
        self._snap = snap
        self._overrides = overrides
        self._save_path = save_path
        self._profile = profile

    def run(self):
        try:
            result = scan(self._snap, save_path=self._save_path, profile=self._profile)
            self.done.emit(reapply(result, self._overrides))
        except Exception as exc:  # noqa: BLE001 - shown in the dialog, not raised into Qt
            self.failed.emit(f"{type(exc).__name__}: {exc}")


class Store:
    """Where the dialog keeps geometry and choices; MO2 passes organizer.persistent."""

    def get(self, key: str, default=None):
        return default

    def set(self, key: str, value) -> None:
        pass


class KeybindDialog(QDialog):
    _handle = None  # the splitter handle, set once the body is built
    sidebar_collapsed = True

    def __init__(
        self,
        vfs_source: Callable[[], Vfs],
        profile: str,
        store: Store | None = None,
        parent=None,
        editor_command: str = "",
        open_at=opener.open_at,
        version: str | None = None,
        viewer_settings=None,
        saves: Callable[[], list[str]] | None = None,
        publish_viewer=None,
        viewer_selection_changed=None,
        export_browser=None,
        start_scan=True,
    ):
        super().__init__(parent)
        self._editor_command = editor_command
        self._viewer_settings = viewer_settings
        self._publish_viewer = publish_viewer
        self._export_browser = export_browser
        self._viewer_selection_changed = viewer_selection_changed
        self._open_at = open_at
        theme.load_fonts()
        self.setObjectName("KeybindDialog")
        self.setWindowTitle(window_title(version, read_build()))
        self.setStyleSheet(theme.stylesheet())
        self.setFont(theme.font(theme.BODY, theme.FS_SM))
        self.resize(1280, 860)
        self._vfs_source = vfs_source
        self._profile = profile
        self._saves = saves
        self.selected_save = ""
        self._scan_save_revision = None
        self._save_browser: SaveBrowserDialog | None = None
        self._save_warning = ""
        self._store = store or Store()
        self.result: ScanResult | None = None  # visible contexts and mods
        self._full: ScanResult | None = None  # the whole scan
        self._hidden: set[str] = set()  # contexts the user hid
        self._hidden_mods: set[str] = set()
        self._overrides: Overrides = {"binds": {}, "mods": {}}  # the user's contexts
        self._by_id = {}
        self._worker: ScanWorker | None = None
        self._scan_active = False  # includes UI-thread capture before the worker starts
        self._closing = False
        self._status = ""  # "Scanning…" or a failure: shown instead of the table
        self._valid_text = ""  # the last filter text that parsed
        self._query_committed = False  # Enter makes the current query an active chip
        self._key_activation = False  # set by eventFilter for Enter on the tree
        self._sort_col, self._descending = "key", False
        self._folded_groups: set[tuple[str, str | int]] = set()
        self._inspector_collapsed = False
        self._inspector_width = 320
        self._fitting_columns = False
        self._text_column_minima = {COL_CONTEXT: 125, COL_SOURCE: 126, COL_SET_IN: 110}
        self._text_column_targets = self._text_column_minima.copy()
        self._manual_text_columns: set[int] = set()

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)
        self._pages = QStackedWidget()
        root.addWidget(self._pages)
        self._main_page = QWidget()
        main = QVBoxLayout(self._main_page)
        main.setContentsMargins(0, 0, 0, 0)
        main.setSpacing(0)
        main.addWidget(self._build_header(profile))
        main.addWidget(self._build_body(), 1)
        main.addWidget(self._build_footer())
        self._pages.addWidget(self._main_page)
        self._initial_page = self._build_initial_page(profile)
        self._pages.addWidget(self._initial_page)
        self._pages.setCurrentWidget(self._initial_page)

        self._filter_timer = QTimer(self)
        self._filter_timer.setSingleShot(True)
        self._filter_timer.setInterval(150)
        self._filter_timer.timeout.connect(self._refresh)
        self.filter_box.installEventFilter(self)
        self._main_shortcuts = (
            QShortcut(QKeySequence.StandardKey.Find, self, self.filter_box.setFocus),
            QShortcut(QKeySequence("Ctrl+B"), self, self._toggle_sidebar),
            QShortcut(QKeySequence("Ctrl+M"), self, self.open_contexts),
        )
        for shortcut in self._main_shortcuts:
            shortcut.setEnabled(False)
        self._build_contexts_window()
        self._restore()
        if start_scan:
            QTimer.singleShot(0, self.rescan)

    # ---- layout -------------------------------------------------------------

    def _build_titles(self, profile: str) -> tuple[QVBoxLayout, QLabel]:
        titles = QVBoxLayout()
        titles.setSpacing(theme.SP_XS)
        title = QLabel("Keybind Manager")
        title.setObjectName("title")
        title.setFont(theme.font(theme.HEADING, theme.FS_TITLE, QFont.Weight.Bold, spacing=6))
        profile_label = QLabel(
            f"Profile: <b style='color:{theme.PALETTE['bone']}'>{_esc(profile)}</b>"
        )
        profile_label.setObjectName("profile")
        titles.addWidget(title)
        titles.addWidget(profile_label)
        return titles, profile_label

    def _build_initial_page(self, profile: str) -> QWidget:
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setContentsMargins(theme.GUTTER, theme.SP_L, theme.GUTTER, theme.SP_M)
        lay.setSpacing(theme.SP_M)
        titles, self.initial_profile = self._build_titles(profile)
        lay.addLayout(titles)
        lay.addWidget(DiamondDivider())
        lay.addStretch(1)

        self.initial_status = QLabel("Scanning…")
        self.initial_status.setObjectName("empty")
        self.initial_status.setTextFormat(Qt.TextFormat.PlainText)
        self.initial_status.setWordWrap(True)
        self.initial_status.setAlignment(Qt.AlignmentFlag.AlignCenter)
        lay.addWidget(self.initial_status)
        self.initial_progress = QProgressBar()
        self.initial_progress.setRange(0, 0)
        self.initial_progress.setTextVisible(False)
        self.initial_progress.setAccessibleName("Scanning profile")
        self.initial_progress.setFixedWidth(240)
        lay.addWidget(self.initial_progress, 0, Qt.AlignmentFlag.AlignHCenter)
        self.retry_btn = QPushButton("Retry")
        self.retry_btn.setAutoDefault(False)
        self.retry_btn.clicked.connect(self.rescan)
        self.retry_btn.hide()
        lay.addWidget(self.retry_btn, 0, Qt.AlignmentFlag.AlignHCenter)
        lay.addStretch(1)

        close = QPushButton("Close")
        close.setAutoDefault(False)
        close.clicked.connect(self.accept)
        lay.addWidget(close, 0, Qt.AlignmentFlag.AlignRight)
        return page

    def _build_header(self, profile: str) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(theme.GUTTER, theme.SP_M, theme.GUTTER, theme.SP_S)
        lay.setSpacing(theme.SP_S)

        top = QHBoxLayout()
        top.setSpacing(theme.SP_M)
        title = QLabel("Keybind Manager")
        title.setObjectName("title")
        self.profile_label = QLabel(f"Profile: <b>{_esc(profile)}</b>")
        self.profile_label.setObjectName("profile")
        top.addWidget(title)
        top.addWidget(self.profile_label)
        self.save_button = QPushButton("Browse saves… · No save selected")
        self.save_button.setAccessibleName("Browse saves")
        self.save_button.setFixedWidth(280)
        self.save_button.clicked.connect(self._open_save_browser)
        self.save_button.setEnabled(False)
        top.addWidget(QLabel("Save"))
        top.addWidget(self.save_button)
        top.addStretch(1)
        self.rescan_btn = QPushButton("Rescan")
        self.rescan_btn.setIcon(make_icon("rescan", theme.color("bone"), 14))
        self.rescan_btn.clicked.connect(self.rescan)
        top.addWidget(self.rescan_btn, 0, Qt.AlignmentFlag.AlignVCenter)
        self.tools_button = QPushButton("Tools")
        self.tools_button.setAccessibleName("Keybind Manager tools")
        menu = QMenu(self.tools_button)
        self.viewer_button = menu.addAction("Viewer key…")
        self.viewer_button.setVisible(self._viewer_settings is not None)
        self.viewer_button.setEnabled(False)
        self.viewer_button.triggered.connect(self._open_viewer_key)
        self.publish_viewer_button = menu.addAction("Publish profile-only snapshot to viewer")
        self.publish_viewer_button.setVisible(self._publish_viewer is not None)
        self.publish_viewer_button.setEnabled(False)
        self.publish_viewer_button.triggered.connect(self._publish_viewer_snapshot)
        self.open_browser_button = menu.addAction("Open in browser")
        self.export_browser_button = menu.addAction("Export browser viewer…")
        for action in (self.open_browser_button, self.export_browser_button):
            action.setVisible(self._export_browser is not None)
            action.setEnabled(False)
        self.open_browser_button.triggered.connect(self._open_browser)
        self.export_browser_button.triggered.connect(self._export_browser_viewer)
        self.contexts_button = menu.addAction("Context rules…")
        self.contexts_button.setToolTip("Set where a mod's keys work (Ctrl+M)")
        self.contexts_button.triggered.connect(self.open_contexts)
        self.tools_button.setMenu(menu)
        top.addWidget(self.tools_button)
        lay.addLayout(top)

        self._summary_layout = QBoxLayout(QBoxLayout.Direction.LeftToRight)
        self._summary_layout.setSpacing(theme.SP_S)
        rollup = QWidget()
        pills = QHBoxLayout(rollup)
        pills.setContentsMargins(0, 0, 0, 0)
        pills.setSpacing(theme.SP_XS)
        self.pills: dict[str, QLabel | QPushButton] = {}
        self._summary_rows: dict[str, frozenset[int]] = {}
        self._category = ""
        for key, tone in (
            ("binds", ""),
            ("conflicts", "conflict"),
            ("overlaps", "overlap"),
            ("sources", ""),
            ("modifier", "modifier"),
            ("unbound", "muted"),
            ("unpaired", "muted"),
        ):
            if tone:
                pill = QPushButton()
                pill.setAutoDefault(False)
                pill.setCheckable(True)
                pill.setCursor(Qt.CursorShape.PointingHandCursor)
                pill.clicked.connect(
                    lambda checked, k=key: self._set_category(k if checked else "")
                )
            else:
                pill = QLabel()
            pill.setObjectName("pill")
            if tone:
                pill.setProperty("tone", tone)
            self.pills[key] = pill
            pills.addWidget(pill)
        pills.addStretch(1)
        self._summary_layout.addWidget(rollup, 1)
        analysis = QWidget()
        analysis_lay = QHBoxLayout(analysis)
        analysis_lay.setContentsMargins(0, 0, 0, 0)
        analysis_lay.setSpacing(theme.SP_S)
        self.conflicts_only = QCheckBox("Issues only")
        self.conflicts_only.setToolTip("Show conflicts, overlaps and modifier warnings.")
        self.conflicts_only.toggled.connect(lambda _: self._refresh())
        analysis_lay.addWidget(self.conflicts_only)
        self.assume_defaults = QCheckBox("Include assumed")
        self.assume_defaults.setToolTip(
            "Check plugin defaults when the active key is unknown. "
            "Assumed conflicts and overlaps are separate from confirmed counts."
        )
        self.assume_defaults.setChecked(self._store.get("assume_defaults", "") == "1")
        self.assume_defaults.toggled.connect(self._apply_contexts)
        analysis_lay.addWidget(self.assume_defaults)
        self.visibility_button = QPushButton("Visibility")
        self.visibility_button.setAccessibleName("Analysis visibility")
        self.visibility_button.clicked.connect(self._open_visibility)
        analysis_lay.addWidget(self.visibility_button)
        self._summary_layout.addWidget(analysis)
        lay.addLayout(self._summary_layout)

        controls = QHBoxLayout()
        controls.setSpacing(theme.SP_M)
        self.filter_box = QLineEdit()
        self.filter_box.setPlaceholderText("Search mods, actions or keys…")
        self.filter_box.setAccessibleName("Search mods, actions or keys")
        self.filter_box.addAction(
            make_icon("search", theme.color("mute"), 14), QLineEdit.ActionPosition.LeadingPosition
        )
        self.filter_box.setClearButtonEnabled(True)
        self.filter_box.textChanged.connect(self._search_changed)
        controls.addWidget(self.filter_box, 1)
        help_btn = QToolButton()
        help_btn.setObjectName("queryHelp")
        help_btn.setText("?")
        help_btn.setAccessibleName("Search syntax help")
        help_btn.setToolTip("Search syntax help")
        help_btn.clicked.connect(self._show_query_help)
        controls.addWidget(help_btn)
        self.device = SourceFacet("Device")
        self.device.set_counts([(name, 0) for name in view.DEVICES])
        self.device.changed.connect(self._refresh)
        self.keys_popup = KeysPopup(self, embedded=True)
        self.keys_popup.changed.connect(lambda *_: self._keys_changed())
        self.add_filter_button = QPushButton("Add filter…")
        self.add_filter_button.clicked.connect(lambda: self.open_filters())
        controls.addWidget(self.add_filter_button)
        group_label = QLabel("Group by")
        group_label.setObjectName("muted")
        controls.addWidget(group_label)
        self.grouping = QComboBox()
        self.grouping.setAccessibleName("Group by")
        self.grouping.addItems(view.GROUPINGS)
        self.grouping.currentTextChanged.connect(self._grouping_changed)
        controls.addWidget(self.grouping)
        lay.addLayout(controls)
        lay.addWidget(self._build_filter_chips())
        return w

    def _show_query_help(self) -> None:
        QMessageBox.information(
            self,
            "Search syntax",
            "Search mods, actions or keys. Try key:F11, mod:example, "
            'action:"open map", modifier:shift, source:"Papyrus keymap", '
            'or setin:"Save game". Source and setin match the winning source. '
            "Combine terms with uppercase "
            "AND, OR, NOT and parentheses. Add filters to narrow further.",
        )

    def _build_filter_chips(self) -> QWidget:
        self.chip_row = QWidget()
        self.chip_row.setObjectName("activeFilters")
        layout = QHBoxLayout(self.chip_row)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(theme.SP_S)
        self.active_label = QLabel("Active:")
        layout.addWidget(self.active_label)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.setFixedHeight(theme.CONTROL_H + theme.SP_M)
        self._chips = QWidget()
        self._chip_layout = QHBoxLayout(self._chips)
        self._chip_layout.setContentsMargins(0, 0, 0, 0)
        self._chip_layout.setSpacing(theme.SP_XS)
        self._chip_layout.setAlignment(Qt.AlignmentFlag.AlignLeft)
        self._chip_layout.setSizeConstraint(QLayout.SizeConstraint.SetMinimumSize)
        scroll.setWidget(self._chips)
        layout.addWidget(scroll, 1)
        self.clear_filters_btn = QPushButton("Clear filters")
        self.clear_filters_btn.setObjectName("small")
        self.clear_filters_btn.clicked.connect(self.clear_filters)
        layout.addWidget(self.clear_filters_btn)
        self.chip_row.hide()
        return self.chip_row

    def open_filters(self, tab: str = "Scope") -> None:
        self._update_filter_counts()
        self._sync_findings()
        self.filter_panel.open_tab(tab)

    def _open_visibility(self) -> None:
        self.visibility_dialog.open()

    def _sync_findings(self) -> None:
        labels = {"": "All findings"}
        labels.update(
            {key: pill.text() for key, pill in self.pills.items() if isinstance(pill, QPushButton)}
        )
        self.filter_panel.set_findings(labels, self._category)
        self.filter_panel.findings.setEnabled(not self._status)

    def _scope_label(self, shown: int) -> str:
        has_global = any(
            r.kind == "context" and r.context == view.GLOBAL and r.binds for r in self.sidebar.rows
        )
        added = has_global and view.adds_global(self.sidebar.selection, self._hidden)
        summary = view.selection_summary(self.sidebar.selection, shown, self.sidebar.rows, added)
        return summary.partition(" · ")[2]

    def _refresh_filter_chips(self) -> None:
        facets = []
        if self.filter_box.property("queryError") and self._valid_text:
            facets.append(("query", f"Applied: {self._valid_text}", self._valid_text, ""))
        elif self._query_committed and self._valid_text.strip():
            facets.append(("query", f"Search: {self._valid_text}", self._valid_text, ""))
        scope = self._scope_label(0)
        if scope:
            facets.append(("scope", f"Scope: {scope}", scope, "Scope"))
        if self.key_filter or self.key_groups:
            facets.append(
                (
                    "keys",
                    view.keys_button_text(self.key_filter, (), self.key_groups),
                    view.keys_button_tip(self.key_filter, (), self.key_groups),
                    "Keys",
                )
            )
        if self.modifiers:
            label = view.keys_button_tip((), self.modifiers)
            facets.append(("modifiers", label, label, "Keys"))
        if self.devices:
            label = f"Device: {', '.join(name for name in view.DEVICES if name in self.devices)}"
            facets.append(("device", label, label, "Device"))
        if self._category:
            label = self.pills[self._category].text()
            facets.append(("finding", label, label, "Findings"))
        if self.conflicts_only.isChecked():
            facets.append(("issues", "Issues only", "Issues only", "Issues only"))
        for facet, values, tab in (
            ("source", self.sources, "Source"),
            ("setin", self.set_ins, "Set in"),
        ):
            if values:
                label = f"{tab}: {', '.join(sorted(values, key=str.casefold))}"
                facets.append((facet, label, label, tab))
        self.chip_row.setVisible(bool(facets) or bool(self.filter_box.text()))
        self.active_label.setVisible(bool(facets))
        if facets == getattr(self, "_active_facets", None):
            return
        self._active_facets = facets
        while self._chip_layout.count():
            old = self._chip_layout.takeAt(0).widget()
            old.hide()
            old.setParent(None)
            old.deleteLater()
        for facet, label, tip, tab in facets:
            chip = QFrame()
            layout = QHBoxLayout(chip)
            layout.setContentsMargins(0, 0, 0, 0)
            layout.setSpacing(0)
            button = QPushButton()
            button.setObjectName("filterChip")
            button.setProperty("facet", facet)
            button.setText(
                button.fontMetrics()
                .elidedText(label, Qt.TextElideMode.ElideRight, 260)
                .replace("&", "&&")
            )
            button.setToolTip(tip)
            button.clicked.connect(lambda _, name=tab: self._edit_filter(name))
            layout.addWidget(button)
            remove = QToolButton()
            remove.setObjectName("filterChipRemove")
            remove.setProperty("facet", facet)
            remove.setText("×")
            remove.setAccessibleName(f"Remove {facet} filter")
            remove.setToolTip(f"Remove {facet} filter")
            remove.clicked.connect(lambda _, name=facet: self._remove_filter(name))
            layout.addWidget(remove)
            self._chip_layout.addWidget(chip)
        self._chip_layout.activate()

    def _edit_filter(self, tab: str) -> None:
        if tab == "Issues only":
            self.conflicts_only.setFocus()
        elif tab == "Scope" and not self.sidebar_collapsed:
            self.scope_pane.search.setFocus()
        elif tab:
            self.open_filters(tab)
        else:
            self.filter_box.setFocus()

    def _remove_filter(self, facet: str) -> None:
        if facet == "query":
            self.filter_box.clear()
            self._filter_timer.stop()
            self._valid_text = ""
            self._query_committed = False
        elif facet == "scope":
            self.sidebar.select(view.ALL_KEY)
        elif facet == "keys":
            self.keys_popup.set_checked((), self.modifiers, ())
        elif facet == "modifiers":
            self.keys_popup.set_checked(self.key_filter, (), self.key_groups)
        elif facet == "device":
            self.device.set_checked(())
        elif facet == "finding":
            self._set_category("")
        elif facet == "issues":
            self.conflicts_only.setChecked(False)
        elif facet == "source":
            self.source_facet.set_checked(())
        elif facet == "setin":
            self.set_in_facet.set_checked(())
        self._refresh()

    def clear_filters(self) -> None:
        self._filter_timer.stop()
        with (
            QSignalBlocker(self.filter_box),
            QSignalBlocker(self.sidebar),
            QSignalBlocker(self.device),
            QSignalBlocker(self.conflicts_only),
            QSignalBlocker(self.keys_popup),
        ):
            self.filter_box.clear()
            self._valid_text = ""
            self._query_committed = False
            self.sidebar.select(view.ALL_KEY)
            self.keys_popup.set_checked((), (), ())
            self.device.set_checked(())
            self.conflicts_only.setChecked(False)
            self.source_facet.set_checked(())
            self.set_in_facet.set_checked(())
        self._set_category("")

    @property
    def key_filter(self) -> frozenset[str]:
        return self.keys_popup.checked_keys()

    @property
    def modifiers(self) -> frozenset[str]:
        return self.keys_popup.checked_modifiers()

    @property
    def key_groups(self) -> frozenset[str]:
        return self.keys_popup.checked_groups()

    @property
    def devices(self) -> frozenset[str]:
        return self.device.checked()

    @property
    def sources(self) -> frozenset[str]:
        return self.source_facet.checked()

    @property
    def set_ins(self) -> frozenset[str]:
        return self.set_in_facet.checked()

    def set_key_filter(self, keys) -> None:
        """Check exactly these bare key labels."""
        self.keys_popup.set_checked(keys, self.modifiers, self.key_groups)
        self._keys_changed()

    def set_modifiers(self, names) -> None:
        """Check exactly these modifier names ("shift", "ctrl", "alt", "none")."""
        self.keys_popup.set_checked(self.key_filter, names, self.key_groups)
        self._keys_changed()

    def set_key_groups(self, names) -> None:
        """Check exactly these key groups (names from ``view.KEY_GROUPS``)."""
        self.keys_popup.set_checked(self.key_filter, self.modifiers, names)
        self._keys_changed()

    def _keys_changed(self) -> None:
        """Keep the active facet chips and results in step with the key picker."""
        self._refresh()

    def _update_filter_counts(self) -> None:
        """Count each list's entries over what the other filters and the sidebar leave."""
        if self.result is None:
            return
        flt = self.current_filter()
        binds = [
            b
            for b in self.result.binds
            if view.in_selection(b, self.sidebar.selection, self._hidden)
        ]
        tree = view.grouped_key_counts(binds, flt, self.result)
        self.keys_popup.set_counts(tree, view.modifier_counts(binds, flt, self.result))
        self.device.set_counts(view.device_counts(binds, flt, self.result))
        self.source_facet.set_counts(view.source_counts(binds, flt, self.result))
        self.set_in_facet.set_counts(view.set_in_counts(binds, flt, self.result))

    def _build_body(self) -> QWidget:
        body = QWidget()
        lay = QHBoxLayout(body)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)

        self.model = BindModel(self)
        self.tree = QTreeView()
        self.tree.setModel(self.model)
        self.tree.setItemDelegate(BindDelegate(self.tree))
        self.tree.setRootIsDecorated(False)
        self.tree.setIndentation(0)
        self.tree.setExpandsOnDoubleClick(False)
        self.tree.expanded.connect(self._group_expanded)
        self.tree.collapsed.connect(self._group_collapsed)
        self.tree.setContextMenuPolicy(Qt.ContextMenuPolicy.ActionsContextMenu)
        self.expand_groups = self.tree.addAction("Expand All")
        self.expand_groups.triggered.connect(lambda: self._expand_groups(True))
        self.collapse_groups = self.tree.addAction("Collapse All")
        self.collapse_groups.triggered.connect(lambda: self._expand_groups(False))
        self.tree.setUniformRowHeights(False)
        self.tree.setMouseTracking(True)
        self.tree.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.tree.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.tree.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.tree.setAllColumnsShowFocus(True)
        header = self.tree.header()
        header.setStretchLastSection(False)
        header.setDefaultAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        header.setSectionsClickable(True)
        self.model.set_sort(COL_KEY, False, grouped_by_key=self.grouping.currentText() == "Key")
        header.sectionClicked.connect(self._sort_clicked)
        self._auto_key_width = BindDelegate.MIN_KEY_WIDTH
        self.tree.setHorizontalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        for col, (mode, width) in enumerate(
            (
                (QHeaderView.ResizeMode.Fixed, 36),
                (QHeaderView.ResizeMode.Interactive, self._auto_key_width),
                (QHeaderView.ResizeMode.Fixed, 90),
                (QHeaderView.ResizeMode.Fixed, 90),
                (QHeaderView.ResizeMode.Interactive, 125),
                (QHeaderView.ResizeMode.Interactive, 126),
                (QHeaderView.ResizeMode.Interactive, 110),
                (QHeaderView.ResizeMode.Fixed, 40),
            )
        ):
            header.setSectionResizeMode(col, mode)
            if width:
                header.resizeSection(col, width)
        header.sectionResized.connect(self._fit_text_columns)
        self.tree.selectionModel().currentRowChanged.connect(self._selected)
        self.tree.clicked.connect(self._clicked)
        # activated = double-click (or single click, per platform style) and Enter.
        self.tree.activated.connect(self._activated)
        self.tree.installEventFilter(self)
        self.tree.viewport().installEventFilter(self)

        self.sidebar = ContextSidebar(allow_visibility=False)
        self.sidebar.selection_changed.connect(self._refresh)
        self.scope_pane = ScopePane(self.sidebar)
        self.source_facet = SourceFacet("Source")
        self.source_facet.changed.connect(self._refresh)
        self.set_in_facet = SourceFacet("Set in")
        self.set_in_facet.changed.connect(self._refresh)
        self.filter_panel = FilterPanel(
            self,
            self.scope_pane,
            self.keys_popup,
            self.device,
            self.source_facet,
            self.set_in_facet,
        )
        self.filter_panel.finding_chosen.connect(self._set_category)
        self.filter_panel.pin_requested.connect(self._pin_from_picker)
        self.mods = ModList()
        self.mods.itemChanged.connect(self._mod_visibility_changed)
        self.visibility_dialog = VisibilityDialog(self, self.mods)
        self.context_visibility = self.visibility_dialog.contexts
        self.context_visibility.itemChanged.connect(self._context_visibility_changed)
        self.visibility_dialog.restore_requested.connect(self._restore_visibility)

        self.scope_sidebar = QFrame()
        self.scope_sidebar.setObjectName("scopeSidebar")
        self.scope_sidebar.setMinimumWidth(view.SIDEBAR_MIN)
        self.scope_sidebar.setMaximumWidth(view.SIDEBAR_MAX)
        scope_layout = QVBoxLayout(self.scope_sidebar)
        scope_layout.setContentsMargins(0, 0, 0, 0)
        scope_layout.setSpacing(0)
        scope_head = QHBoxLayout()
        scope_head.setContentsMargins(theme.SP_M, theme.SP_S, theme.SP_S, theme.SP_S)
        scope_head.addWidget(QLabel("Browse scope"), 1)
        self.sidebar_toggle = QToolButton()
        self.sidebar_toggle.setObjectName("sidebarToggle")
        self.sidebar_toggle.setText("‹")
        self.sidebar_toggle.setToolTip("Unpin scope (Ctrl+B)")
        self.sidebar_toggle.setAccessibleName("Unpin scope")
        self.sidebar_toggle.clicked.connect(self._toggle_sidebar)
        scope_head.addWidget(self.sidebar_toggle)
        scope_layout.addLayout(scope_head)
        self._scope_layout = QVBoxLayout()
        self._scope_layout.setContentsMargins(0, 0, 0, 0)
        scope_layout.addLayout(self._scope_layout, 1)

        self.stack = QStackedWidget()
        self.stack.addWidget(self.tree)
        self.message = QLabel()
        self.message.setObjectName("empty")
        self.message.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.message.setWordWrap(True)
        self.stack.addWidget(self.message)

        self.detail = DetailPane()
        self.detail.open_requested.connect(lambda: self._open(self._current()))
        self.detail.folder_requested.connect(self._show_in_folder)
        self.detail.copy_requested.connect(self._copy_path)
        self.detail.jump_requested.connect(self.jump_to)
        self.detail.context_chosen.connect(self._context_chosen)
        self.detail.collapse_requested.connect(lambda: self.set_inspector_collapsed(True))

        # Table and detail pane form the stretching side of the splitter.
        main = QWidget()
        main.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        main_lay = QHBoxLayout(main)
        main_lay.setContentsMargins(0, 0, 0, 0)
        main_lay.setSpacing(0)
        self.inspector_splitter = QSplitter(Qt.Orientation.Horizontal)
        self.inspector_splitter.setChildrenCollapsible(False)
        self.inspector_splitter.addWidget(self.stack)
        self.inspector_splitter.addWidget(self.detail)
        self.inspector_splitter.setStretchFactor(0, 1)
        self.inspector_splitter.setStretchFactor(1, 0)
        self.inspector_splitter.setSizes([960, self._inspector_width])
        main_lay.addWidget(self.inspector_splitter, 1)
        self.inspector_show_button = QPushButton("‹ Inspector")
        self.inspector_show_button.setAccessibleName("Show selected binding inspector")
        self.inspector_show_button.clicked.connect(lambda: self.set_inspector_collapsed(False))
        self.inspector_show_button.hide()
        main_lay.addWidget(self.inspector_show_button, 0, Qt.AlignmentFlag.AlignTop)

        self.splitter = QSplitter(Qt.Orientation.Horizontal)
        self.splitter.setChildrenCollapsible(False)
        self.splitter.addWidget(self.scope_sidebar)
        self.splitter.addWidget(main)
        self.splitter.setStretchFactor(0, 0)
        self.splitter.setStretchFactor(1, 1)
        self.splitter.setSizes([view.SIDEBAR_DEFAULT, 1])
        self._handle = self.splitter.handle(1)
        self._handle.installEventFilter(self)
        self.scope_sidebar.installEventFilter(self)
        self._sidebar_width = view.SIDEBAR_DEFAULT  # last shown width, session only
        self.scope_sidebar.hide()
        lay.addWidget(self.splitter)
        return body

    def reset_sidebar_width(self) -> None:
        """Back to the default width (double-click on the splitter handle)."""
        self._set_sidebar_width(view.SIDEBAR_DEFAULT)

    def _set_sidebar_width(self, width: int) -> None:
        width = view.clamp_sidebar_width(width)
        self._sidebar_width = width
        total = sum(self.splitter.sizes())
        self.splitter.setSizes([width, max(total - width, 1)])

    def set_sidebar_collapsed(self, collapsed: bool) -> None:
        """Move the single scope picker between its panel and the pinned pane."""
        if collapsed == self.sidebar_collapsed:
            return
        if collapsed:
            self._sidebar_width = view.clamp_sidebar_width(self.scope_sidebar.width())
            self.filter_panel.set_scope_pinned(None)
            self.scope_sidebar.hide()
        else:
            self.scope_sidebar.show()
            self.filter_panel.set_scope_pinned(self._scope_layout)
        self.sidebar_collapsed = collapsed
        if not collapsed:
            self._set_sidebar_width(self._sidebar_width)

    def _toggle_sidebar(self) -> None:
        self.set_sidebar_collapsed(not self.sidebar_collapsed)

    def _pin_from_picker(self) -> None:
        self._toggle_sidebar()
        self.filter_panel.accept()
        if not self.sidebar_collapsed:
            self.sidebar.setFocus()

    def set_inspector_collapsed(self, collapsed: bool) -> None:
        if collapsed == self._inspector_collapsed:
            return
        if collapsed:
            self._inspector_width = self.detail.width()
            self.detail.hide()
            self.inspector_show_button.show()
            self.inspector_show_button.setFocus()
        else:
            self.inspector_show_button.hide()
            self.detail.show()
            total = sum(self.inspector_splitter.sizes())
            self.inspector_splitter.setSizes(
                [max(total - self._inspector_width, 1), self._inspector_width]
            )
            self.detail.collapse_button.setFocus()
        self._inspector_collapsed = collapsed

    def _build_footer(self) -> QWidget:
        foot = QFrame()
        foot.setObjectName("footer")
        lay = QHBoxLayout(foot)
        lay.setContentsMargins(theme.GUTTER, theme.SP_M, theme.GUTTER, theme.SP_M)
        lay.setSpacing(theme.SP_M)
        info = QLabel()
        info.setPixmap(make_icon("info", theme.color("gold"), 16).pixmap(16, 16))
        lay.addWidget(info, 0, Qt.AlignmentFlag.AlignTop)
        text = QVBoxLayout()
        text.setSpacing(theme.SP_XS)
        self.selection_text = QLabel()  # what the sidebar selection shows
        self.selection_text.setObjectName("selectionText")
        # Never let a long selection summary widen the dialog; it clips instead.
        self.selection_text.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.selection_text.setMinimumWidth(0)
        text.addWidget(self.selection_text)
        self.footer_text = QLabel("Coverage —")
        self.footer_text.setObjectName("footerText")
        self.footer_text.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        text.addWidget(self.footer_text)
        lay.addLayout(text, 1)
        self.details_btn = QPushButton("Coverage details")
        self.details_btn.clicked.connect(self._show_details)
        lay.addWidget(self.details_btn)
        self.warnings_btn = QPushButton()
        self.warnings_btn.clicked.connect(self._show_warnings)
        self.warnings_btn.hide()
        lay.addWidget(self.warnings_btn)
        close = QPushButton("Close")
        close.clicked.connect(self.accept)
        lay.addWidget(close)
        return foot

    # ---- scanning -----------------------------------------------------------

    def _refresh_saves(self) -> str:
        """Preserve selection by path when saves change order on disk."""
        self._save_warning = ""
        try:
            paths = self._saves() if self._saves else []
        except OSError:
            paths = []
            self._save_warning = "Unable to list saves for this profile."
        if self.selected_save and self.selected_save not in paths:
            if not self._save_warning:
                self._save_warning = (
                    f"{os.path.basename(self.selected_save)} is no longer in this profile."
                )
            self._select_save("")
        if self.selected_save:
            caption = view.save_caption(os.path.basename(self.selected_save))
            metrics = self.save_button.fontMetrics()
            suffix = " · Browse…"
            width = self.save_button.width() - 24 - metrics.horizontalAdvance(suffix)
            elided = metrics.elidedText(caption, Qt.TextElideMode.ElideRight, width)
            self.save_button.setText(elided.replace("&", "&&") + suffix)
            self.save_button.setToolTip(self.selected_save)
        else:
            self.save_button.setText("Browse saves… · No save selected")
            self.save_button.setToolTip("Select a save to check MCM and Favorites hotkeys.")
        self.publish_viewer_button.setText(
            "Publish selected save to viewer"
            if self.selected_save
            else "Publish profile-only snapshot to viewer"
        )
        return self.selected_save

    def _select_save(self, path: str) -> None:
        """Change the transient selection and invalidate a different published save."""
        self.selected_save = path
        self._scan_save_revision = None
        if self._viewer_selection_changed is not None:
            try:
                self._viewer_selection_changed(path)
            except Exception as exc:  # noqa: BLE001 - organizer or output failure
                QMessageBox.warning(self, "Cannot invalidate viewer snapshot", str(exc))

    def _open_save_browser(self) -> None:
        if self._closing or self._scan_active or self._save_browser or self._saves is None:
            return
        browser = SaveBrowserDialog(self, self._saves, self.selected_save, self._profile)
        self._save_browser = browser
        browser.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        browser.finished.connect(self._save_browser_finished)
        browser.open()

    def _save_browser_finished(self, code: int) -> None:
        browser = self._save_browser
        self._save_browser = None
        if browser is not None and not self._closing and code == QDialog.DialogCode.Accepted:
            self._select_save(browser.selected_path)
            self.rescan()

    def _publish_viewer_snapshot(self) -> None:
        """Publish the last successful scan only after an explicit user action."""
        if self._publish_viewer is None or self._full is None or self._scan_active or self._status:
            return
        if self.selected_save and (
            self._scan_save_revision is None
            or save_revision(self.selected_save) != self._scan_save_revision
        ):
            self._select_save(self.selected_save)
            QMessageBox.warning(self, "Save changed", "Rescan the selected save before publishing.")
            return
        try:
            self._publish_viewer(
                self._full,
                self.selected_save,
                self._hidden,
                self._hidden_mods,
                self._scan_save_revision,
            )
        except Exception as exc:  # noqa: BLE001 - organizer or output failure
            if self.selected_save and save_revision(self.selected_save) != self._scan_save_revision:
                self._select_save(self.selected_save)
            QMessageBox.warning(self, "Cannot publish viewer snapshot", str(exc))
            return
        mode = "Selected save" if self.selected_save else "Profile-only"
        QMessageBox.information(
            self,
            "Viewer snapshot published",
            f"{mode} snapshot published. Refresh the viewer to read it or relaunch to rescan.",
        )

    def _write_browser_snapshot(self, target: Path | None = None) -> Path | None:
        """Export the current successful scan with its visibility and save selection."""
        if (
            self._export_browser is None
            or self._full is None
            or self._scan_active
            or self._status
            or self._closing
        ):
            return None
        if self.selected_save and (
            self._scan_save_revision is None
            or save_revision(self.selected_save) != self._scan_save_revision
        ):
            QMessageBox.warning(self, "Save changed", "Rescan the selected save before exporting.")
            return None
        try:
            return self._export_browser(
                self._full,
                self.selected_save,
                self._hidden,
                self._hidden_mods,
                self._scan_save_revision,
                target,
            )
        except Exception as exc:  # noqa: BLE001 - organizer or output failure
            QMessageBox.warning(self, "Cannot export browser viewer", str(exc))
            return None

    def _open_browser(self) -> None:
        path = self._write_browser_snapshot()
        if path is not None and not QDesktopServices.openUrl(QUrl.fromLocalFile(str(path))):
            QMessageBox.warning(
                self, "Cannot open browser viewer", "The browser could not be opened."
            )

    def _export_browser_viewer(self) -> None:
        filename, _ = QFileDialog.getSaveFileName(
            self, "Export browser viewer", "keybind-viewer.html", "HTML documents (*.html)"
        )
        if not filename:
            return
        target = Path(filename)
        if not target.suffix:
            target = target.with_suffix(".html")
        if self._write_browser_snapshot(target) is not None:
            QMessageBox.information(self, "Browser viewer exported", "Browser viewer saved.")

    def _open_viewer_key(self):
        from ..viewer_key import load
        from .viewer_key import ViewerKeyDialog

        try:
            settings = load(*self._viewer_settings)
        except (ValueError, OSError) as exc:
            QMessageBox.warning(self, "Cannot read Magelight settings", str(exc))
            return
        notes = [c.picker_note for c in self._full.cant_read if c.picker_note]
        ViewerKeyDialog(self, settings, self._full.binds, " ".join(notes)).open()

    def rescan(self) -> None:
        if self._closing or self._scan_active or self._save_browser is not None:
            return
        self._scan_active = True
        self.rescan_btn.setEnabled(False)
        self.save_button.setEnabled(False)
        self.viewer_button.setEnabled(False)
        self.publish_viewer_button.setEnabled(False)
        self.open_browser_button.setEnabled(False)
        self.export_browser_button.setEnabled(False)
        if self._pages.currentWidget() is self._initial_page:
            self.retry_btn.setEnabled(False)
            self.retry_btn.hide()
            self.initial_progress.show()
        self._show_message("Scanning…")
        QGuiApplication.processEvents()
        if self._closing:
            return
        try:
            path = self._refresh_saves()
            revision = (
                save_revision(path)
                if path and (self._publish_viewer or self._export_browser)
                else None
            )
            if (
                path
                and self._scan_save_revision is not None
                and self._scan_save_revision != revision
            ):
                self._select_save(path)
            self._scan_save_revision = revision
            snap = capture(self._vfs_source(), include_save_sources=bool(path))
        except Exception as exc:  # noqa: BLE001 - an organizer failure must not close MO2
            self._failed(f"{type(exc).__name__}: {exc}")
            self._enable_scan_controls()
            return
        if self._closing:
            return
        self._worker = ScanWorker(
            snap, copy.deepcopy(self._overrides), save_path=path, profile=self._profile
        )
        self._worker.done.connect(self._scanned)
        self._worker.failed.connect(self._failed)
        self._worker.finished.connect(self._enable_scan_controls)
        self._worker.start()

    def _enable_scan_controls(self) -> None:
        """Restore controls only when rescan() can accept the next selection."""
        self._scan_active = False
        self.rescan_btn.setEnabled(True)
        self.save_button.setEnabled(self._saves is not None)
        self.retry_btn.setEnabled(True)
        self.publish_viewer_button.setEnabled(
            self._publish_viewer is not None and self._full is not None and not self._status
        )
        for action in (self.open_browser_button, self.export_browser_button):
            action.setEnabled(
                self._export_browser is not None and self._full is not None and not self._status
            )

    def _scanned(self, result: ScanResult) -> None:
        if self._save_warning:
            result.warnings.append(self._save_warning)
        self._status = ""
        self._set_stale(False)
        # The worker saw the overrides as of scan start; keep any made since.
        self._full = reapply(result, self._overrides)
        self._resize_key_column()
        for col, label in (
            (COL_CONTEXT, "context"),
            (COL_SOURCE, "source"),
            (COL_SET_IN, "set_in"),
        ):
            metrics = QFontMetrics(
                theme.font(theme.BODY, theme.FS_XS if col == COL_SET_IN else theme.FS_SM)
            )
            width = max(
                (metrics.horizontalAdvance(view.cell_text(b, label)) for b in self._full.binds),
                default=0,
            )
            self._text_column_targets[col] = max(
                self._text_column_minima[col], width + 2 * theme.SP_S
            )
        self._fit_text_columns()
        self.viewer_button.setEnabled(self._viewer_settings is not None)
        unread = sum(not c.partial for c in self._full.cant_read)
        partial = sum(c.partial for c in self._full.cant_read)
        skipped = sum(self._full.skipped.values())
        self.footer_text.setText(
            f"Coverage · {unread} unread · {partial} partial · {skipped} skipped"
        )
        self.footer_text.setToolTip(view.footer_text(self._full))
        n = len(result.warnings)
        self.warnings_btn.setText(f"{n} warning{'s' * (n != 1)}")
        self.warnings_btn.setVisible(bool(n))
        self._apply_contexts()
        if self._pages.currentWidget() is self._initial_page:
            self._pages.setCurrentWidget(self._main_page)
            for shortcut in self._main_shortcuts:
                shortcut.setEnabled(True)

    # ---- contexts -----------------------------------------------------------

    def _context_chosen(self, context: str) -> None:
        """The detail pane's dropdown: set the selected bind's context; "" clears it."""
        b = self._current()
        if b is not None:
            self.set_bind_override(b.stable_key, context or None)

    def _build_contexts_window(self) -> None:
        """The hidden Mod contexts window, with the group and filter the store remembers."""
        group = self._store.get("contexts_group", "None")
        only = self._store.get("contexts_overridden_only", "") == "1"
        w = ModContextsWindow(self, group if group in view.MOD_GROUPINGS else "None", only)
        # A dropdown's signal makes a rebuild that destroys that dropdown, so apply it after
        # the signal returns.
        w.mod_chosen.connect(
            lambda mod, context: QTimer.singleShot(
                0, lambda: self.set_mod_override(mod, context or None)
            )
        )
        w.key_chosen.connect(
            lambda key, context: QTimer.singleShot(
                0, lambda: self.set_bind_override(key, context or None)
            )
        )
        w.clear_confirmed.connect(self.clear_overrides)
        self.contexts_window = w

    def open_contexts(self) -> None:
        """Show the Mod contexts window, up to date and scrolled to the top."""
        w = self.contexts_window
        self._update_contexts_window()
        w.scroll_to_top()
        w.show()
        w.raise_()
        w.activateWindow()

    def _update_contexts_window(self) -> None:
        if self._full is not None:
            self.contexts_window.set_binds(
                self._full.binds, self._overrides, view.context_choices(self._full.binds)
            )

    def set_bind_override(self, stable_key: str, context: str | None) -> None:
        """Set one bind's context, or clear it with None."""
        self._set_overrides(with_override(self._overrides, "binds", stable_key, context))

    def set_mod_override(self, mod: str, context: str | None) -> None:
        """Set a whole mod's context, or clear it with None."""
        self._set_overrides(with_override(self._overrides, "mods", mod, context))

    def clear_overrides(self) -> None:
        """Remove every override, stale ones included."""
        self._set_overrides({"binds": {}, "mods": {}})

    def _set_overrides(self, overrides: Overrides) -> None:
        """Keep the overrides and show the scan again with them applied; no rescan."""
        self._overrides = overrides
        # MO2 can launch the game while this modeless window is still open.
        self._store.set("context_overrides", dump_overrides(overrides))
        if self._full is not None:
            self._full = reapply(self._full, overrides)
            self._apply_contexts()

    def _toggle_context(self, ctx: str) -> None:
        self.set_hidden(self._hidden ^ {ctx})

    def _context_visibility_changed(self, item) -> None:
        hidden = set(self._hidden)
        if item.checkState() == Qt.CheckState.Checked:
            hidden.discard(item.text())
        else:
            hidden.add(item.text())
        self.set_hidden(hidden)

    def _restore_visibility(self) -> None:
        self._hidden_mods.clear()
        self._store.set("excluded_mods", "")
        self.set_hidden(())

    def _mod_visibility_changed(self, item) -> None:
        if item.checkState() == Qt.CheckState.Checked:
            self._hidden_mods.discard(item.text())
        else:
            self._hidden_mods.add(item.text())
        self._store.set("excluded_mods", "\n".join(sorted(self._hidden_mods)))
        self._apply_contexts()

    def set_hidden(self, hidden) -> None:
        """Hide exactly these contexts (others shown)."""
        self._hidden = set(hidden)
        self._store.set("hidden_contexts", "\n".join(sorted(self._hidden)))
        self._apply_contexts()

    def _apply_contexts(self) -> None:
        if self._full is None:
            return
        result = view.visible(
            self._full,
            self._hidden,
            self._hidden_mods,
            assume_defaults=self.assume_defaults.isChecked(),
        )
        count = sum(f.severity is Severity.ASSUMED for f in result.findings)
        self.assume_defaults.setText(
            "Include assumed" + (f" ({count})" if self.assume_defaults.isChecked() else "")
        )
        self.result = result
        self._by_id = {b.id: b for b in result.binds}
        self.sidebar.set_rows(
            view.build_tree(self._full, self._hidden, self._hidden_mods, shown=result)
        )
        contexts = {b.context for b in self._full.binds}
        mods = {b.mod for b in self._full.binds}
        self.visibility_dialog.set_visibility(contexts, self._hidden, mods, self._hidden_mods)
        hidden_count = len(contexts & self._hidden) + len(mods & self._hidden_mods)
        self.visibility_button.setText(
            f"Visibility · {hidden_count} hidden" if hidden_count else "Visibility"
        )
        self.visibility_button.setToolTip(
            "Hidden contexts and mods are excluded from conflict analysis.\n"
            + "\n".join(sorted((contexts & self._hidden) | (mods & self._hidden_mods)))
        )
        self._update_contexts_window()
        s, self._summary_rows = summary_with_rows(result)
        self.pills["binds"].setText(f"{s.binds} binds")
        self.pills["conflicts"].setText(f"{s.conflicts} conflicts · {s.conflict_binds} binds")
        self.pills["overlaps"].setText(f"{s.overlaps} overlap{'s' if s.overlaps != 1 else ''}")
        self.pills["sources"].setText(f"{s.sources} sources")
        self.pills["modifier"].setText(
            f"{s.modifier_warnings} modifier warning{'s' if s.modifier_warnings != 1 else ''}"
        )
        self.pills["unbound"].setText(f"{s.unbound} unbound")
        self.pills["unpaired"].setText(f"{s.unpaired} unpaired")
        self._refresh()

    def _failed(self, message: str) -> None:
        self._show_message(f"The scan failed: {message}")
        if self._pages.currentWidget() is self._initial_page:
            self.initial_progress.hide()
            self.retry_btn.show()

    def _set_stale(self, stale: bool) -> None:
        """Grey the pills while a scan runs or after it fails: they count the last good scan."""
        for pill in self.pills.values():
            pill.setProperty("stale", stale)
            pill.style().unpolish(pill)
            pill.style().polish(pill)
            hint = (
                "Filter by this count. Select again to clear."
                if isinstance(pill, QPushButton)
                else ""
            )
            pill.setToolTip("From the previous scan" if stale else hint)
            pill.setEnabled(not stale)

    def _show_message(self, text: str) -> None:
        self._status = text
        self._set_stale(self.result is not None)
        self.detail.show_detail(None)
        self.message.setText(text)
        self.stack.setCurrentWidget(self.message)
        if self._pages.currentWidget() is self._initial_page:
            self.initial_status.setText(text)

    # ---- table --------------------------------------------------------------

    def _set_category(self, key: str) -> None:
        if self._category:
            self.pills[self._category].setChecked(False)
        self._category = key
        if key:
            self.pills[key].setChecked(True)
        self._refresh()

    def current_filter(self) -> view.Filter:
        return view.Filter(
            self._query_text(),
            self.devices,
            self.conflicts_only.isChecked(),
            self.modifiers,
            self.key_filter,
            self.key_groups,
            self._summary_rows.get(self._category),
            self.sources,
            self.set_ins,
        )

    def _query_text(self) -> str:
        """The box text, or the last text that parsed while the box holds a bad one."""
        text = self.filter_box.text()
        return self._valid_text if view.Filter(text).error else text

    def _search_changed(self) -> None:
        """Return to live search when editing the submitted query."""
        self._query_committed = False
        self._filter_timer.start()

    def _commit_query(self) -> None:
        """Apply a submitted query immediately and expose its removable chip."""
        self._filter_timer.stop()
        text = self.filter_box.text()
        self._query_committed = bool(text.strip()) and view.Filter(text).error is None
        self._refresh()

    def _show_query_error(self) -> None:
        """Outline the box and say what is wrong; the table keeps the last valid filter."""
        text = self.filter_box.text()
        error = view.Filter(text).error
        if error is None:
            self._valid_text = text
        self.filter_box.setProperty("queryError", error is not None)
        self.filter_box.setToolTip(
            f"{error.message} (at character {error.pos + 1})" if error else ""
        )
        style = self.filter_box.style()
        style.unpolish(self.filter_box)
        style.polish(self.filter_box)

    def _resize_key_column(self) -> None:
        """Use the scan and grouping mode to size the Key column unless manually resized."""
        if self._full is not None and self.tree.columnWidth(COL_KEY) == self._auto_key_width:
            self._auto_key_width = BindDelegate.key_width(
                self._full, grouped_by_key=self.grouping.currentText() == "Key"
            )
            self.tree.setColumnWidth(COL_KEY, self._auto_key_width)

    def _grouping_changed(self, _grouping: str) -> None:
        col = next(col for col, name in view.SORTABLE.items() if name == self._sort_col)
        self.model.set_sort(col, self._descending, grouped_by_key=_grouping == "Key")
        self._resize_key_column()
        self._refresh()

    def _refresh(self) -> None:
        if self.result is None:
            return
        keep = self._current()
        keep_group = self._group_at(self.tree.currentIndex())
        self._show_query_error()
        flt = self.current_filter()
        binds = [
            b
            for b in self.result.binds
            if flt.accepts(b, self.result)
            and view.in_selection(b, self.sidebar.selection, self._hidden)
        ]
        self._set_selection_text(len(binds))
        self._refresh_filter_chips()
        self._sync_findings()
        self._update_filter_counts()
        groups = view.group(
            binds, self.result, self.grouping.currentText(), self._sort_col, self._descending
        )
        with QSignalBlocker(self.tree):
            self.model.rebuild(groups, self.result)
            for row, group in self.model.groups.items():
                self.tree.setFirstColumnSpanned(row, QModelIndex(), True)
                self.tree.setExpanded(
                    self.model.index(row, 0), group.identity not in self._folded_groups
                )
        self.expand_groups.setEnabled(bool(self.model.groups))
        self.collapse_groups.setEnabled(bool(self.model.groups))
        if self._status:
            pass  # a scan is running or failed: keep saying so
        elif not binds:
            if not self._full.binds:
                self.message.setText("No keybinds found in this profile.")
            elif not self.result.binds:
                self.message.setText("All bindings are hidden. Check Visibility.")
            else:
                self.message.setText("No binds match this filter.")
            self.stack.setCurrentWidget(self.message)
        else:
            self.stack.setCurrentWidget(self.tree)
        target = self._find_row(keep.id if keep else None)
        if (
            target is not None
            and target.parent().isValid()
            and not self.tree.isExpanded(target.parent())
        ):
            target = target.parent()
        if target is None and keep_group is not None:
            target = next(
                (
                    self.model.index(row, 0)
                    for row, group in self.model.groups.items()
                    if group.identity == keep_group.identity
                ),
                None,
            )
        if target is None:
            target = self._first_bind()
        if self._status:
            self.detail.show_detail(None)  # the table is hidden; don't show its old details
        elif target is not None and target.isValid():
            self.tree.setCurrentIndex(target)
            self.tree.scrollTo(target)
        else:
            self.detail.show_detail(None)

    def _set_selection_text(self, shown: int) -> None:
        """Show the selection and counts of hidden contexts and mods in this scan."""
        n_hidden = len(self._hidden.intersection(b.context for b in self._full.binds))
        parts = [
            f"Showing {shown} of {len(self.result.binds)}",
            self._scope_label(shown),
            view.hidden_text(n_hidden),
        ]
        hidden = sorted(
            self._hidden_mods.intersection(b.mod for b in self._full.binds), key=str.casefold
        )
        if hidden:
            parts.append(f"{len(hidden)} mod{'s' if len(hidden) != 1 else ''} hidden")
        self.selection_text.setToolTip("\n".join(hidden))
        self.selection_text.setText(" · ".join(p for p in parts if p))

    def _first_bind(self) -> QModelIndex | None:
        for row in range(self.model.rowCount()):
            idx = self.model.index(row, 0)
            if idx.data(KIND_ROLE) == "bind":
                return idx
            if self.tree.isExpanded(idx) and self.model.rowCount(idx):
                return self.model.index(0, 0, idx)
        return self.model.index(0, 0) if self.model.rowCount() else None

    def _group_at(self, index: QModelIndex) -> view.Group | None:
        if index.data(KIND_ROLE) == "group" and not index.parent().isValid():
            return self.model.groups.get(index.row())
        return None

    def _group_expanded(self, index: QModelIndex) -> None:
        group = self._group_at(index)
        if group is not None:
            self._folded_groups.discard(group.identity)

    def _group_collapsed(self, index: QModelIndex) -> None:
        group = self._group_at(index)
        if group is not None:
            self._folded_groups.add(group.identity)
            if self.tree.currentIndex().parent() == index:
                self.tree.setCurrentIndex(index)

    def _expand_groups(self, expanded: bool) -> None:
        """Fold or unfold all sections currently in the table, retaining their rows."""
        for row in self.model.groups:
            self.tree.setExpanded(self.model.index(row, 0), expanded)

    def _find_row(self, bind_id) -> QModelIndex | None:
        if bind_id is None:
            return None
        hits = self.model.match(
            self.model.index(0, 0),
            ID_ROLE,
            bind_id,
            1,
            Qt.MatchFlag.MatchExactly | Qt.MatchFlag.MatchRecursive,
        )
        return hits[0] if hits else None

    def jump_to(self, bind_id: int) -> None:
        """Select a bind; if the filters hide it, clear them and show All first."""
        if bind_id not in self._by_id:
            self.detail.show_notice("This binding is hidden or unavailable. Check Visibility.")
            return
        target = self._find_row(bind_id)
        cleared = target is None
        if target is None:
            self.clear_filters()
            target = self._find_row(bind_id)
        if target is not None:
            if target.parent().isValid():
                self.tree.setExpanded(target.parent(), True)
            self.tree.setCurrentIndex(target)
            self.tree.scrollTo(target)
            if cleared:
                self.detail.show_notice("Filters cleared to show the selected binding.")

    def _sort_clicked(self, col: int) -> None:
        name = view.SORTABLE.get(col)
        if name is not None:
            self._descending = (not self._descending) if name == self._sort_col else False
            self._sort_col = name
            self.model.set_sort(
                col, self._descending, grouped_by_key=self.grouping.currentText() == "Key"
            )
            self._refresh()

    def _bind_at(self, index: QModelIndex):
        return self._by_id.get(index.data(ID_ROLE)) if index.isValid() else None

    def _current(self):
        return self._bind_at(self.tree.currentIndex())

    def _selected(self, current: QModelIndex, _previous=None) -> None:
        b = self._bind_at(current)
        if b is None:
            self.detail.show_detail(None)
            return
        sev = view.row_severity(b, self.result)
        self.detail.show_detail(
            view.detail(b, self.result),
            sev is Severity.CONFLICT,
            b.chord is not None,
            view.context_choices(self._full.binds),
            view.override_label(b),
        )

    def _fit_text_columns(self, changed: int = -1) -> None:
        """Grow metadata to its measured width where space permits, then share remaining space."""
        if self._fitting_columns or changed in (COL_MOD, COL_ACTION):
            return
        if changed in self._text_column_minima:
            self._manual_text_columns.add(changed)
        self._fitting_columns = True
        try:
            auto = {
                col: width
                for col, width in self._text_column_minima.items()
                if col not in self._manual_text_columns
            }
            fixed = sum(
                self.tree.columnWidth(col)
                for col in range(self.model.columnCount())
                if col not in auto and col not in (COL_MOD, COL_ACTION)
            )
            extra = max(0, self.tree.viewport().width() - fixed - sum(auto.values()) - 320)
            for col, width in auto.items():
                growth = min(extra, self._text_column_targets[col] - width)
                self.tree.setColumnWidth(col, width + growth)
                extra -= growth
            other = sum(
                self.tree.columnWidth(col)
                for col in range(self.model.columnCount())
                if col not in (COL_MOD, COL_ACTION)
            )
            available = max(180, self.tree.viewport().width() - other)
            self.tree.setColumnWidth(COL_MOD, available // 2)
            self.tree.setColumnWidth(COL_ACTION, available - available // 2)
        finally:
            self._fitting_columns = False

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        if hasattr(self, "_summary_layout"):
            self._summary_layout.setDirection(
                QBoxLayout.Direction.LeftToRight
                if self.width() >= 1180
                else QBoxLayout.Direction.TopToBottom
            )

    def eventFilter(self, obj, event) -> bool:
        """Handle search submission, sidebar resizing and keyboard tree activation."""
        if (
            obj is self.filter_box
            and event.type() == QEvent.Type.KeyPress
            and event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter)
        ):
            # Consume Enter before QDialog can activate the default Browse saves button.
            self._commit_query()
            event.accept()
            return True
        if obj is self.tree.viewport() and event.type() == QEvent.Type.Resize:
            self._fit_text_columns()
        if (
            obj is self.scope_sidebar
            and event.type() == QEvent.Type.Resize
            and not self.sidebar_collapsed
        ):
            # setSizes() can leave the splitter's list past the sidebar's min/max; re-sync it.
            width, total = self.scope_sidebar.width(), sum(self.splitter.sizes())
            if self.splitter.sizes()[0] != width:
                self.splitter.setSizes([width, max(total - width, 1)])
            return False
        if obj is self._handle:
            if event.type() == QEvent.Type.MouseButtonDblClick:
                self.reset_sidebar_width()
            return False
        if event.type() == QEvent.Type.KeyPress:
            if obj is self.tree and self._group_at(self.tree.currentIndex()) is not None:
                if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_Space):
                    index = self.tree.currentIndex().siblingAtColumn(0)
                    self.tree.setExpanded(index, not self.tree.isExpanded(index))
                    return True
            self._key_activation = event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter)
        elif event.type() in (QEvent.Type.MouseButtonPress, QEvent.Type.MouseButtonDblClick):
            self._key_activation = False
        return False

    def _clicked(self, index: QModelIndex) -> None:
        if self._group_at(index) is not None:
            self.tree.setExpanded(index, not self.tree.isExpanded(index))
        elif index.column() == COL_OPEN:
            self._open(self._bind_at(index))

    def _activated(self, index: QModelIndex) -> None:
        # A mouse activation of the open icon already opened on click;
        # Enter on it, or activation of any other cell, opens here.
        if index.column() != COL_OPEN or self._key_activation:
            self._open(self._bind_at(index))
        self._key_activation = False

    # ---- actions ------------------------------------------------------------

    def _open(self, b) -> None:
        """Open the bind's real file at its line: VS Code, the user's editor, or the OS app."""
        if b is None or not b.source.can_open:
            return
        path = b.source.real_path
        if not os.path.isfile(path):
            self.detail.show_notice("This file is gone since the scan. Rescan to refresh.")
            return
        line = b.source.line
        done = self._open_at(path, line, self._editor_command)
        if done.ok:
            self.detail.show_notice(
                f"Opened in {done.editor}" + (f" at line {line}." if line else ".")
            )
            return
        QDesktopServices.openUrl(QUrl.fromLocalFile(path))
        why = f"{done.editor} could not start ({done.error})" if done.error else "VS Code not found"
        where = f"; look for {b.source.setting} on line {line}" if line else ""
        self.detail.show_notice(f"{why}. Opened in the default app{where}.")

    def _show_in_folder(self) -> None:
        b = self._current()
        if b is None or not b.source.real_path:
            return
        self._show_source_folder(b.source)

    def _show_source_folder(self, source) -> None:
        path = os.path.normpath(source.real_path)
        if sys.platform == "win32" and os.path.exists(path):
            subprocess.Popen(["explorer", "/select,", path])  # noqa: S603,S607
        else:
            QDesktopServices.openUrl(QUrl.fromLocalFile(os.path.dirname(path)))

    def _copy_path(self) -> None:
        b = self._current()
        if b is not None and b.source.real_path:
            self._copy_source_path(b.source)
            self.detail.show_notice("Path copied.")

    def _copy_source_path(self, source) -> None:
        QGuiApplication.clipboard().setText(source.real_path)

    def _show_details(self) -> None:
        """Known limits and every mod skipped or not read, in a scrollable window."""
        box = QDialog(self)
        box.setObjectName("detailsBox")
        box.setWindowTitle("Known limits")
        box.resize(640, 480)
        lay = QVBoxLayout(box)
        text = QPlainTextEdit(view.footer_details(self._full or ScanResult([], [], {})))
        text.setReadOnly(True)
        lay.addWidget(text, 1)
        close = QPushButton("Close")
        close.clicked.connect(box.accept)
        lay.addWidget(close, 0, Qt.AlignmentFlag.AlignRight)
        self.details_box = box
        box.open()

    def _show_warnings(self) -> None:
        if not self._full or not self._full.warnings:
            return
        box = QMessageBox(self)
        box.setWindowTitle("Scan warnings")
        n = len(self._full.warnings)
        box.setText(
            f"{n} file{'s' * (n != 1)} or setting{'s' * (n != 1)} could not be read "
            "as expected. Their other binds are still listed."
        )
        box.setDetailedText("\n".join(self._full.warnings))
        box.exec()

    # ---- persistence --------------------------------------------------------

    def _restore(self) -> None:
        geometry = self._store.get("geometry", "")
        if geometry:
            self.restoreGeometry(QByteArray.fromHex(geometry.encode("ascii")))
        self.grouping.setCurrentText(self._store.get("group_by", "Key"))
        self.device.set_checked(set(self._store_names("device")) & set(view.DEVICES))
        self.keys_popup.set_checked(
            self._store.get("key_filter", None) or (),
            self._store_names("modifiers"),
            self._store.get("key_groups", None) or (),
        )
        self.source_facet.set_checked(self._store.get("source_filters", None) or ())
        self.set_in_facet.set_checked(self._store.get("set_in_filters", None) or ())
        self._keys_changed()
        self._hidden = {
            c for c in str(self._store.get("hidden_contexts", "") or "").split("\n") if c
        }
        # Keep the 1.5.0 storage key so existing exclusions become hidden mods.
        self._hidden_mods = set(str(self._store.get("excluded_mods", "") or "").splitlines())
        self._overrides = load_overrides(self._store.get("context_overrides"))

    def _store_names(self, key: str) -> list[str]:
        """Names saved under ``key``: a space-joined string, or a list a settings store kept."""
        value = self._store.get(key, "") or ""
        return value.split() if isinstance(value, str) else [str(v) for v in value]

    def _save(self) -> None:
        self._store.set("assume_defaults", "1" if self.assume_defaults.isChecked() else "")
        self._store.set("geometry", bytes(self.saveGeometry().toHex()).decode("ascii"))
        self._store.set("group_by", self.grouping.currentText())
        self._store.set("device", " ".join(name for name in view.DEVICES if name in self.devices))
        self._store.set("key_filter", sorted(self.key_filter))
        self._store.set("key_groups", sorted(self.key_groups))
        self._store.set("source_filters", sorted(self.sources))
        self._store.set("set_in_filters", sorted(self.set_ins))
        self._store.set("modifiers", " ".join(sorted(self.modifiers)))
        self._store.set("hidden_contexts", "\n".join(sorted(self._hidden)))
        self._store.set("context_overrides", dump_overrides(self._overrides))
        self._store.set("contexts_group", self.contexts_window.grouping.value())
        self._store.set(
            "contexts_overridden_only",
            "1" if self.contexts_window.overridden_only.isChecked() else "",
        )

    def done(self, code: int) -> None:
        self._closing = True
        if self._save_browser is not None:
            self._save_browser.reject()
        self._save()
        self.contexts_window.hide()
        self.filter_panel.reject()
        self.visibility_dialog.reject()
        worker = self._worker
        if worker is not None and worker.isRunning():
            worker.done.disconnect()
            worker.failed.disconnect()
            worker.finished.disconnect(self._enable_scan_controls)
            worker.finished.connect(lambda: _ORPHANS.discard(worker))
            # Prune too, in case one finished before its cleanup was connected.
            _ORPHANS.difference_update([w for w in _ORPHANS if w.isFinished()])
            if not worker.isFinished():
                _ORPHANS.add(worker)
        super().done(code)


_SHOWN: dict[str, object] = {}  # "dialog": the open KeybindDialog, "key": its profile


def show_once(key: str, make: Callable[[], "KeybindDialog"]) -> "KeybindDialog":
    """Show the dialog modeless, so MO2 stays usable while it is open.

    Opening it again brings the open one to the front; for another profile
    the old one closes and a new one scans that profile.
    """
    dialog = _SHOWN.get("dialog")
    if dialog is not None and _SHOWN.get("key") == key:
        dialog.showNormal() if dialog.isMinimized() else dialog.show()
        dialog.raise_()
        dialog.activateWindow()
        return dialog
    if dialog is not None:
        dialog.reject()
    dialog = make()
    dialog.setModal(False)
    _SHOWN.update(dialog=dialog, key=key)

    def closed(_code, d=dialog):
        if _SHOWN.get("dialog") is d:
            _SHOWN.clear()
        d.deleteLater()

    dialog.finished.connect(closed)
    dialog.show()
    return dialog


def _esc(text: str) -> str:
    return text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
