"""Viewer shortcut picker. The selected key is written only on Save."""
from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import (QComboBox, QDialog, QDialogButtonBox, QLabel, QMessageBox,
                             QPlainTextEdit, QVBoxLayout)

from .. import viewer_key
from ..keycodes import DIK_NAMES, label


class ViewerKeyDialog(QDialog):
    def __init__(self, parent, settings, binds, note=""):
        super().__init__(parent)
        self.setObjectName("detailsBox")
        self.setWindowTitle("In-game viewer key")
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self.resize(550, 390)
        self.settings = settings
        self.binds = binds
        self.scan_note = note
        layout = QVBoxLayout(self)
        layout.addWidget(QLabel("Open Keybind Manager in Skyrim"))
        self.combo = QComboBox()
        self.combo.addItem("Launcher only", 0)
        for code in sorted(set(DIK_NAMES) | {settings.key}, key=lambda c: (c != viewer_key.DEFAULT, c)):
            if code > 1:
                self.combo.addItem(label(code), code)
        self.combo.setCurrentIndex(self.combo.findData(settings.key))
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
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Save |
                                   QDialogButtonBox.StandardButton.Cancel)
        self.save_button = buttons.button(QDialogButtonBox.StandardButton.Save)
        self.save_button.setObjectName("primary")
        buttons.accepted.connect(self.save)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        self.combo.currentIndexChanged.connect(self.update_conflicts)
        self.update_conflicts()

    def update_conflicts(self):
        code = self.combo.currentData()
        blocked = self.settings.blocked(code)
        collisions = viewer_key.uses(self.binds, code)
        self.save_button.setEnabled(not blocked)
        self.save_button.setText("Save anyway" if collisions and not blocked else "Save")
        self.details.setPlainText("\n".join(collisions))
        self.details.setVisible(bool(collisions))
        if blocked:
            self.status.setText(blocked)
        elif collisions:
            self.status.setText("Already used in this profile. Opening the viewer may trigger these actions.")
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
