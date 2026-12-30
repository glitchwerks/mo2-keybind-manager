"""Read-only save picker with a small metadata catalog and lazy preview."""

from __future__ import annotations

from collections import deque
from datetime import UTC, datetime
from pathlib import Path
from typing import Callable

from PyQt6.QtCore import QSignalBlocker, Qt, QTimer
from PyQt6.QtGui import QImage, QKeySequence, QPixmap, QShortcut
from PyQt6.QtWidgets import (
    QAbstractItemView,
    QComboBox,
    QDialog,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QSplitter,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from ..save_browser import SaveEntry, read_entry, read_thumbnail
from . import theme

_PATH_ROLE = Qt.ItemDataRole.UserRole
_CATALOG_BATCH = 16
_SAVE_TYPES = ("Manual", "Auto", "Quick", "Other")


def _date_text(entry: SaveEntry) -> str:
    if entry.saved_at is None:
        return "Unknown"
    try:
        return entry.saved_at.astimezone().strftime("%Y-%m-%d %H:%M")
    except (OverflowError, OSError, ValueError):
        return entry.saved_at.isoformat(sep=" ", timespec="minutes")


class _Preview(QLabel):
    """Keep the original thumbnail so resizing cannot progressively degrade it."""

    def __init__(self):
        super().__init__()
        self._source = QPixmap()
        self.setMinimumHeight(144)
        self.setMaximumHeight(192)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.setTextFormat(Qt.TextFormat.PlainText)
        self.setWordWrap(True)
        self.setAccessibleName("Save screenshot")

    def show_thumbnail(self, thumbnail, empty_text: str):
        self._source = QPixmap()
        if thumbnail is not None:
            width, height, pixels = thumbnail
            image = QImage(pixels, width, height, width * 4, QImage.Format.Format_RGBX8888)
            self._source = QPixmap.fromImage(image.copy())
        if self._source.isNull():
            self.setText(empty_text)
        else:
            self._scale()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._scale()

    def _scale(self):
        if not self._source.isNull():
            self.setPixmap(
                self._source.scaled(
                    self.contentsRect().size(),
                    Qt.AspectRatioMode.KeepAspectRatio,
                    Qt.TransformationMode.SmoothTransformation,
                )
            )


class SaveBrowserDialog(QDialog):
    """A transient selection. Only accepting commits a save path for the parent scan."""

    def __init__(
        self,
        parent: QWidget | None,
        saves: Callable[[], list[str]],
        selected_path: str,
        profile: str,
    ) -> None:
        super().__init__(parent)
        theme.load_fonts()
        self.setObjectName("detailsBox")
        self.setWindowTitle("Browse saves")
        self.setStyleSheet(theme.stylesheet())
        self.setFont(theme.font(theme.BODY, theme.FS_SM))
        self.setModal(True)
        self.resize(980, 620)
        self.selected_path = selected_path
        self._saves = saves
        self._entries: dict[str, SaveEntry] = {}
        self._pending: deque[str] | None = None
        self._target_path = ""
        self._previewed_path = ""
        self._listing_error = ""
        self._total = 0
        self.loading = False

        layout = QVBoxLayout(self)
        layout.setContentsMargins(theme.SP_L, theme.SP_L, theme.SP_L, theme.SP_L)
        layout.setSpacing(theme.SP_M)
        profile_label = QLabel(f"Profile: {profile}")
        profile_label.setObjectName("profile")
        profile_label.setTextFormat(Qt.TextFormat.PlainText)
        layout.addWidget(profile_label)

        columns = QSplitter(Qt.Orientation.Horizontal)
        columns.setChildrenCollapsible(False)
        columns.addWidget(self._build_catalog())
        columns.addWidget(self._build_preview())
        columns.setStretchFactor(0, 2)
        columns.setStretchFactor(1, 1)
        columns.setSizes([610, 320])
        layout.addWidget(columns, 1)

        self.status = QLabel()
        self.status.setObjectName("footerText")
        self.status.setTextFormat(Qt.TextFormat.PlainText)
        self.status.setWordWrap(True)
        layout.addWidget(self.status)
        layout.addLayout(self._build_buttons())

        self.search.textChanged.connect(lambda: self._filter())
        self.character_filter.currentIndexChanged.connect(lambda: self._filter())
        self.type_filter.currentIndexChanged.connect(lambda: self._filter())
        self.save_list.itemSelectionChanged.connect(self._show_selection)
        self.save_list.itemActivated.connect(lambda *_: self._use_save())
        self._find = QShortcut(QKeySequence.StandardKey.Find, self, self.search.setFocus)
        self._catalog_timer = QTimer(self)
        self._catalog_timer.setSingleShot(True)
        self._catalog_timer.timeout.connect(self._load_batch)
        self.finished.connect(self._catalog_timer.stop)
        self.refresh()

    def _build_catalog(self) -> QWidget:
        panel = QWidget()
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(0, 0, theme.SP_S, 0)
        self.search = QLineEdit()
        self.search.setClearButtonEnabled(True)
        self.search.setPlaceholderText("Search character, location, filename or date…")
        self.search.setAccessibleName("Search saves")
        layout.addWidget(self.search)
        filters = QHBoxLayout()
        self.character_filter = QComboBox()
        self.character_filter.setAccessibleName("Filter by character")
        self.character_filter.setSizeAdjustPolicy(
            QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon
        )
        self.character_filter.setMinimumContentsLength(10)
        self.character_filter.addItem("All characters", None)
        filters.addWidget(self.character_filter, 1)
        self.type_filter = QComboBox()
        self.type_filter.setAccessibleName("Filter by save type")
        self.type_filter.addItem("All save types", None)
        for save_type in _SAVE_TYPES:
            self.type_filter.addItem(save_type, save_type)
        filters.addWidget(self.type_filter, 1)
        layout.addLayout(filters)

        self.save_list = QTreeWidget()
        self.save_list.setObjectName("filterList")
        self.save_list.setAccessibleName("Available saves")
        self.save_list.setHeaderLabels(["Save", "Character", "Location", "Type", "Saved"])
        self.save_list.setRootIsDecorated(False)
        self.save_list.setUniformRowHeights(True)
        self.save_list.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.save_list.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.save_list.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        header = self.save_list.header()
        header.setSectionsMovable(False)
        header.setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        header.setStretchLastSection(True)
        for column, width in enumerate((96, 124, 124, 66, 150)):
            self.save_list.setColumnWidth(column, width)
        layout.addWidget(self.save_list, 1)
        return panel

    def _build_preview(self) -> QWidget:
        panel = QFrame()
        panel.setObjectName("detail")
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(theme.SP_M, 0, 0, 0)
        heading = QLabel("Selected save")
        heading.setObjectName("detailHead")
        layout.addWidget(heading)
        self.preview = _Preview()
        layout.addWidget(self.preview)
        self.details = QLabel()
        self.details.setTextFormat(Qt.TextFormat.PlainText)
        self.details.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.details.setWordWrap(True)
        self.details.setAlignment(Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignLeft)
        self.details.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.MinimumExpanding)
        self.details.setAccessibleName("Save details")
        scroll = QScrollArea()
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.setWidget(self.details)
        layout.addWidget(scroll, 1)
        panel.setMinimumWidth(214)
        return panel

    def _build_buttons(self) -> QHBoxLayout:
        buttons = QHBoxLayout()
        self.clear_button = QPushButton("Clear selection")
        self.clear_button.clicked.connect(self._clear)
        buttons.addWidget(self.clear_button)
        self.refresh_button = QPushButton("Refresh")
        self.refresh_button.clicked.connect(self.refresh)
        buttons.addWidget(self.refresh_button)
        buttons.addStretch()
        self.cancel_button = QPushButton("Cancel")
        self.cancel_button.clicked.connect(self.reject)
        buttons.addWidget(self.cancel_button)
        self.use_button = QPushButton("Use save")
        self.use_button.setObjectName("primary")
        self.use_button.clicked.connect(self._use_save)
        buttons.addWidget(self.use_button)
        for button in (self.clear_button, self.refresh_button, self.cancel_button, self.use_button):
            button.setAutoDefault(False)
        return buttons

    def refresh(self) -> None:
        """Restart discovery on the UI thread and parse only small batches of headers."""
        self._catalog_timer.stop()
        self._target_path = self._current_path() or self.selected_path
        self._entries.clear()
        self._pending = None
        self._previewed_path = ""
        self._listing_error = ""
        self.loading = True
        with QSignalBlocker(self.save_list):
            self.save_list.clear()
        self._show_selection()
        self.status.setText("Reading save headers…")
        self._catalog_timer.start(0)

    def _load_batch(self):
        if self._pending is None:
            try:
                self._pending = deque(dict.fromkeys(self._saves()))
            except Exception as exc:  # noqa: BLE001 - host failures must not escape a Qt slot
                self.loading = False
                self._listing_error = f"Unable to list saves for this profile. {exc}"
                self.status.setText(self._listing_error)
                return
            self._total = len(self._pending)
        for _ in range(min(_CATALOG_BATCH, len(self._pending))):
            path = self._pending.popleft()
            self._entries[path] = read_entry(path)
        if self._pending:
            self.status.setText(f"Reading save headers… {len(self._entries)} / {self._total}")
            self._catalog_timer.start(0)
            return
        self.loading = False
        self._update_characters()
        self._filter(self._target_path)
        if self._target_path and self._target_path not in self._entries:
            self.status.setText(f"Selected save is no longer available. {self.status.text()}")

    def _update_characters(self):
        current = self.character_filter.currentData()
        characters = sorted(
            {entry.character for entry in self._entries.values() if entry.character},
            key=str.casefold,
        )
        with QSignalBlocker(self.character_filter):
            self.character_filter.clear()
            self.character_filter.addItem("All characters", None)
            for character in characters:
                self.character_filter.addItem(character, character)
            self.character_filter.setCurrentIndex(max(0, self.character_filter.findData(current)))

    def _filter(self, preferred_path: str | None = None):
        """Filter the metadata already in memory, retaining the exact highlighted path if visible."""
        if self.loading or self._listing_error:
            return
        desired = self._current_path() if preferred_path is None else preferred_path
        character = self.character_filter.currentData()
        save_type = self.type_filter.currentData()
        terms = self.search.text().casefold().split()
        with QSignalBlocker(self.save_list):
            self.save_list.clear()
            entries = sorted(
                self._entries.values(),
                key=lambda entry: entry.saved_at or datetime.min.replace(tzinfo=UTC),
                reverse=True,
            )
            for entry in entries:
                if character and entry.character != character:
                    continue
                if save_type and entry.save_type != save_type:
                    continue
                date = _date_text(entry)
                searchable = " ".join(
                    (
                        entry.name,
                        Path(entry.path).name,
                        entry.character,
                        entry.location,
                        entry.save_type,
                        date,
                    )
                ).casefold()
                if not all(term in searchable for term in terms):
                    continue
                item = QTreeWidgetItem(
                    [
                        entry.name,
                        entry.character or "—",
                        entry.location or "—",
                        entry.save_type,
                        date,
                    ]
                )
                item.setData(0, _PATH_ROLE, entry.path)
                item.setToolTip(0, f"{Path(entry.path).name}\n{entry.warning}".rstrip())
                self.save_list.addTopLevelItem(item)
                if entry.path == desired:
                    self.save_list.setCurrentItem(item)
        self._show_selection()
        count = self.save_list.topLevelItemCount()
        self.status.setText(
            f"Showing {count} of {len(self._entries)} saves."
            if self._entries
            else "No saves found in this profile."
        )

    def _current_path(self) -> str:
        selected = self.save_list.selectedItems()
        return selected[0].data(0, _PATH_ROLE) if selected else ""

    def select_path(self, path: str) -> bool:
        """Highlight an exact visible path, leaving the committed selection untouched."""
        for index in range(self.save_list.topLevelItemCount()):
            item = self.save_list.topLevelItem(index)
            if item.data(0, _PATH_ROLE) == path:
                self.save_list.setCurrentItem(item)
                self.save_list.scrollToItem(item)
                return True
        return False

    def _show_selection(self, *_):
        entry = self._entries.get(self._current_path())
        self.use_button.setEnabled(not self.loading and entry is not None)
        if entry is None:
            self._previewed_path = ""
            self.preview.show_thumbnail(None, "Select a save to preview.")
            self.details.clear()
            self.details.setToolTip("")
            return

        level = f" — Level {entry.level}" if entry.level is not None else ""
        fields = [
            entry.name,
            f"Character: {entry.character or 'Unknown'}{level}",
            f"Location: {entry.location or 'Unknown'}",
            f"Playtime: {entry.playtime or 'Unknown'}",
            f"Saved: {_date_text(entry)}",
            f"Type: {entry.save_type}",
            "Co-save present" if entry.has_cosave else "Co-save missing",
        ]
        if entry.warning:
            fields.append(entry.warning)
        self.details.setText("\n".join(fields))
        self.details.setToolTip(Path(entry.path).name)
        if self._previewed_path != entry.path:
            self._previewed_path = entry.path
            self.preview.show_thumbnail(read_thumbnail(entry), "Screenshot unavailable.")

    def _use_save(self):
        path = self._current_path()
        if self.loading or not path:
            return
        try:
            valid = path in self._saves() and Path(path).is_file()
        except Exception as exc:  # noqa: BLE001 - host failures must not escape a Qt slot
            self.status.setText(f"Unable to list saves for this profile. {exc}")
            self.use_button.setEnabled(False)
            return
        if not valid:
            self.status.setText("Selected save is no longer available. Refresh the list.")
            self.use_button.setEnabled(False)
            return
        self.selected_path = path
        self.accept()

    def _clear(self):
        self.selected_path = ""
        self.accept()
