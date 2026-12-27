"""Viewer shortcut picker. The selected key is written only on Save."""

import sys

from PyQt6.QtCore import QEvent, Qt
from PyQt6.QtGui import QKeySequence
from PyQt6.QtWidgets import (
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QVBoxLayout,
)

from .. import viewer_key
from ..keycodes import DIK_NAMES, label, name_to_code


def _key_code(event):
    """Keep physical positions and extended keys on Windows, even on non-US layouts."""
    if event.key() == Qt.Key.Key_Pause:
        return 0xC5
    if event.key() == Qt.Key.Key_Print:
        return 0xB7
    scan = event.nativeScanCode()
    if sys.platform == "win32" and scan:
        return (scan & 0x7F) | (0x80 if scan & 0x100 else 0)
    name = QKeySequence(event.key()).toString(QKeySequence.SequenceFormat.PortableText)
    if event.modifiers() & Qt.KeyboardModifier.KeypadModifier:
        name = "Num " + name
    return name_to_code(name)


class ViewerKeyDialog(QDialog):
    def __init__(self, parent, settings, binds, note=""):
        super().__init__(parent)
        self.setObjectName("detailsBox")
        self.setWindowTitle("In-game viewer key")
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self.resize(550, 440)
        self.settings = settings
        self.scan_note = note
        layout = QVBoxLayout(self)
        layout.addWidget(QLabel("Open Keybind Manager in Skyrim"))
        controls = QHBoxLayout()
        self.search = QLineEdit()
        self.search.setClearButtonEnabled(True)
        self.search.setPlaceholderText("Search keys by name…")
        self.search.setAccessibleName("Search keys")
        controls.addWidget(self.search, 1)
        self.capture = QPushButton("Capture key")
        self.capture.setObjectName("captureKey")
        self.capture.setCheckable(True)
        self.capture.setAutoDefault(False)
        self.capture.toggled.connect(self._capture_mode)
        self.capture.installEventFilter(self)
        controls.addWidget(self.capture)
        layout.addLayout(controls)
        self.combo = QComboBox()
        self.combo.setAccessibleName("Viewer shortcut")
        self.choices = {0: "Launcher only"}
        for code in sorted(
            set(DIK_NAMES) | {settings.key}, key=lambda c: (c != viewer_key.DEFAULT, c)
        ):
            if code > 1:
                self.choices[code] = label(code)
        used = {key for b in binds if b.counts for key in (b.chord.code, *b.chord.modifiers)}
        self.uses = {code: viewer_key.uses(binds, code) for code in self.choices if code in used}
        self.blocked = {code: settings.blocked(code) for code in self.choices}
        layout.addWidget(self.combo)
        self.status = QLabel()
        self.status.setTextFormat(Qt.TextFormat.PlainText)
        self.status.setWordWrap(True)
        layout.addWidget(self.status)
        self.details = QPlainTextEdit()
        self.details.setReadOnly(True)
        self.details.setMaximumHeight(180)
        layout.addWidget(self.details)
        note = QLabel(f"Applies next launch to all profiles using this file.\n{settings.path}")
        note.setTextFormat(Qt.TextFormat.PlainText)
        note.setWordWrap(True)
        layout.addWidget(note)
        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel
        )
        self.save_button = buttons.button(QDialogButtonBox.StandardButton.Save)
        self.save_button.setObjectName("primary")
        buttons.accepted.connect(self.save)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        self.combo.currentIndexChanged.connect(self.update_conflicts)
        self.search.textChanged.connect(self._filter)
        self.search.installEventFilter(self)
        for button in buttons.buttons():
            button.setAutoDefault(False)
        self._filter("")
        self.combo.setCurrentIndex(self.combo.findData(settings.key))

    def _filter(self, text):
        query = text.casefold().replace(" ", "")
        previous = self.combo.currentData()
        self.combo.blockSignals(True)
        self.combo.clear()
        selected = 0
        for code, name in self.choices.items():
            normalized = name.casefold().replace(" ", "")
            if query not in normalized:
                continue
            suffix = (
                "  ·  Reserved"
                if self.blocked[code]
                else (f"  ·  In use ({len(self.uses[code])})" if code in self.uses else "")
            )
            if query == normalized or (not query and code == previous):
                selected = self.combo.count()
            self.combo.addItem(name + suffix, code)
        self.combo.setCurrentIndex(selected)
        self.combo.blockSignals(False)
        self.update_conflicts()

    def _capture_mode(self, active):
        self.capture.setText("Cancel capture" if active else "Capture key")
        if active:
            self.capture.setFocus()
            self.save_button.setEnabled(False)
            self.details.hide()
            self.status.setText("Press one key. Esc cancels capture.")
        else:
            self.update_conflicts()

    def eventFilter(self, obj, event):
        if (
            obj is self.search
            and event.type() == QEvent.Type.KeyPress
            and event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter)
        ):
            self.combo.showPopup()
            return True  # Keep the key from activating the dialog's default Save button.
        if obj is self.capture and self.capture.isChecked():
            if event.type() == QEvent.Type.FocusOut:
                self.capture.setChecked(False)
            elif event.type() == QEvent.Type.ShortcutOverride:
                event.accept()
                return True
            elif event.type() == QEvent.Type.KeyPress:
                self._capture_press(event)
                return True
        return super().eventFilter(obj, event)

    def _capture_press(self, event):
        if event.isAutoRepeat():
            return
        if event.key() == Qt.Key.Key_Escape:
            self.capture.setChecked(False)
            return
        if event.key() in (
            Qt.Key.Key_Control,
            Qt.Key.Key_Shift,
            Qt.Key.Key_Alt,
            Qt.Key.Key_Meta,
            Qt.Key.Key_AltGr,
        ):
            self.status.setText("To bind a modifier by itself, select it in the list.")
            return
        if event.modifiers() & ~Qt.KeyboardModifier.KeypadModifier:
            self.status.setText(
                "Magelight accepts one key per viewer shortcut. "
                "Release the modifiers and try again, or press Esc."
            )
            return
        code = _key_code(event)
        if not code or code not in self.choices:
            self.status.setText("Unrecognized key. Try another key or press Esc.")
            return
        self.capture.setChecked(False)
        self.search.clear()
        self.combo.setCurrentIndex(self.combo.findData(code))

    def update_conflicts(self):
        code = self.combo.currentData()
        blocked = self.blocked.get(code, "No matching keys. Try a different name.")
        collisions = self.uses.get(code, [])
        self.save_button.setEnabled(not blocked)
        self.save_button.setText("Save anyway" if collisions and not blocked else "Save")
        self.details.setPlainText("\n".join(collisions))
        self.details.setVisible(bool(collisions))
        if blocked:
            self.status.setText(blocked)
        elif collisions:
            self.status.setText(
                "Already used in this profile. Opening the viewer may trigger these actions."
            )
        elif code:
            self.status.setText("No known uses in the full profile scan.")
        else:
            self.status.setText("Open the viewer from Magelight’s mod list.")
        if code and not blocked and self.scan_note:
            self.status.setText(f"{self.status.text()} {self.scan_note}")

    def save(self):
        try:
            self.settings.save(self.combo.currentData())
        except (ValueError, OSError) as exc:
            QMessageBox.warning(self, "Cannot save viewer key", str(exc))
            return
        self.accept()
