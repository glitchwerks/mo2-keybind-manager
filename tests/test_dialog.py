"""The dialog offscreen over the golden fixture; skipped without PyQt6."""

import dataclasses
import json
import os
import re
import time
import unittest
import unittest.mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
try:
    from PyQt6.QtCore import QModelIndex, QPoint, QRect, Qt
    from PyQt6.QtGui import QKeySequence, QShortcut
    from PyQt6.QtTest import QTest
    from PyQt6.QtWidgets import (
        QApplication,
        QLabel,
        QMessageBox,
        QPlainTextEdit,
        QPushButton,
        QSplitter,
        QStyle,
        QStyleOptionViewItem,
        QTabBar,
        QToolButton,
    )

    from keybind_manager.ui.bind_model import ID_ROLE, KIND_ROLE
    from keybind_manager.ui.dialog import KeybindDialog, show_once
    from keybind_manager.ui.sidebar import ROW_ROLE
    from keybind_manager.ui.widgets import JumpRow
except ImportError:  # no PyQt6, or no Qt platform libraries
    if os.environ.get("REQUIRE_QT"):
        raise
    QApplication = None

from keybind_manager import conflicts, view
from keybind_manager.scanner import apply_overrides, scan
from keybind_manager.vfs import DirVfs

from .helpers import FIXTURES

GOLDEN = os.path.join(FIXTURES, "golden")


class MemoryStore:
    def __init__(self, data=None):
        self.data = dict(data or {})

    def get(self, key, default=None):
        return self.data.get(key, default)

    def set(self, key, value):
        self.data[key] = value


def click(widget):
    """Send a left click to a visible control, including its mouse event handlers."""
    if not widget.isVisible() or not widget.isEnabled():
        raise AssertionError(f"Cannot click hidden or disabled control: {widget!r}")
    QTest.mouseClick(widget, Qt.MouseButton.LeftButton)


def open_filters(dialog, tab):
    """Open the real filter chooser and present the requested page."""
    dialog.open_filters(tab)
    QApplication.processEvents()
    if not dialog.filter_panel.isVisible():
        raise AssertionError("Filter chooser did not open")


def click_device(dialog, device):
    open_filters(dialog, "Device")
    if dialog.devices:
        click(dialog.device.clear_button)
    if device != "All":
        tree = dialog.device.tree
        (item,) = tree.findItems(device, Qt.MatchFlag.MatchExactly)
        tree.setCurrentItem(item)
        QTest.keyClick(tree, Qt.Key.Key_Space)
    dialog.filter_panel.close()
    QApplication.processEvents()


def chip(dialog, facet, *, remove=False):
    """Locate real active-filter or removal controls by their facet identity."""
    name = "filterChipRemove" if remove else "filterChip"
    return next(
        (
            b
            for b in dialog.chip_row.findChildren(QPushButton if not remove else QToolButton, name)
            if b.property("facet") == facet
        ),
        None,
    )


def wait_for(condition, description):
    """Keep Qt processing input and timers until the expected UI change."""
    deadline = time.monotonic() + 3
    while not condition():
        if time.monotonic() >= deadline:
            raise AssertionError(f"Timed out waiting for {description}")
        QTest.qWait(10)


@unittest.skipIf(QApplication is None, "PyQt6 not available")
class TestDialog(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def open(self, store=None, root=GOLDEN, load_order=(), **kwargs):
        dialog = KeybindDialog(
            lambda: DirVfs(root, load_order=load_order),
            "Test profile",
            store or MemoryStore(),
            **kwargs,
        )
        self.addCleanup(dialog.deleteLater)
        self.addCleanup(dialog.reject)
        deadline = time.monotonic() + 10
        while dialog.result is None and time.monotonic() < deadline:
            self.app.processEvents()  # the first scan starts from the event loop
            if dialog._worker is not None:
                dialog._worker.wait(50)
        self.assertIsNotNone(dialog.result)
        return dialog

    def test_native_scan_host_runs_without_classic_browse_widgets(self):
        from importlib.util import find_spec

        from PyQt6.QtWidgets import QTreeView

        self.assertIsNotNone(find_spec("keybind_manager.ui.native_host"))
        from keybind_manager.ui.native_host import NativeHostDialog

        host = NativeHostDialog(lambda: DirVfs(GOLDEN), "Test profile", MemoryStore())
        self.addCleanup(host.deleteLater)
        self.addCleanup(host.reject)
        self.assertEqual(host.findChildren(QTreeView), [])
        self.assertIsNone(host._full)
        host.rescan()
        self.assertTrue(host._scan_active)
        self.assertEqual(host._status, "Scanning…")
        wait_for(lambda: not host._scan_active, "widget-free host scan")
        self.assertIsNotNone(host._full)
        self.assertEqual(host._status, "")
        self.assertEqual(host.findChildren(QTreeView), [])
        self.assertEqual(host._full.binds, scan(DirVfs(GOLDEN), profile="Test profile").binds)

    def test_native_host_actions_and_analysis_do_not_require_classic_widgets(self):
        from keybind_manager.ui.native_host import NativeHostDialog

        store = MemoryStore({"assume_defaults": "1"})
        publish = unittest.mock.Mock()
        host = NativeHostDialog(
            lambda: DirVfs(GOLDEN), "Test profile", store, publish_viewer=publish
        )
        self.addCleanup(host.deleteLater)
        self.addCleanup(host.reject)
        host._build_visibility_window()
        host._build_contexts_window()
        host._restore()
        host.rescan()
        wait_for(lambda: host._full is not None and not host._scan_active, "native scan")
        host._apply_contexts()
        self.assertTrue(host.assumes_defaults)
        self.assertTrue(host.result.binds)
        row = host.result.binds[0]
        host.set_hidden({row.context})
        self.assertNotIn(row.context, {bind.context for bind in host.result.binds})
        with unittest.mock.patch.object(QMessageBox, "information"):
            host._publish_viewer_snapshot()
        args, kwargs = publish.call_args
        self.assertIs(args[0], host._full)
        self.assertEqual(args[2], {row.context})
        self.assertTrue(kwargs["assume_defaults"])
        host._show_details()
        self.assertEqual(host.details_box.windowTitle(), "Known limits")
        host.details_box.reject()
        self.assertFalse(hasattr(host, "filter_panel"))
        self.assertFalse(hasattr(host, "detail"))

    def rows(self, dialog, depth=False):
        """[(kind, text)] top to bottom, children under their header.

        With depth, [(depth, kind, text)].
        """
        out = []
        model = dialog.model

        def walk(parent, level):
            for r in range(model.rowCount(parent)):
                idx = model.index(r, 0, parent)
                kind = idx.data(KIND_ROLE)
                text = idx.data() if kind == "group" else model.index(r, 2, parent).data()
                out.append((level, kind, text) if depth else (kind, text))
                walk(idx, level + 1)

        walk(QModelIndex(), 0)
        return out

    def test_hidden_contexts_are_saved_before_dialog_close(self):
        store = MemoryStore()
        d = self.open(store)
        d.set_hidden({"Gameplay", "Global"})
        self.assertEqual(store.data["hidden_contexts"], "Gameplay\nGlobal")

    def test_launch_uses_latest_overrides_while_dialog_is_open(self):
        from keybind_manager import viewer

        store = MemoryStore({"excluded_mods": "Wheeler"})
        d = self.open(store)
        self.assertNotIn("Wheeler", self.binds(d))
        d.set_hidden({"Global"})

        def exported_mods():
            data = viewer.export_data(
                DirVfs(GOLDEN),
                "Test profile",
                store.get("context_overrides"),
                store.get("hidden_contexts"),
            )
            return {row["mod"] for row in data["binds"]}

        d.set_mod_override("Wheeler", "Global")
        self.assertNotIn("Wheeler", exported_mods())
        d.clear_overrides()
        self.assertIn("Wheeler", exported_mods())

    def test_viewer_key_picker_checks_hidden_rows_and_requires_explicit_save(self):
        from pathlib import Path
        from tempfile import TemporaryDirectory

        from keybind_manager.ui.viewer_key import ViewerKeyDialog

        with TemporaryDirectory() as root:
            path = Path(root) / "Magelight.json"
            d = self.open(
                MemoryStore({"excluded_mods": "Immersive HUD"}), viewer_settings=(path, None)
            )
            self.assertNotIn("Immersive HUD", self.binds(d))
            d.set_hidden({"Gameplay"})
            self.assertTrue(d.viewer_button.isEnabled())
            d.viewer_button.trigger()
            picker = d.findChild(ViewerKeyDialog)
            self.assertTrue(picker.isVisible())
            picker.combo.setCurrentIndex(picker.combo.findData(0x22))
            self.assertIn("Toggle HUD", picker.details.toPlainText())
            self.assertIn("LShift + G", picker.details.toPlainText())
            self.assertFalse(path.exists())
            picker.combo.setCurrentIndex(picker.combo.findData(0xC9))
            self.assertFalse(picker.save_button.isEnabled())
            picker.combo.setCurrentIndex(picker.combo.findData(0x44))
            picker.save_button.click()
            self.assertEqual(json.loads(path.read_bytes())["hotkeys"]["KeybindManager/viewer"], 68)

    def test_viewer_search_previews_uses_and_reservations_before_selection(self):
        from pathlib import Path
        from tempfile import TemporaryDirectory

        from keybind_manager.ui.viewer_key import ViewerKeyDialog

        with TemporaryDirectory() as root:
            path = Path(root) / "Magelight.json"
            d = self.open(viewer_settings=(path, None))
            d.viewer_button.trigger()
            p = d.findChild(ViewerKeyDialog)
            self.assertIn("In use", p.combo.itemText(p.combo.findData(0x22)))
            self.assertIn("Reserved", p.combo.itemText(p.combo.findData(0xC9)))
            p.search.setText("page")
            self.assertEqual(p.combo.count(), 2)
            p.search.setText("pageup")
            self.assertEqual(p.combo.currentData(), 0xC9)
            self.assertFalse(p.save_button.isEnabled())
            p.search.setText("zzzz")
            self.assertEqual(p.combo.count(), 0)
            self.assertFalse(p.save_button.isEnabled())
            p.search.setText("g")
            self.assertEqual(p.combo.currentData(), 0x22)
            self.assertIn("Toggle HUD", p.details.toPlainText())
            p.search.setText("launcher")
            self.assertEqual(p.combo.currentData(), 0)
            p.reject()
            self.assertFalse(path.exists())

    def test_viewer_capture_rejects_combinations_and_never_saves_implicitly(self):
        from pathlib import Path
        from tempfile import TemporaryDirectory

        from PyQt6.QtCore import QEvent
        from PyQt6.QtGui import QKeyEvent

        from keybind_manager.ui.viewer_key import ViewerKeyDialog

        with TemporaryDirectory() as root:
            path = Path(root) / "Magelight.json"
            d = self.open(viewer_settings=(path, None))
            d.viewer_button.trigger()
            p = d.findChild(ViewerKeyDialog)
            capture = p.findChild(QPushButton, "captureKey")
            self.assertIsNotNone(capture)
            capture.click()
            QTest.keyClick(capture, Qt.Key.Key_G, Qt.KeyboardModifier.ControlModifier)
            self.assertIn("one key", p.status.text())
            self.assertEqual(p.combo.currentData(), 0x57)
            self.assertFalse(p.save_button.isEnabled())
            QTest.keyClick(capture, Qt.Key.Key_Escape)
            self.assertTrue(p.isVisible())
            self.assertEqual(p.combo.currentData(), 0x57)
            for key, code in (
                (Qt.Key.Key_G, 34),
                (Qt.Key.Key_PageUp, 201),
                (Qt.Key.Key_Return, 28),
                (Qt.Key.Key_F10, 68),
            ):
                capture.click()
                QTest.keyClick(capture, key)
                self.assertEqual(p.combo.currentData(), code)
                self.assertEqual(p.save_button.isEnabled(), code != 201)
                self.assertFalse(path.exists())
            with unittest.mock.patch("keybind_manager.ui.viewer_key.sys.platform", "win32"):
                for key, scan_code, expected in (
                    (Qt.Key.Key_PageUp, 0x149, 201),
                    (Qt.Key.Key_Enter, 0x11C, 156),
                    (Qt.Key.Key_F10, 0x44, 68),
                ):
                    capture.click()
                    event = QKeyEvent(
                        QEvent.Type.KeyPress, key, Qt.KeyboardModifier.NoModifier, scan_code, 0, 0
                    )
                    self.app.sendEvent(capture, event)
                    self.assertEqual(p.combo.currentData(), expected)
            p.save_button.click()
            self.assertEqual(json.loads(path.read_bytes())["hotkeys"]["KeybindManager/viewer"], 68)

    def test_pills_match_the_mockup(self):
        d = self.open()
        texts = [p.text() for p in d.pills.values()]
        self.assertEqual(
            texts,
            [
                "19 binds",
                "4 conflicts · 9 binds",
                "1 overlap",
                "12 sources",
                "1 modifier warning",
                "1 unbound",
                "1 unpaired",
            ],
        )

    def test_summary_buttons_switch_clear_and_preserve_totals(self):
        d = self.shown(self.open())
        totals = [p.text() for p in d.pills.values()]
        for key, count in (
            ("conflicts", 9),
            ("overlaps", 1),
            ("modifier", 1),
            ("unbound", 1),
            ("unpaired", 1),
        ):
            click(d.pills[key])
            self.assertEqual(len(self.binds(d)), count, key)
            self.assertEqual(
                [k for k, p in d.pills.items() if isinstance(p, QPushButton) and p.isChecked()],
                [key],
            )
            self.assertEqual([p.text() for p in d.pills.values()], totals)
        button = d.pills["unpaired"]
        button.setFocus()
        QTest.keyClick(button, Qt.Key.Key_Space)
        self.assertEqual(len(self.binds(d)), 19)
        QTest.keyClick(button, Qt.Key.Key_Space)
        self.assertIsNotNone(d._current().unpaired_modifier)
        d.jump_to(next(b.id for b in d.result.binds if b.chord))
        self.assertFalse(button.isChecked())

    def test_checked_summary_keeps_label_space_and_highlight_under_host_theme(self):
        # The MO2 theme can inset checked buttons without changing their size hint.
        self.addCleanup(self.app.setStyleSheet, self.app.styleSheet())
        self.app.setStyleSheet("QPushButton:checked { margin: 4px; }")
        d = self.shown(self.open())
        for key in ("conflicts", "overlaps", "modifier", "unbound", "unpaired"):
            button = d.pills[key]
            click(button)
            for width in (1280, 1800):
                d.resize(width, 860)
                self.app.processEvents()
                self.assertTrue(d.rect().contains(button.mapTo(d, button.rect().bottomRight())))
                self.check_summary_button(d, button, key)

    def check_summary_button(self, d, button, key):
        from PyQt6.QtWidgets import QStyleOptionButton

        from keybind_manager.ui import theme

        for focus in (button, d.filter_box):
            focus.setFocus()
            self.app.processEvents()
            option = QStyleOptionButton()
            button.initStyleOption(option)
            rect = button.style().subElementRect(
                QStyle.SubElement.SE_PushButtonContents, option, button
            )
            text_width = button.fontMetrics().horizontalAdvance(button.text())
            self.assertGreaterEqual(rect.width(), text_width, key)
            image = button.grab().toImage()
            self.assertEqual(
                image.pixelColor(round(4 * image.devicePixelRatio()), image.height() // 2),
                theme.color("gold"),
                key,
            )

    def test_summary_filter_intersects_other_filters_and_survives_rescan(self):
        d = self.shown(self.open())
        d.set_key_filter(["G"])
        d.filter_box.setText("mod:animation")
        d.device.set_checked({"Keyboard"})
        click(d.pills["overlaps"])
        self.assertEqual(self.binds(d), ["Open Animation Replacer"])
        self.click_row(d, self.MENU_MOD)
        self.assertIs(d.stack.currentWidget(), d.message)
        self.assertEqual(d.pills["overlaps"].text(), "1 overlap")
        self.click_row(d, view.ALL_KEY)
        self.toggle_context_visibility(d, self.GAMEPLAY)
        self.assertEqual(d.pills["overlaps"].text(), "0 overlaps")
        self.toggle_context_visibility(d, self.GAMEPLAY)
        previous = d.result
        click(d.rescan_btn)
        wait_for(lambda: d.result is not previous, "rescan with overlap filter")
        self.assertTrue(d.pills["overlaps"].isChecked())
        self.assertEqual(self.binds(d), ["Open Animation Replacer"])
        d.set_key_filter(["F"])
        self.assertEqual(self.binds(d), [])
        click(d.pills["overlaps"])
        self.assertEqual(d.key_filter, {"F"})
        self.assertEqual(d.filter_box.text(), "mod:animation")
        self.assertEqual(d.devices, {"Keyboard"})

    def test_grouped_by_key_conflicts_first(self):
        d = self.open()
        rows = self.rows(d)
        headers = [t for k, t in rows if k == "group"]
        self.assertEqual(headers[0], "F")
        self.assertEqual(sum(k == "bind" for k, _ in rows), 19)
        self.assertTrue(d.tree.isFirstColumnSpanned(0, d.tree.rootIndex()))
        self.assertEqual(d.tree.currentIndex().data(KIND_ROLE), "bind")  # first bind selected

    def test_filter_keeps_only_headers_with_matches(self):
        d = self.open()
        d.filter_box.setText("shift g")
        d._refresh()
        self.assertEqual(self.rows(d), [("group", "G"), ("bind", "Open Animation Replacer")])
        d.filter_box.setText("no such key")
        d._refresh()
        self.assertIs(d.stack.currentWidget(), d.message)
        self.assertEqual(d.message.text(), "No binds match this filter.")

    def bind_group(self, d, title, device=""):
        return next(
            d.model.index(row, 0)
            for row, group in d.model.groups.items()
            if group.title == title and (not device or group.device == device)
        )

    def test_key_group_headers_identify_equal_labels_on_different_devices(self):
        from keybind_manager.ui.bind_model import COL_ACTION, COL_KEY, COL_MOD

        from .helpers import bind

        d = self.shown(self.open())
        binds = [
            bind(1, 30, mod="Bare owner", action="Bare action"),
            bind(2, 30, (29, 42), mod="Combo owner", action="Combo action"),
            bind(3, 276, mod="Gamepad owner"),
        ]
        d._scanned(dataclasses.replace(d._full, binds=binds))
        keyboard = self.bind_group(d, "A", "Keyboard")
        gamepad = self.bind_group(d, "A", "Gamepad")
        self.assertEqual(keyboard.data(), "A")
        self.assertEqual(gamepad.data(), "A")
        self.assertEqual(d.model.groups[keyboard.row()].identity, ("Key", 30))
        self.assertEqual(d.model.groups[gamepad.row()].identity, ("Key", 276))
        self.assertTrue(
            keyboard.data(Qt.ItemDataRole.AccessibleTextRole).startswith("A, Keyboard,")
        )
        self.assertTrue(gamepad.data(Qt.ItemDataRole.ToolTipRole).startswith("A (Gamepad)\n"))
        self.assertEqual(d.model.rowCount(keyboard), 2)
        self.assertEqual(d.model.rowCount(gamepad), 1)

        d.jump_to(2)
        current = d.tree.currentIndex()
        self.assertEqual(current.parent(), keyboard)
        self.assertEqual(current.siblingAtColumn(COL_KEY).data(), "LCtrl + LShift + A")
        self.assertEqual(current.siblingAtColumn(COL_MOD).data(), "Combo owner")
        self.assertEqual(current.siblingAtColumn(COL_ACTION).data(), "Combo action")
        self.assertEqual(d.detail.caps._key, "A")
        self.assertEqual(d.detail.caps._mods, ["LCtrl", "LShift"])
        self.assertIn(
            "30 (Keyboard)", [lbl.text() for lbl in d.detail.binding_section.findChildren(QLabel)]
        )
        for grouping in ("Mod", "None", "Key"):
            d.grouping.setCurrentText(grouping)
            self.assertEqual(d.tree.currentIndex().data(ID_ROLE), 2)
            self.assertEqual(d.detail.action.text(), "Combo action")

    def test_grouped_key_cells_render_only_modifiers_and_special_statuses(self):
        from PyQt6.QtGui import QFontMetrics

        from keybind_manager.model import BindStatus
        from keybind_manager.ui import theme
        from keybind_manager.ui.bind_model import COL_KEY
        from keybind_manager.ui.paint import paint_chord

        from .helpers import bind

        d = self.shown(self.open())
        binds = [
            bind(1, 30, mod="Bare owner"),
            bind(2, 30, (29, 42), mod="Combo owner"),
            bind(3, 29, mod="Modifier owner"),
            bind(4, unpaired=157, mod="Unpaired owner"),
            bind(5, status=BindStatus.UNBOUND, mod="Unbound owner"),
        ]
        d._scanned(dataclasses.replace(d._full, binds=binds))
        body = QFontMetrics(theme.font(theme.BODY, theme.FS_XS))
        mono = QFontMetrics(theme.font(theme.MONO, theme.FS_XS))
        # Two modifier chips with their separator, and no trailing separator or base key.
        mod_end = theme.SP_S + mono.horizontalAdvance("LCtrlLShift") + 32 + 18
        bare_end = theme.SP_S + body.horizontalAdvance("No modifiers")
        for width in (1280, 1800):
            d.resize(width, 860)
            for number in range(1, 6):
                with self.subTest(width=width, number=number):
                    index = d._find_row(number).siblingAtColumn(COL_KEY)
                    d.tree.scrollTo(index)
                    self.app.processEvents()
                    rect = d.tree.visualRect(index)
                    viewport = d.tree.viewport()
                    self.assertTrue(viewport.rect().contains(rect))
                    image = viewport.grab(rect).toImage()
                    scale = image.devicePixelRatio()

                    def has_text(left, top, right, bottom):
                        return any(
                            image.pixelColor(x, y).lightness() > 105
                            for x in range(round(left * scale), round(right * scale))
                            for y in range(round(top * scale), round(bottom * scale))
                        )

                    if number == 2:
                        self.assertTrue(has_text(theme.SP_S, 8, mod_end, 28))
                        self.assertFalse(has_text(mod_end + 2, 8, rect.width() - 1, 28))
                    elif number in (1, 3):
                        self.assertTrue(has_text(bare_end - 24, 8, bare_end, 28))
                        self.assertFalse(has_text(bare_end + 2, 8, rect.width() - 1, 28))
                        self.assertFalse(
                            any(
                                image.pixelColor(x, y) == theme.color("well")
                                for x in range(round(theme.SP_S * scale), round(bare_end * scale))
                                for y in range(round(8 * scale), round(28 * scale))
                            ),
                            "bare row still paints a base-key cap",
                        )
                        if number == 3:
                            self.assertTrue(has_text(theme.SP_S, 32, rect.width(), 48))
                    else:
                        row = d.model.rows[number]
                        self.assertEqual(
                            row.code, "unpaired modifier" if number == 4 else "unbound"
                        )
                        end = paint_chord(
                            None,
                            theme.SP_S,
                            0,
                            row.modifiers,
                            row.key,
                            big=False,
                            key_fg=theme.color("bone"),
                            key_border=theme.color("line_hi"),
                        )
                        self.assertTrue(has_text(end + 6, 8, rect.width() - 1, 28))

    def test_group_header_mouse_and_keys_expand_and_collapse(self):
        d = self.shown(self.open())
        header = self.bind_group(d, "F", "Keyboard")
        self.assertTrue(d.tree.isExpanded(header))
        self.assertIn("Keyboard", header.data(Qt.ItemDataRole.AccessibleTextRole))
        self.assertIn("Keyboard", header.data(Qt.ItemDataRole.ToolTipRole))
        self.assertIn("binds", header.data(Qt.ItemDataRole.AccessibleTextRole))
        d.tree.setCurrentIndex(d.model.index(0, 0, header))
        QTest.mouseClick(
            d.tree.viewport(), Qt.MouseButton.LeftButton, pos=d.tree.visualRect(header).center()
        )
        self.assertFalse(d.tree.isExpanded(header))
        self.assertEqual(d.tree.currentIndex(), header)
        self.assertEqual(d.detail.action.text(), "No bind selected")
        QTest.keyClick(d.tree, Qt.Key.Key_Space)
        self.assertTrue(d.tree.isExpanded(header))
        QTest.keyClick(d.tree, Qt.Key.Key_Left)
        self.assertFalse(d.tree.isExpanded(header))
        QTest.keyClick(d.tree, Qt.Key.Key_Right)
        self.assertTrue(d.tree.isExpanded(header))
        QTest.keyClick(d.tree, Qt.Key.Key_Return)
        self.assertFalse(d.tree.isExpanded(header))
        self.assertEqual(d.pills["binds"].text(), "19 binds")
        self.assertEqual(len(self.binds(d)), 19)

    def test_group_header_keyboard_toggle_from_action_column(self):
        from PyQt6.QtCore import QItemSelectionModel

        from keybind_manager.ui.bind_model import COL_ACTION

        d = self.shown(self.open())
        header = self.bind_group(d, "F", "Keyboard")
        child = d.model.index(0, COL_ACTION, header)
        d.tree.setCurrentIndex(child)
        QTest.keyClick(d.tree, Qt.Key.Key_Up)
        self.assertEqual(d.tree.currentIndex().siblingAtColumn(0), header)
        # Qt 6.7 retains the Action column on the spanning header. Explicitly
        # select that index if the installed Qt normalizes navigation itself.
        d.tree.selectionModel().setCurrentIndex(
            header.siblingAtColumn(COL_ACTION), QItemSelectionModel.SelectionFlag.Current
        )
        self.assertEqual(d.tree.currentIndex().column(), COL_ACTION)
        QTest.keyClick(d.tree, Qt.Key.Key_Space)
        self.assertFalse(d.tree.isExpanded(header))
        QTest.keyClick(d.tree, Qt.Key.Key_Return)
        self.assertTrue(d.tree.isExpanded(header))

    def test_group_folds_survive_filter_sort_rescan_and_grouping_change(self):
        d = self.shown(self.open())
        menu = {action.text(): action for action in d.tree.actions()}
        menu["Collapse All"].trigger()
        self.assertTrue(all(not d.tree.isExpanded(d.model.index(r, 0)) for r in d.model.groups))
        self.assertIsNone(d._current())
        d.filter_box.setText("shift g")
        d._refresh()
        self.assertFalse(d.tree.isExpanded(self.bind_group(d, "G")))
        d.filter_box.clear()
        d._refresh()
        d._sort_clicked(2)
        self.assertFalse(d.tree.isExpanded(self.bind_group(d, "G")))
        previous = d.result
        wait_for(d.rescan_btn.isEnabled, "initial worker exit")
        click(d.rescan_btn)
        wait_for(lambda: d.result is not previous, "rescan with folded groups")
        self.assertFalse(d.tree.isExpanded(self.bind_group(d, "G")))

        d.grouping.setCurrentText("Mod")
        header = self.bind_group(d, "Wheeler")
        self.assertTrue(d.tree.isExpanded(header))
        d.tree.setExpanded(header, False)
        d.grouping.setCurrentText("None")
        self.assertFalse(menu["Collapse All"].isEnabled())
        self.assertFalse(menu["Expand All"].isEnabled())
        self.assertEqual(d.model.rowCount(), 19)
        d.grouping.setCurrentText("Mod")
        self.assertFalse(d.tree.isExpanded(self.bind_group(d, "Wheeler")))
        d.grouping.setCurrentText("Key")
        self.assertFalse(d.tree.isExpanded(self.bind_group(d, "G")))
        menu["Expand All"].trigger()
        self.assertTrue(all(d.tree.isExpanded(d.model.index(r, 0)) for r in d.model.groups))

    def test_detail_jump_reveals_a_folded_target_group(self):
        d = self.shown(self.open())
        sprint = next(b for b in d.result.binds if b.action == "Sprint")
        target = next(b for b in d.result.binds if b.action == "Open UI")
        header = d._find_row(target.id).parent()
        d.tree.setExpanded(header, False)
        d.tree.setCurrentIndex(d._find_row(sprint.id))
        link = next(row for row in d.detail.findChildren(JumpRow) if "Open UI" in row.text())
        wait_for(link.isVisible, "target detail link")
        click(link)
        self.assertTrue(d.tree.isExpanded(header))
        self.assertEqual(d._current().id, target.id)
        self.assertEqual(d.detail.action.text(), "Open UI")

    def test_dense_conflict_headers_render_device_icons_and_distinct_bands(self):
        from keybind_manager.keycodes import name_to_code
        from keybind_manager.model import Severity
        from keybind_manager.ui import bind_model, theme

        from .helpers import bind

        d = self.shown(self.open())
        codes = [30, 256, name_to_code("A", "gamepad")]
        binds = [
            bind(2 * i + j, code, mod=f"Owner {j}") for i, code in enumerate(codes) for j in (1, 2)
        ]
        d._scanned(dataclasses.replace(d._full, binds=binds))
        for width in (1280, 1800):
            with self.subTest(width=width):
                d.resize(width, 860)
                d.set_sidebar_collapsed(False)
                d.expand_groups.trigger()
                self.app.processEvents()
                viewport = d.tree.viewport()
                for row, group in d.model.groups.items():
                    self.assertIs(group.severity, Severity.CONFLICT)
                    index = d.model.index(row, 0)
                    header = d.tree.visualRect(index).intersected(viewport.rect())
                    image = viewport.grab(header).toImage()
                    scale = image.devicePixelRatio()
                    self.assertEqual(
                        image.pixelColor(image.width() - round(12 * scale), image.height() // 2),
                        theme.color("head"),
                    )
                    child = d.model.index(1, 0, index)
                    child_image = viewport.grab(d.tree.visualRect(child)).toImage()
                    self.assertEqual(
                        child_image.pixelColor(child_image.width() - 4, child_image.height() // 2),
                        theme.color("ground"),
                    )
                d.collapse_groups.trigger()
                with unittest.mock.patch.object(
                    bind_model, "paint_icon", wraps=bind_model.paint_icon
                ) as draw:
                    viewport.grab()
                names = [call.args[2] for call in draw.call_args_list]
                for icon in ("keyboard", "mouse", "gamepad", "conflict", "chevron_right"):
                    self.assertIn(icon, names)

    def test_conflicts_only_and_group_none(self):
        d = self.open()
        d.conflicts_only.setChecked(True)
        d.grouping.setCurrentText("None")
        rows = self.rows(d)
        self.assertTrue(all(k == "bind" for k, _ in rows))
        self.assertEqual(len(rows), 12)
        self.assertEqual(d.pills["binds"].text(), "19 binds")  # pills count the whole scan

    # ---- the context sidebar ---------------------------------------------------

    GAMEPLAY = ("Gameplay", None)
    MENU = ("Menu Mode", None)
    MENU_MOD = ("Menu Mode", "Better Control Map")

    def index_of(self, dialog, key):
        return next(i for i in dialog.sidebar._indexes() if i.data(ROW_ROLE).key == key)

    def shown(self, dialog):
        dialog.show()
        self.app.processEvents()
        return dialog

    def open_save_browser(self, dialog):
        self.shown(dialog)
        wait_for(dialog.save_button.isEnabled, "save browser control")
        click(dialog.save_button)
        wait_for(
            lambda: dialog._save_browser is not None and not dialog._save_browser.loading,
            "save catalog",
        )
        browser = dialog._save_browser
        self.assertTrue(browser.isVisible())
        return browser

    def choose_save(self, dialog, path):
        if dialog.selected_save == path:
            return
        browser = self.open_save_browser(dialog)
        if path:
            self.assertTrue(browser.select_path(path))
            click(browser.use_button)
        else:
            click(browser.clear_button)
        self.assertIsNone(dialog._save_browser)

    def click_row(self, dialog, key, modifier=None):
        self.pin_scope(dialog)
        modifier = Qt.KeyboardModifier.NoModifier if modifier is None else modifier
        index = self.index_of(dialog, key)
        dialog.sidebar.scrollTo(index)
        rect = dialog.sidebar.visualRect(index)
        pos = rect.center()
        QTest.mouseClick(dialog.sidebar.viewport(), Qt.MouseButton.LeftButton, modifier, pos)

    def pin_scope(self, dialog):
        if dialog.sidebar_collapsed:
            dialog.set_sidebar_collapsed(False)
            self.app.processEvents()

    def toggle_context_visibility(self, dialog, key):
        self.open_visibility(dialog, 0)
        contexts = dialog.visibility_dialog.contexts
        (item,) = contexts.findItems(key[0], Qt.MatchFlag.MatchExactly)
        contexts.setCurrentItem(item)
        QTest.keyClick(contexts, Qt.Key.Key_Space)
        click(dialog.visibility_dialog.done_button)

    def binds(self, dialog):
        return [t for k, t in self.rows(dialog) if k == "bind"]

    def test_the_scope_tree_is_opt_in_and_opens_from_add_filter(self):
        d = self.shown(self.open())
        self.assertIsNone(d.findChild(QTabBar, "contextTabs"))
        self.assertTrue(d.sidebar_collapsed)
        self.assertFalse(d.sidebar.isVisible())
        click(d.add_filter_button)
        wait_for(d.filter_panel.isVisible, "Add filter chooser")
        d.filter_panel.open_tab("Scope")
        self.app.processEvents()
        self.assertTrue(d.sidebar.isVisible())
        self.assertTrue(d.filter_panel.isAncestorOf(d.sidebar))
        self.assertIs(d.stack.currentWidget(), d.tree)
        click(d.filter_panel.pin_button)
        self.app.processEvents()
        self.assertFalse(d.sidebar_collapsed)
        self.assertTrue(d.scope_sidebar.isAncestorOf(d.sidebar))

    def test_filter_tabs_have_label_padding_at_minimum_width(self):
        d = self.shown(self.open())
        open_filters(d, "Scope")
        panel = d.filter_panel
        panel.resize(panel.minimumSize().expandedTo(panel.minimumSizeHint()))
        self.app.processEvents()
        bar = panel.tabs.tabBar()
        labels = ["Scope", "Keys", "Device", "Findings", "Source", "Set in"]
        self.assertEqual([bar.tabText(i) for i in range(bar.count())], labels)
        for i, label in enumerate(labels):
            with self.subTest(label=label):
                rect = bar.tabRect(i)
                self.assertTrue(bar.rect().contains(rect))
                self.assertGreaterEqual(
                    rect.width() - bar.fontMetrics().horizontalAdvance(label), 16
                )

        click(panel.done_button)
        self.open_visibility(d, 0)
        visibility_bar = d.visibility_dialog.tabs.tabBar()
        for i in range(visibility_bar.count()):
            text_width = visibility_bar.fontMetrics().horizontalAdvance(visibility_bar.tabText(i))
            # Qt's style and font metrics round fractional text widths differently.
            surplus = visibility_bar.tabRect(i).width() - text_width
            self.assertGreaterEqual(surplus, 8)
            self.assertLessEqual(surplus, 10)

    def test_filter_tabs_keep_keyboard_navigation(self):
        d = self.shown(self.open())
        open_filters(d, "Scope")
        bar = d.filter_panel.tabs.tabBar()
        bar.setFocus()
        for i in range(1, bar.count()):
            QTest.keyClick(bar, Qt.Key.Key_Right)
            self.assertEqual(bar.currentIndex(), i)
        for i in range(bar.count() - 2, -1, -1):
            QTest.keyClick(bar, Qt.Key.Key_Left)
            self.assertEqual(bar.currentIndex(), i)

    def test_the_sidebar_lists_contexts_and_mods_with_counts(self):
        d = self.open()
        tree = d.sidebar.rows
        self.assertEqual(
            [(r.kind, r.context) for r in tree if r.kind != "mod"],
            [("all", "All"), ("context", "Gameplay"), ("context", "Menu Mode")],
        )
        self.assertEqual((tree[0].binds, tree[0].conflicts > 0), (19, True))
        gameplay = next(r for r in tree if r.key == self.GAMEPLAY)
        self.assertEqual(gameplay.binds, 18)
        self.assertEqual(next(r for r in tree if r.key == self.MENU).conflicts, 0)
        self.assertEqual(d.selection_text.text(), "Showing 19 of 19")

    def test_sidebar_bulk_actions_keep_selection_hidden_contexts_and_filters(self):
        d = self.shown(self.open())
        d.set_bind_override(d.result.binds[0].stable_key, "Global")
        d.set_hidden({"Menu Mode"})
        sb = d.sidebar
        self.assertEqual(sb.contextMenuPolicy(), Qt.ContextMenuPolicy.ActionsContextMenu)
        actions = {a.text(): a for a in sb.actions()}
        key = self.gameplay_mods(d)[0]
        self.click_row(d, key)
        d.filter_box.setText("key:g")
        selection = sb.selection
        contexts = {"Global", "Gameplay"}

        def check(folded):
            self.assertEqual(sb.folded, folded)
            for ctx in contexts:
                idx = self.index_of(d, (ctx, None))
                self.assertEqual(sb.isExpanded(idx), ctx not in folded)
            self.assertEqual(sb.selection, selection)
            self.assertEqual(d._hidden, {"Menu Mode"})
            self.assertEqual(d.filter_box.text(), "key:g")

        actions["Collapse All"].trigger()
        check(contexts)
        d.rescan()
        self.assertTrue(d._worker.wait(5000))
        self.app.processEvents()
        check(contexts)
        sb.expand(self.index_of(d, self.GAMEPLAY))
        check(contexts - {"Gameplay"})
        actions["Expand All"].trigger()
        check(set())
        sb.collapse(self.index_of(d, self.GAMEPLAY))
        check({"Gameplay"})

    def test_clicking_a_context_filters_the_table_but_not_the_pills(self):
        d = self.shown(self.open())
        self.click_row(d, self.MENU)
        self.assertEqual(self.binds(d), ["Better Control Map"])
        self.assertEqual(d.pills["binds"].text(), "19 binds")  # pills count every context
        self.assertEqual(d.selection_text.text(), "Showing 1 of 19 · Menu Mode (all mods)")
        self.click_row(d, self.MENU_MOD)
        self.assertEqual(
            d.sidebar.selection, view.Selection(frozenset(), frozenset({self.MENU_MOD}))
        )
        self.assertEqual(d.selection_text.text(), "Showing 1 of 19 · Menu Mode: Better Control Map")
        self.click_row(d, view.ALL_KEY)
        self.assertEqual(len(self.binds(d)), 19)
        self.assertEqual(d.sidebar.selection, view.EMPTY_SELECTION)

    def test_ctrl_click_adds_a_context_and_shift_click_takes_a_range(self):
        d = self.shown(self.open())
        mods = [r.key for r in d.sidebar.rows if r.kind == "mod" and r.context == "Gameplay"]
        self.click_row(d, mods[0])
        self.click_row(d, self.MENU, Qt.KeyboardModifier.ControlModifier)
        self.assertEqual(d.sidebar.selection.wholes, {"Menu Mode"})
        self.assertEqual(d.sidebar.selection.mods, {mods[0]})
        self.click_row(d, mods[0])
        self.click_row(d, mods[-1], Qt.KeyboardModifier.ShiftModifier)
        self.assertEqual(d.sidebar.selection.mods, set(mods))
        self.assertEqual(len(self.binds(d)), 18)

    def test_a_long_selection_summary_cannot_widen_the_dialog(self):
        d = self.shown(self.open())
        self.app.processEvents()
        before = d.minimumSizeHint().width()
        d.selection_text.setText(
            "Showing 99 · Gameplay: " + ", ".join(f"Mod {i:03d}" for i in range(300))
        )
        self.app.processEvents()
        self.assertEqual(d.minimumSizeHint().width(), before)

    def open_visibility(self, dialog, tab):
        if not dialog.visibility_dialog.isVisible():
            click(dialog.visibility_button)
            self.app.processEvents()
        bar = dialog.visibility_dialog.tabs.tabBar()
        QTest.mouseClick(bar, Qt.MouseButton.LeftButton, pos=bar.tabRect(tab).center())
        self.assertEqual(bar.currentIndex(), tab)

    def click_mod(self, dialog, name, *, close=True):
        self.open_visibility(dialog, 1)
        mods = dialog.mods
        self.assertTrue(mods.isVisible())
        (item,) = mods.findItems(name, Qt.MatchFlag.MatchExactly)
        mods.scrollToItem(item)
        rect = mods.visualItemRect(item)
        QTest.mouseClick(
            mods.viewport(),
            Qt.MouseButton.LeftButton,
            pos=QPoint(rect.left() + 12, rect.center().y()),
        )
        if close:
            click(dialog.visibility_dialog.done_button)

    def test_saved_exclusions_hide_all_contexts_and_can_be_restored_once(self):
        store = MemoryStore({"excluded_mods": "Better Control Map\nAbsent Mod"})
        d = self.shown(self.open(store))
        self.assertNotIn("Better Control Map", self.binds(d))
        self.assertNotIn("Better Control Map", [r.mod for r in d.sidebar.rows])
        self.assertEqual(d.pills["binds"].text(), "14 binds")
        self.assertIn("1 mod hidden", d.selection_text.text())
        d.filter_box.setText('mod:"Better Control Map"')
        wait_for(lambda: not self.binds(d), "hidden mod absent from search")
        self.click_mod(d, "Better Control Map")
        self.assertEqual(self.binds(d), ["Better Control Map"] * 5)
        self.assertEqual(store.data["excluded_mods"], "Absent Mod")
        self.assertEqual(d.filter_box.text(), 'mod:"Better Control Map"')
        self.assertIn(self.MENU_MOD, [r.key for r in d.sidebar.rows])

    def test_context_selection_survives_tabs_and_drops_only_hidden_mods(self):
        d = self.shown(self.open())
        key = ("Gameplay", "Wheeler")
        self.click_row(d, key)
        self.assertEqual(self.binds(d), ["Wheeler"] * 2)
        self.click_row(d, self.MENU_MOD, Qt.KeyboardModifier.ControlModifier)
        self.assertEqual(len(self.binds(d)), 3)
        self.click_mod(d, "Wheeler")
        self.assertEqual(self.binds(d), ["Better Control Map"])
        self.click_mod(d, "Better Control Map")
        self.assertEqual(d.sidebar.selection, view.EMPTY_SELECTION)
        self.assertEqual(len(self.binds(d)), 12)
        self.open_visibility(d, 1)
        QTest.keyClick(d.mods, Qt.Key.Key_Space)
        click(d.visibility_dialog.done_button)
        self.assertEqual(len(self.binds(d)), 17)
        self.assertEqual(d.sidebar.selection, view.EMPTY_SELECTION)

    def test_summary_filter_rebuilds_while_mods_are_hidden_and_restored(self):
        d = self.shown(self.open())
        d.set_key_filter(["Mouse 4"])
        click(d.pills["conflicts"])
        first, second = "Wheeler", "SmoothCam"
        self.assertEqual(len(self.binds(d)), 3)
        self.click_mod(d, first)
        self.assertCountEqual(self.binds(d), ["Better Third Person Selection", "SmoothCam"])
        self.click_mod(d, second)
        self.assertEqual(self.binds(d), [])
        self.click_mod(d, first)
        self.click_mod(d, second)
        self.assertEqual(len(self.binds(d)), 3)
        d.set_key_filter([])
        click(d.pills["unpaired"])
        self.assertEqual(self.binds(d), ["Dual Wield Parrying"])
        self.click_mod(d, "Dual Wield Parrying")
        self.assertEqual(self.binds(d), [])
        self.assertEqual(d.pills["unpaired"].text(), "0 unpaired")

    def test_mod_visibility_recomputes_badges_and_persists_across_scans(self):
        store = MemoryStore()
        d = self.shown(self.open(store))
        self.toggle_context_visibility(d, self.MENU)
        self.click_mod(d, "Wheeler")
        self.assertNotIn("Wheeler", self.binds(d))
        self.assertEqual(d.pills["conflicts"].text(), "4 conflicts · 8 binds")
        self.assertEqual(d.sidebar.rows[0].conflicts, 8)
        self.assertIn("1 mod hidden", d.selection_text.text())
        self.assertIn("Wheeler", d.selection_text.toolTip())
        d.conflicts_only.setChecked(True)
        self.assertNotIn("Wheeler", self.binds(d))
        self.assertIn("SmoothCam", self.binds(d))
        self.click_mod(d, "SmoothCam")
        self.assertEqual(d.pills["conflicts"].text(), "3 conflicts · 6 binds")
        self.assertNotIn("Better Third Person Selection", self.binds(d))
        self.assertEqual(d.mods.currentItem().text(), "SmoothCam")
        self.open_visibility(d, 1)
        QTest.keyClick(d.mods, Qt.Key.Key_X)
        click(d.visibility_dialog.done_button)
        self.assertEqual(d.pills["conflicts"].text(), "4 conflicts · 8 binds")
        previous = d.result
        click(d.rescan_btn)
        wait_for(lambda: d.result is not previous, "rescan with a hidden mod")
        self.open_visibility(d, 1)
        self.assertTrue(d.mods.isVisible())
        self.assertEqual(
            d.mods.findItems("Wheeler", Qt.MatchFlag.MatchExactly)[0].checkState(),
            Qt.CheckState.Unchecked,
        )
        self.assertNotIn("Wheeler", self.binds(d))
        d.visibility_dialog.done_button.click()
        d.accept()
        again = self.shown(self.open(store))
        self.assertEqual(again.sidebar.rows[0].conflicts, 8)
        self.click_mod(again, "Wheeler")
        self.assertEqual(again.sidebar.rows[0].conflicts, 9)
        self.assertEqual(again._hidden, {"Menu Mode"})
        self.assertEqual(again.selection_text.toolTip(), "")

    def test_mod_list_can_restore_the_last_mod_even_with_a_hidden_context(self):
        d = self.shown(self.open())
        self.toggle_context_visibility(d, self.MENU)
        self.open_visibility(d, 1)
        self.assertTrue(d.mods.isVisible())
        owners = [d.mods.item(i).text() for i in range(d.mods.count())]
        self.assertEqual(owners, sorted({b.mod for b in d.result.binds}, key=str.casefold))
        for name in owners:
            self.click_mod(d, name, close=False)
        self.assertFalse(self.binds(d))
        self.assertEqual(d.pills["sources"].text(), "0 sources")
        self.assertIs(d.stack.currentWidget(), d.message)
        self.assertIn("Visibility", d.message.text())
        self.click_mod(d, "Better Control Map")
        self.assertEqual(self.binds(d), ["Better Control Map"] * 4)
        self.toggle_context_visibility(d, self.MENU)
        self.assertEqual(self.binds(d), ["Better Control Map"] * 5)

    def test_hiding_context_through_visibility_drops_rows_pills_and_conflicts(self):
        store = MemoryStore()
        d = self.shown(self.open(store))
        self.toggle_context_visibility(d, self.GAMEPLAY)
        self.assertEqual(self.binds(d), ["Better Control Map"])
        self.assertEqual(d.pills["binds"].text(), "1 binds")
        self.assertEqual(d.pills["conflicts"].text(), "0 conflicts · 0 binds")
        self.assertNotIn(self.GAMEPLAY, [r.key for r in d.sidebar.rows])
        self.assertEqual(d.selection_text.text(), "Showing 1 of 1 · 1 context hidden")
        d.accept()
        self.assertEqual(store.data["hidden_contexts"], "Gameplay")
        self.assertNotIn("context_tab", store.data)
        again = self.shown(self.open(store))
        self.assertNotIn(self.GAMEPLAY, [r.key for r in again.sidebar.rows])
        self.assertEqual(again.pills["binds"].text(), "1 binds")
        self.toggle_context_visibility(again, self.GAMEPLAY)  # Visibility restores the context
        self.assertEqual(again.pills["binds"].text(), "19 binds")
        self.assertEqual(again.selection_text.text(), "Showing 19 of 19")

    def test_a_hidden_context_is_not_selectable_and_hiding_drops_its_selection(self):
        d = self.shown(self.open())
        self.click_row(d, self.GAMEPLAY)
        self.assertEqual(d.sidebar.selection.wholes, {"Gameplay"})
        self.toggle_context_visibility(d, self.GAMEPLAY)
        self.assertEqual(d.sidebar.selection, view.EMPTY_SELECTION)  # back to All
        self.assertNotIn(self.GAMEPLAY, [r.key for r in d.sidebar.rows])
        self.assertEqual(d.sidebar.selection, view.EMPTY_SELECTION)  # rejects the click
        self.assertEqual(self.binds(d), ["Better Control Map"])

    def test_context_visibility_works_from_the_keyboard_for_hide_and_restore(self):
        d = self.shown(self.open())
        self.open_visibility(d, 0)
        contexts = d.visibility_dialog.contexts
        (item,) = contexts.findItems("Gameplay", Qt.MatchFlag.MatchExactly)
        contexts.setCurrentItem(item)
        QTest.keyClick(contexts, Qt.Key.Key_H)
        self.assertEqual(d._hidden, {"Gameplay"})
        self.assertEqual(self.binds(d), ["Better Control Map"])
        self.assertEqual(contexts.currentItem().text(), "Gameplay")
        QTest.keyClick(contexts, Qt.Key.Key_H)
        self.assertEqual(d._hidden, set())
        self.assertEqual(len(self.binds(d)), 19)
        click(d.visibility_dialog.done_button)

    def test_arrows_move_and_enter_selects(self):
        d = self.shown(self.open())
        self.pin_scope(d)
        d.sidebar.setFocus()
        d.sidebar.setCurrentIndex(self.index_of(d, view.ALL_KEY))
        QTest.keyClick(d.sidebar, Qt.Key.Key_Down)
        self.assertEqual(d.sidebar.current_key(), self.GAMEPLAY)
        self.assertEqual(d.sidebar.selection, view.EMPTY_SELECTION)  # moving alone selects nothing
        QTest.keyClick(d.sidebar, Qt.Key.Key_Return)
        self.assertEqual(d.sidebar.selection.wholes, {"Gameplay"})
        QTest.keyClick(d.sidebar, Qt.Key.Key_Left)  # collapse
        self.assertEqual(d.sidebar.folded, {"Gameplay"})

    def gameplay_mods(self, dialog):
        return [r.key for r in dialog.sidebar.rows if r.kind == "mod" and r.context == "Gameplay"]

    def focus_row(self, dialog, key):
        dialog.sidebar.setFocus()
        dialog.sidebar.setCurrentIndex(self.index_of(dialog, key))

    def test_space_toggles_the_focused_row_like_ctrl_click(self):
        d = self.shown(self.open())
        a, b = self.gameplay_mods(d)[:2]
        self.click_row(d, a)
        self.click_row(d, b, Qt.KeyboardModifier.ControlModifier)
        self.assertEqual(d.sidebar.selection.mods, {a, b})
        self.focus_row(d, a)
        QTest.keyClick(d.sidebar, Qt.Key.Key_Space)
        self.assertEqual(d.sidebar.selection.mods, {b})
        QTest.keyClick(d.sidebar, Qt.Key.Key_Space)
        self.assertEqual(d.sidebar.selection.mods, {a, b})

    def test_shift_space_extends_as_a_shift_range(self):
        d = self.shown(self.open())
        mods = self.gameplay_mods(d)
        self.click_row(d, mods[0])
        self.focus_row(d, mods[2])
        QTest.keyClick(d.sidebar, Qt.Key.Key_Space, Qt.KeyboardModifier.ShiftModifier)
        self.assertEqual(d.sidebar.selection.mods, set(mods[:3]))

    def test_enter_replaces_the_selection_with_the_focused_row(self):
        d = self.shown(self.open())
        a, b = self.gameplay_mods(d)[:2]
        self.click_row(d, a)
        self.click_row(d, b, Qt.KeyboardModifier.ControlModifier)
        self.focus_row(d, a)
        QTest.keyClick(d.sidebar, Qt.Key.Key_Return)
        self.assertEqual(d.sidebar.selection, view.Selection(frozenset(), frozenset({a})))

    def with_global_bind(self, dialog):
        """Rescan result with one Global bind added, as ENB or ReShade would give."""
        full = dialog._full
        src = next(b for b in full.binds if b.context == "Gameplay")
        extra = dataclasses.replace(
            src, id=max(b.id for b in full.binds) + 1, context="Global", mod="ENB"
        )
        binds = [*full.binds, extra]
        findings = conflicts.find(binds)
        dialog._scanned(
            dataclasses.replace(
                full, binds=binds, findings=findings, by_bind=conflicts.by_bind(findings)
            )
        )

    def test_footer_labels_the_global_binds_added_to_a_context(self):
        d = self.shown(self.open())
        self.with_global_bind(d)
        self.click_row(d, self.GAMEPLAY)
        self.assertIn("+ Global", d.selection_text.text())
        self.click_row(d, view.ALL_KEY)
        self.assertNotIn("+ Global", d.selection_text.text())

    def test_footer_has_no_global_label_for_the_global_row_alone(self):
        d = self.shown(self.open())
        self.with_global_bind(d)
        self.click_row(d, ("Global", None))
        self.assertNotIn("+ Global", d.selection_text.text())

    def test_footer_has_no_global_label_while_global_is_hidden(self):
        d = self.shown(self.open())
        self.with_global_bind(d)
        d.set_hidden({"Global"})
        self.click_row(d, self.GAMEPLAY)
        self.assertNotIn("+ Global", d.selection_text.text())

    def test_clear_filters_keeps_visibility_grouping_and_assumptions(self):
        store = MemoryStore({"excluded_mods": "Wheeler", "hidden_contexts": "Menu Mode"})
        d = self.shown(self.open(store))
        self.with_global_bind(d)
        d.grouping.setCurrentText("Mod")
        d.assume_defaults.setChecked(True)
        self.click_row(d, self.GAMEPLAY)
        self.assertIn("+ Global", d.selection_text.text())
        d.set_key_filter(["G"])
        d.set_modifiers(["shift"])
        click_device(d, "Keyboard")
        d.filter_box.setText("key:g")
        wait_for(lambda: not d._filter_timer.isActive(), "valid search")
        d.filter_box.setText("key:g OR")
        wait_for(lambda: d.filter_box.property("queryError"), "last valid query")
        click(d.pills["conflicts"])
        d.conflicts_only.setChecked(True)
        self.assertTrue(d.chip_row.isVisible())
        for facet in ("scope", "keys", "modifiers", "device", "finding", "issues"):
            self.assertIsNotNone(chip(d, facet), facet)
        before = (d.result, d.pills["conflicts"].text(), d.selected_save)
        click(d.clear_filters_btn)
        self.assertEqual(d.filter_box.text(), "")
        self.assertFalse(d.filter_box.property("queryError"))
        self.assertEqual(d.sidebar.selection, view.EMPTY_SELECTION)
        self.assertEqual(d.key_filter | d.key_groups | d.modifiers, set())
        self.assertEqual(d.devices, set())
        self.assertFalse(d.conflicts_only.isChecked())
        self.assertFalse(d.pills["conflicts"].isChecked())
        self.assertTrue(d.assume_defaults.isChecked())
        self.assertEqual(d.grouping.currentText(), "Mod")
        self.assertEqual(d._hidden, {"Menu Mode"})
        self.assertIn("Wheeler", d.selection_text.toolTip())
        self.assertEqual((d.result, d.pills["conflicts"].text(), d.selected_save), before)
        self.assertEqual(len(self.binds(d)), len(d.result.binds))

    def test_device_checklist_combines_choices_and_restores_them(self):
        store = MemoryStore({"device": "Keyboard"})
        d = self.shown(self.open(store))
        self.assertEqual(d.devices, {"Keyboard"})
        open_filters(d, "Device")
        tree = d.device.tree
        self.assertEqual(tree.topLevelItemCount(), 3)
        counts = {
            tree.topLevelItem(i).text(0): int(tree.topLevelItem(i).text(1))
            for i in range(tree.topLevelItemCount())
        }
        self.assertEqual(
            counts, dict(view.device_counts(d.result.binds, d.current_filter(), d.result))
        )
        (mouse,) = tree.findItems("Mouse", Qt.MatchFlag.MatchExactly)
        tree.setCurrentItem(mouse)
        QTest.keyClick(tree, Qt.Key.Key_Space)
        self.assertEqual(d.devices, {"Keyboard", "Mouse"})
        self.assertEqual(
            counts,
            {
                tree.topLevelItem(i).text(0): int(tree.topLevelItem(i).text(1))
                for i in range(tree.topLevelItemCount())
            },
        )
        self.assertEqual(
            set(d.model.rows), {b.id for b in d.result.binds if view.device(b) in d.devices}
        )
        self.assertIn("Keyboard, Mouse", chip(d, "device").toolTip())
        d.filter_panel.close()
        previous = d.result
        click(d.rescan_btn)
        wait_for(lambda: d.result is not previous, "device filter rescan")
        self.assertEqual(d.devices, {"Keyboard", "Mouse"})
        d.close()
        reopened = self.shown(self.open(store))
        self.assertEqual(reopened.devices, {"Keyboard", "Mouse"})
        click(chip(reopened, "device", remove=True))
        self.assertEqual(reopened.devices, set())
        self.assertEqual(set(reopened.model.rows), {b.id for b in reopened.result.binds})

    def test_device_settings_migrate_legacy_all_unknown_and_list_values(self):
        for stored, expected in (
            ("All", set()),
            ("Unrecognized", set()),
            (["Mouse", "Gamepad", "All"], {"Mouse", "Gamepad"}),
        ):
            with self.subTest(stored=stored):
                store = MemoryStore({"device": stored})
                d = self.open(store)
                self.assertEqual(d.devices, expected)
                d.reject()
                self.assertEqual(set(store.get("device", "").split()), expected)

    def test_issues_chip_focuses_its_checkbox_without_editing_the_finding(self):
        d = self.shown(self.open())
        click(d.pills["conflicts"])
        click(d.conflicts_only)
        self.app.processEvents()
        d.activateWindow()
        self.app.processEvents()
        d.filter_box.setFocus()
        self.app.processEvents()
        self.assertTrue(d.filter_box.hasFocus())
        before = (d.result, d.pills["conflicts"].text())

        click(chip(d, "issues"))
        self.app.processEvents()
        self.assertFalse(d.filter_panel.isVisible())
        self.assertTrue(d.conflicts_only.hasFocus())
        QTest.keyClick(self.app.focusWidget(), Qt.Key.Key_Space)

        self.assertFalse(d.conflicts_only.isChecked())
        self.assertIsNone(chip(d, "issues"))
        self.assertTrue(d.pills["conflicts"].isChecked())
        self.assertIsNotNone(chip(d, "finding"))
        self.assertEqual((d.result, d.pills["conflicts"].text()), before)

        click(d.conflicts_only)
        self.app.processEvents()
        click(chip(d, "issues", remove=True))
        self.assertFalse(d.conflicts_only.isChecked())
        self.assertTrue(d.pills["conflicts"].isChecked())

    def test_visibility_restore_is_separate_from_browsing(self):
        d = self.shown(
            self.open(MemoryStore({"hidden_contexts": "Gameplay", "excluded_mods": "Wheeler"}))
        )
        d.filter_box.setText("mod:Wheeler")
        wait_for(lambda: not d._filter_timer.isActive(), "search before restoring visibility")
        self.assertFalse(self.binds(d))
        self.open_visibility(d, 0)
        click(d.visibility_dialog.restore_button)
        if d.visibility_dialog.isVisible():
            click(d.visibility_dialog.done_button)
        self.assertEqual(d._hidden, set())
        self.assertEqual(d.selection_text.toolTip(), "")
        self.assertEqual(d.filter_box.text(), "mod:Wheeler")
        self.assertEqual(self.binds(d), ["Wheeler"] * 2)

    def test_inspector_can_collapse_and_restore_selected_binding(self):
        d = self.wide(self.open())
        target = next(b for b in d.result.binds if b.action == "Sprint")
        d.tree.setCurrentIndex(d._find_row(target.id))
        before = d.stack.width()
        click(d.detail.collapse_button)
        self.app.processEvents()
        self.assertTrue(d.inspector_show_button.isVisible())
        self.assertFalse(d.detail.isVisible())
        self.assertGreater(d.stack.width(), before)
        self.assertEqual(d._current().id, target.id)
        click(d.inspector_show_button)
        self.app.processEvents()
        self.assertTrue(d.detail.isVisible())
        self.assertEqual(d.detail.action.text(), "Sprint")
        self.assertTrue(d.detail.open_btn.isVisible())

    # ---- resizing, hiding and tooltips (#20) -----------------------------------

    def wide(self, dialog):
        dialog.resize(1400, 700)
        return self.shown(dialog)

    def set_sidebar_px(self, dialog, px):
        total = sum(dialog.splitter.sizes())
        dialog.splitter.setSizes([px, max(total - px, 1)])
        self.app.processEvents()

    def test_pinned_scope_sits_in_a_splitter_with_the_table_area(self):
        d = self.wide(self.open())
        self.pin_scope(d)
        self.assertIsInstance(d.splitter, QSplitter)
        self.assertIs(d.splitter.widget(0), d.scope_sidebar)
        self.assertTrue(d.scope_sidebar.isAncestorOf(d.sidebar))
        self.assertTrue(d.splitter.isAncestorOf(d.stack))

    def test_the_sidebar_starts_at_the_default_width_and_is_not_fixed(self):
        d = self.wide(self.open())
        self.pin_scope(d)
        self.assertEqual(d.splitter.sizes()[0], view.SIDEBAR_DEFAULT)
        self.assertEqual(d.scope_sidebar.width(), view.SIDEBAR_DEFAULT)
        self.assertNotEqual(d.sidebar.minimumWidth(), d.sidebar.maximumWidth())

    def test_the_table_side_stretches_and_the_sidebar_does_not(self):
        d = self.wide(self.open())
        self.pin_scope(d)
        self.assertEqual(d.splitter.widget(0).sizePolicy().horizontalStretch(), 0)
        self.assertGreater(d.splitter.widget(1).sizePolicy().horizontalStretch(), 0)
        d.resize(1700, 700)
        self.app.processEvents()
        self.assertEqual(d.splitter.sizes()[0], 190)

    def test_a_width_inside_the_range_is_kept(self):
        d = self.wide(self.open())
        self.pin_scope(d)
        self.set_sidebar_px(d, 260)
        self.assertEqual(d.splitter.sizes()[0], 260)
        self.assertEqual(d.scope_sidebar.width(), 260)

    def test_a_width_below_the_minimum_is_clamped_up(self):
        d = self.wide(self.open())
        self.pin_scope(d)
        self.set_sidebar_px(d, 50)
        self.assertEqual(d.splitter.sizes()[0], view.SIDEBAR_MIN)

    def test_a_width_above_the_maximum_is_clamped_down(self):
        d = self.wide(self.open())
        self.pin_scope(d)
        self.set_sidebar_px(d, 900)
        self.assertEqual(d.splitter.sizes()[0], view.SIDEBAR_MAX)

    def test_reset_restores_the_default_width(self):
        d = self.wide(self.open())
        self.pin_scope(d)
        self.set_sidebar_px(d, 330)
        d.reset_sidebar_width()
        self.app.processEvents()
        self.assertEqual(d.splitter.sizes()[0], 190)

    def test_the_scope_starts_unpinned_and_can_be_pinned(self):
        d = self.wide(self.open())
        self.assertTrue(d.sidebar_collapsed)
        self.assertFalse(d.sidebar_toggle.isVisible())
        self.assertFalse(d.sidebar.isVisible())
        self.pin_scope(d)
        self.assertFalse(d.sidebar_collapsed)
        self.assertTrue(d.sidebar_toggle.isVisible())
        self.assertTrue(d.sidebar.isVisible())

    def test_collapsing_hides_scope_and_returns_width_to_the_table(self):
        d = self.wide(self.open())
        self.pin_scope(d)
        before = d.stack.width()
        d.set_sidebar_collapsed(True)
        self.app.processEvents()
        self.assertTrue(d.sidebar_collapsed)
        self.assertFalse(d.sidebar.isVisible())
        self.assertEqual(d.splitter.sizes()[0], 0)
        self.assertFalse(d.sidebar_toggle.isVisible())
        self.assertGreater(d.stack.width(), before)
        d.set_sidebar_collapsed(False)
        self.app.processEvents()
        self.assertFalse(d.sidebar_collapsed)
        self.assertTrue(d.sidebar.isVisible())
        self.assertTrue(d.sidebar_toggle.isVisible())

    def test_scope_pin_and_unpin_buttons_restore_the_same_tree(self):
        d = self.wide(self.open())
        open_filters(d, "Scope")
        click(d.filter_panel.pin_button)
        self.app.processEvents()
        self.assertFalse(d.sidebar_collapsed)
        click(d.sidebar_toggle)
        self.app.processEvents()
        self.assertTrue(d.sidebar_collapsed)
        open_filters(d, "Scope")
        self.assertTrue(d.sidebar.isVisible())
        click(d.filter_panel.done_button)

    def test_the_unpin_button_has_an_accessible_name(self):
        d = self.wide(self.open())
        self.pin_scope(d)
        self.assertTrue(d.sidebar_toggle.accessibleName() or d.sidebar_toggle.toolTip())

    def test_the_tools_menu_contains_context_overrides(self):
        d = self.wide(self.open())
        self.assertIn(d.contexts_button, d.tools_button.menu().actions())

    def test_unpin_is_visible_only_with_the_pane(self):
        d = self.wide(self.open())
        for collapsed in (False, True, False):
            d.set_sidebar_collapsed(collapsed)
            self.app.processEvents()
            self.assertEqual(d.sidebar_toggle.isVisible(), not collapsed)

    def test_the_scope_picker_remains_available_after_unpin(self):
        d = self.wide(self.open())
        self.pin_scope(d)
        d.set_sidebar_collapsed(True)
        open_filters(d, "Scope")
        self.assertTrue(d.filter_panel.pin_button.isVisible())
        click(d.filter_panel.done_button)

    def test_unpin_reclaims_table_space_without_clearing_scope(self):
        d = self.wide(self.open())
        self.click_row(d, self.MENU)
        before = self.binds(d)
        click(d.sidebar_toggle)
        self.assertTrue(d.sidebar_collapsed)
        self.assertEqual(self.binds(d), before)
        self.assertEqual(d.sidebar.selection.wholes, {"Menu Mode"})

    def test_ctrl_b_toggles_the_sidebar(self):
        d = self.wide(self.open())
        self.pin_scope(d)
        d.activateWindow()
        self.app.processEvents()
        QTest.keyClick(d, Qt.Key.Key_B, Qt.KeyboardModifier.ControlModifier)
        self.assertTrue(d.sidebar_collapsed)
        QTest.keyClick(d, Qt.Key.Key_B, Qt.KeyboardModifier.ControlModifier)
        self.assertFalse(d.sidebar_collapsed)

    def test_selection_hidden_set_table_and_footer_survive_hide_and_show(self):
        d = self.wide(self.open())
        self.pin_scope(d)
        self.click_row(d, self.MENU)
        d.set_hidden({"Gameplay"})
        before = (d.sidebar.selection, set(d._hidden), self.rows(d), d.selection_text.text())
        self.assertTrue(before[3])
        d.set_sidebar_collapsed(True)
        self.app.processEvents()
        self.assertEqual(
            (d.sidebar.selection, set(d._hidden), self.rows(d), d.selection_text.text()), before
        )
        d.set_sidebar_collapsed(False)
        self.app.processEvents()
        self.assertEqual(
            (d.sidebar.selection, set(d._hidden), self.rows(d), d.selection_text.text()), before
        )

    def test_showing_again_restores_the_width_the_user_last_set(self):
        d = self.wide(self.open())
        self.pin_scope(d)
        self.set_sidebar_px(d, 280)
        d.set_sidebar_collapsed(True)
        self.app.processEvents()
        d.set_sidebar_collapsed(False)
        self.app.processEvents()
        self.assertEqual(d.splitter.sizes()[0], 280)

    def test_a_restored_width_stays_within_the_limits(self):
        d = self.wide(self.open())
        self.pin_scope(d)
        self.set_sidebar_px(d, 900)
        d.set_sidebar_collapsed(True)
        self.app.processEvents()
        d.set_sidebar_collapsed(False)
        self.app.processEvents()
        self.assertEqual(d.splitter.sizes()[0], view.SIDEBAR_MAX)

    def tip(self, dialog, key):
        return self.index_of(dialog, key).data(Qt.ItemDataRole.ToolTipRole)

    def test_a_context_row_tooltip_has_its_full_name(self):
        d = self.open()
        self.assertIn("Menu Mode", self.tip(d, self.MENU))
        self.assertIn("Gameplay", self.tip(d, self.GAMEPLAY))

    def test_a_mod_row_tooltip_is_the_mod_and_its_context(self):
        d = self.open()
        self.assertIn("Better Control Map (Menu Mode)", self.tip(d, self.MENU_MOD))

    def test_the_all_row_has_a_short_tooltip(self):
        d = self.open()
        self.assertEqual(self.tip(d, view.ALL_KEY), "All binds")

    def test_every_row_has_a_tooltip_even_when_the_name_is_short(self):
        d = self.wide(self.open())
        self.set_sidebar_px(d, view.SIDEBAR_MAX)  # nothing truncates here
        for i in d.sidebar._indexes():
            r = i.data(ROW_ROLE)
            want = r.mod if r.kind == "mod" else r.context
            self.assertIn(want, i.data(Qt.ItemDataRole.ToolTipRole) or "", r.key)

    def test_every_sidebar_row_has_an_accessible_name(self):
        d = self.shown(self.open())
        self.with_global_bind(d)
        indexes = list(d.sidebar._indexes())
        self.assertGreater(len(indexes), 4)
        for i in indexes:
            r = i.data(ROW_ROLE)
            want = r.mod if r.kind == "mod" else r.context
            name = i.data(Qt.ItemDataRole.AccessibleTextRole) or i.data(Qt.ItemDataRole.DisplayRole)
            self.assertTrue(name, r.key)
            self.assertIn(want, str(name), r.key)

    def test_selection_survives_a_rescan(self):
        d = self.open()
        d.sidebar.select(self.MENU)
        d.rescan()
        d._worker.wait()
        self.app.processEvents()
        self.assertEqual(d.sidebar.selection.wholes, {"Menu Mode"})
        self.assertEqual(self.binds(d), ["Better Control Map"])

    def test_an_old_stored_context_tab_is_ignored(self):
        d = self.open(MemoryStore({"context_tab": "Menu Mode"}))
        self.assertEqual(len(self.binds(d)), 19)
        self.assertEqual(d.sidebar.selection, view.EMPTY_SELECTION)

    def test_jump_resets_the_sidebar_to_all(self):
        d = self.open()
        d.sidebar.select(self.MENU)
        target = next(b for b in d.result.binds if b.context == "Gameplay")
        d.jump_to(target.id)
        self.assertEqual(d.sidebar.selection, view.EMPTY_SELECTION)
        self.assertEqual(d.tree.currentIndex().data(ID_ROLE), target.id)

    def test_footer_is_one_line_with_details_in_a_window(self):
        d = self.open()
        self.assertFalse(d.footer_text.wordWrap())
        d.details_btn.click()
        self.assertTrue(d.details_box.isVisible())
        self.assertIn("Select a save", d.details_box.findChild(QPlainTextEdit).toPlainText())
        d.details_box.accept()

    def test_show_once_is_modeless_and_reuses_the_open_dialog(self):
        made = []

        def make():
            made.append(KeybindDialog(lambda: DirVfs(GOLDEN), "P", MemoryStore()))
            return made[-1]

        first = show_once("P", make)
        self.assertTrue(first.isVisible())
        self.assertFalse(first.isModal())
        self.assertIs(show_once("P", make), first)  # reopened: same window
        other = show_once("Q", make)  # another profile: a new one
        self.assertIsNot(other, first)
        self.assertFalse(first.isVisible())
        other.reject()
        self.assertIsNot(show_once("Q", make), other)  # closed: made again
        self.assertEqual(len(made), 3)
        made[-1].reject()

    def test_modifier_warning_tooltip_and_jump(self):
        d = self.wide(self.open())
        sprint = next(b for b in d.result.binds if b.action == "Sprint")
        row = d._find_row(sprint.id)
        tip = row.siblingAtColumn(1).data(Qt.ItemDataRole.ToolTipRole)
        self.assertIn("Also the modifier in:", tip)
        d.tree.setCurrentIndex(row)
        rows = d.detail.findChildren(JumpRow)
        self.assertEqual(len(rows), 2)
        QTest.keyClicks(d.filter_box, "sprint")
        wait_for(lambda: len(self.binds(d)) == 1, "only Sprint to remain")
        self.assertEqual(d.detail.action.text(), "Sprint")
        link = next(row for row in d.detail.findChildren(JumpRow) if "Open UI" in row.text())
        # Qt can show the rebuilt detail widgets one event loop turn after the model changes.
        wait_for(link.isVisible, "the Open UI warning link to appear")
        click(link)  # The target is filtered out, so jumping should clear the filter.
        self.assertEqual(d.filter_box.text(), "")
        self.assertEqual(d._current().action, "Open UI")
        self.assertEqual(d.detail.action.text(), "Open UI")

    def test_selection_fills_the_detail_pane(self):
        d = self.open()
        target = next(b for b in d.result.binds if b.action == "Open UI")
        d.tree.setCurrentIndex(d._find_row(target.id))
        self.assertEqual(d.detail.action.text(), "Open UI")
        self.assertEqual(d.detail.path.text(), target.source.real_path)
        self.assertTrue(d.detail.open_btn.isEnabled())

    def selected_source(self):
        d = self.wide(self.open())
        target = next(b for b in d.result.binds if b.action == "Open UI")
        d.tree.setCurrentIndex(d._find_row(target.id))
        return d, target.source.real_path

    def test_copy_path_button_copies_the_selected_source(self):
        d, path = self.selected_source()
        with unittest.mock.patch(
            "keybind_manager.ui.native_host.QGuiApplication.clipboard"
        ) as clipboard:
            click(d.detail.copy_btn)
            clipboard.return_value.setText.assert_called_once_with(path)
        self.assertTrue(d.detail.notice.isVisible())
        self.assertEqual(d.detail.notice.text(), "Path copied.")

    def test_show_in_folder_button_reveals_the_selected_source(self):
        d, source = self.selected_source()
        path = os.path.normpath(source)
        # Exercise Explorer on the Linux CI runners too.
        with (
            unittest.mock.patch("keybind_manager.ui.native_host.sys") as system,
            unittest.mock.patch("keybind_manager.ui.native_host.subprocess.Popen") as launch,
            unittest.mock.patch(
                "keybind_manager.ui.native_host.QDesktopServices.openUrl"
            ) as open_url,
        ):
            system.platform = "win32"
            click(d.detail.folder_btn)
            launch.assert_called_once_with(["explorer", "/select,", path])
            open_url.assert_not_called()
            system.platform = "linux"
            click(d.detail.folder_btn)
            launch.assert_called_once()
            open_url.assert_called_once()
            folder = open_url.call_args.args[0].toLocalFile()
            self.assertEqual(os.path.normpath(folder), os.path.dirname(path))

    def test_one_gesture_opens_once(self):
        d = self.open()
        opened = []
        d._open = opened.append
        idx = d.tree.currentIndex()
        open_cell = idx.siblingAtColumn(7)
        d.tree.clicked.emit(open_cell)  # a double-click on the open icon:
        d.tree.activated.emit(open_cell)  # click, then activated
        d.tree.activated.emit(idx.siblingAtColumn(2))  # double-click or Enter elsewhere
        self.assertEqual(len(opened), 2)

    def test_enter_on_the_open_cell_opens(self):
        d = self.open()
        opened = []
        d._open = opened.append
        d.show()
        d.tree.setFocus()
        d.tree.setCurrentIndex(d.tree.currentIndex().siblingAtColumn(7))
        QTest.keyClick(d.tree, Qt.Key.Key_Return)
        self.assertEqual(len(opened), 1)

    def test_click_then_enter_on_the_open_cell_opens_twice(self):
        d = self.open()
        opened = []
        d._open = opened.append
        d.show()
        d.tree.setFocus()
        cell = d.tree.currentIndex().siblingAtColumn(7)
        d.tree.scrollTo(cell)
        self.assertTrue(d.tree.viewport().rect().contains(d.tree.visualRect(cell)))
        center = d.tree.visualRect(cell).center()
        QTest.mouseClick(d.tree.viewport(), Qt.MouseButton.LeftButton, pos=center)
        QTest.keyClick(d.tree, Qt.Key.Key_Return)
        self.assertEqual(len(opened), 2)

    def test_real_double_click_on_the_open_cell_opens_once(self):
        d = self.open()
        opened = []
        d._open = opened.append
        d.show()
        cell = d.tree.currentIndex().siblingAtColumn(7)
        d.tree.scrollTo(cell)
        self.assertTrue(d.tree.viewport().rect().contains(d.tree.visualRect(cell)))
        center = d.tree.visualRect(cell).center()
        QTest.mouseClick(d.tree.viewport(), Qt.MouseButton.LeftButton, pos=center)
        QTest.mouseDClick(d.tree.viewport(), Qt.MouseButton.LeftButton, pos=center)
        self.assertEqual(len(opened), 1)

    def _open_target(self, result):
        calls = []

        def fake_open_at(path, line, template):
            calls.append((path, line, template))
            return result

        d = self.open(editor_command="ed {path}", open_at=fake_open_at)
        target = next(b for b in d.result.binds if b.source.line and b.source.real_path)
        return d, target, calls

    def test_key_column_fits_long_chords_and_codes_even_after_filtering(self):
        from PyQt6.QtGui import QFontMetrics

        from keybind_manager.model import KeyChord
        from keybind_manager.ui import theme
        from keybind_manager.ui.bind_model import COL_KEY
        from keybind_manager.ui.paint import paint_chord

        d = self.shown(self.open())
        d.grouping.setCurrentText("None")
        source = next(b for b in d.result.binds if b.counts)
        d.resize(1800, 860)
        self.app.processEvents()
        metrics = QFontMetrics(theme.font(theme.BODY, theme.FS_XS))
        note = next(row.note for row in d.model.rows.values() if row.note)
        self.assertGreaterEqual(
            d.tree.columnWidth(COL_KEY), metrics.horizontalAdvance(note) + theme.SP_L
        )
        binds = [
            dataclasses.replace(source, chord=KeyChord(code, frozenset(mods)))
            for code, mods in ((87, [29, 42]), (183, [29]))
        ]
        d.filter_box.setText("key:Z")
        d._scanned(dataclasses.replace(d._full, binds=binds))
        width = d.tree.columnWidth(COL_KEY)
        d.filter_box.clear()
        d._refresh()
        self.assertEqual(len(d.model.rows), 2)
        self.assertEqual(d.tree.columnWidth(COL_KEY), width)
        for row in d.model.rows.values():
            end = paint_chord(
                None,
                theme.SP_S,
                0,
                row.modifiers,
                row.key,
                big=False,
                key_fg=theme.color("bone"),
                key_border=theme.color("line_hi"),
            )
            self.assertGreaterEqual(width, end + 6 + metrics.horizontalAdvance(row.code), row.key)

        d.tree.setColumnWidth(COL_KEY, 160)
        d.resize(1600, 860)
        d._scanned(d._full)
        self.assertEqual(d.tree.columnWidth(COL_KEY), 160)

    def test_default_width_keeps_long_keys_and_readable_text_columns(self):
        from PyQt6.QtGui import QFontMetrics

        from keybind_manager.ui import theme
        from keybind_manager.ui.bind_model import COL_ACTION, COL_KEY, COL_MOD, COL_SOURCE
        from keybind_manager.ui.paint import paint_chord

        from .helpers import bind

        d = self.shown(self.open())
        d.grouping.setCurrentText("Mod")
        d.resize(1280, 860)
        binds = [bind(1, 87, (29, 42)), bind(2, 183, (29,)), bind(3, 29, mod="Bare Ctrl")]
        d._scanned(dataclasses.replace(d._full, binds=binds))
        self.app.processEvents()
        width = d.tree.columnWidth
        metrics = QFontMetrics(theme.font(theme.BODY, theme.FS_XS))
        note = next(row.note for row in d.model.rows.values() if row.note)
        self.assertGreaterEqual(width(COL_KEY), metrics.horizontalAdvance(note) + theme.SP_L)
        self.assertGreaterEqual(min(width(COL_MOD), width(COL_ACTION)), 90)
        for row in d.model.rows.values():
            end = paint_chord(
                None,
                theme.SP_S,
                0,
                row.modifiers,
                row.key,
                big=False,
                key_fg=theme.color("bone"),
                key_border=theme.color("line_hi"),
            )
            self.assertGreaterEqual(width(COL_KEY), end + 6 + metrics.horizontalAdvance(row.code))
        narrow = width(COL_KEY)
        d.tree.setColumnWidth(COL_SOURCE, 180)
        self.app.processEvents()
        self.assertEqual(
            d.tree.horizontalScrollBar().isVisible(),
            d.tree.header().length() > d.tree.viewport().width(),
        )
        cell = d.tree.currentIndex().siblingAtColumn(7)
        d.tree.scrollTo(cell)
        self.assertTrue(d.tree.viewport().rect().contains(d.tree.visualRect(cell)))
        d.resize(1800, 860)
        self.app.processEvents()
        self.assertFalse(d.tree.horizontalScrollBar().isVisible())
        self.assertEqual(width(COL_KEY), narrow)
        available = width(COL_MOD) + width(COL_ACTION)
        self.assertGreater(available, 180)
        d.tree.setColumnWidth(COL_SOURCE, width(COL_SOURCE) + 40)
        self.app.processEvents()
        self.assertEqual(width(COL_MOD) + width(COL_ACTION), available - 40)
        d.tree.setColumnWidth(COL_KEY, 160)
        d.resize(1280, 860)
        self.app.processEvents()
        d._scanned(d._full)
        self.assertEqual(width(COL_KEY), 160)
        self.assertGreaterEqual(min(width(COL_MOD), width(COL_ACTION)), 90)

    def test_automatic_key_width_follows_grouping_but_manual_width_is_preserved(self):
        from keybind_manager.ui.bind_model import COL_KEY

        from .helpers import bind

        d = self.shown(self.open())
        binds = [bind(1, 87, (29, 42)), bind(2, 183, (29,))]
        d._scanned(dataclasses.replace(d._full, binds=binds))
        orientation = Qt.Orientation.Horizontal
        self.assertEqual(d.model.headerData(COL_KEY, orientation), "Modifiers")
        self.assertEqual(
            d.model.headerData(COL_KEY, orientation, Qt.ItemDataRole.AccessibleTextRole),
            "Modifiers, ascending",
        )
        compact = d.tree.columnWidth(COL_KEY)
        d.tree.setExpanded(d._find_row(2).parent(), False)
        d.jump_to(1)
        d.grouping.setCurrentText("None")
        self.assertEqual(d.model.headerData(COL_KEY, orientation), "Key")
        full = d.tree.columnWidth(COL_KEY)
        self.assertGreater(full, compact)
        self.assertEqual(d.tree.currentIndex().data(ID_ROLE), 1)
        d.grouping.setCurrentText("Mod")
        self.assertEqual(d.tree.columnWidth(COL_KEY), full)
        d.grouping.setCurrentText("Key")
        self.assertEqual(d.model.headerData(COL_KEY, orientation), "Modifiers")
        self.assertEqual(d.tree.columnWidth(COL_KEY), compact)
        self.assertFalse(d.tree.isExpanded(d._find_row(2).parent()))
        d.filter_box.setText("key:F11")
        d._refresh()
        self.assertEqual(set(d.model.rows), {1})
        self.assertEqual(d.tree.columnWidth(COL_KEY), compact)
        d.tree.setColumnWidth(COL_KEY, 180)
        d.grouping.setCurrentText("None")
        d._scanned(d._full)
        self.assertEqual(d.tree.columnWidth(COL_KEY), 180)

    def test_long_save_name_leaves_details_and_action_visible(self):
        from .helpers import TempTree
        from .test_plugin_defaults import BASE, plugin
        from .test_save_keys import save_bytes

        name = "Save7_01234567_0_4865726F_Riften_000011_20260203152812_1_1.ess"
        with TempTree({BASE: plugin(), f"saves/{name}": save_bytes()}) as root:
            path = os.path.join(root, "saves", name)
            d = KeybindDialog(
                lambda: DirVfs(root, load_order=("OBody.esp",)), "NAC", saves=lambda: [path]
            )
            self.addCleanup(d.deleteLater)
            self.addCleanup(d.reject)
            d.show()
            self.app.processEvents()
            d._worker.wait()
            self.app.processEvents()
            self.assertLess(d.detail.context_box.minimumSizeHint().width(), d.detail.width())
            initial_edge = d.detail.copy_btn.mapTo(d.detail, d.detail.copy_btn.rect().topRight())
            self.assertLess(initial_edge.x(), d.detail.width())
            self.choose_save(d, path)
            d._worker.wait()
            self.app.processEvents()
            d.filter_box.setText("obody")
            d._refresh()
            for _ in range(4):
                self.app.processEvents()
            self.assertIn("Hero", d.save_button.text())
            self.assertIn("Save7", d.save_button.text())
            self.assertEqual(d.save_button.toolTip(), path)
            self.assertGreaterEqual(d.tree.columnWidth(3), 90)
            edge = d.detail.copy_btn.mapTo(d.detail, d.detail.copy_btn.rect().topRight())
            self.assertLess(edge.x(), d.detail.width())
            self.assertFalse(d.detail.open_btn.isEnabled())
            os.remove(path)
            d.rescan()
            d._worker.wait()
            self.app.processEvents()
            self.assertTrue(d.result.warnings)
            self.assertFalse(d._current().counts)

    def test_selected_save_caption_escapes_literal_ampersands(self):
        from .helpers import TempTree
        from .test_save_keys import save_bytes

        name = "Save7_01234567_0_412642_C&D_000011_20260203152812_1_1.ess"
        with TempTree({f"saves/{name}": save_bytes()}) as root:
            path = os.path.join(root, "saves", name)
            d = self.open(root=root, saves=lambda: [path])
            self.choose_save(d, path)
            self.assertTrue(d._worker.wait(5000))
            self.app.processEvents()

            self.assertEqual(d.save_button.text(), "Save7 · A&&B · C&&D · Browse…")
            self.assertTrue(d.save_button.shortcut().isEmpty())
            self.assertEqual(d.selected_save, path)
            self.assertEqual(d.save_button.toolTip(), path)

    def test_viewer_key_tracks_cosave_selection_and_unknown_assignments(self):
        from pathlib import Path

        from keybind_manager.ui.viewer_key import ViewerKeyDialog

        from .helpers import TempTree
        from .test_hotkey_handlers import FILES, cosave, keys

        files = {
            **FILES,
            "saves/Hero.skse": cosave(keys((1, 0, 79, 7))),
            "saves/Other.ess": b"",
            "saves/Other.skse": cosave(),
        }
        with TempTree(files) as root:
            paths = [str(Path(root, "saves", name)) for name in ("Hero.ess", "Other.ess")]
            d = KeybindDialog(
                lambda: DirVfs(root),
                "NAC",
                saves=lambda: paths,
                viewer_settings=(Path(root, "Magelight.json"), None),
            )
            self.addCleanup(d.deleteLater)
            self.addCleanup(d.reject)
            self.app.processEvents()
            for index, assigned in ((0, False), (1, True), (2, False), (0, False)):
                self.choose_save(d, paths[index - 1] if index else "")
                self.assertTrue(d._worker.wait(5000))
                self.app.processEvents()
                d.viewer_button.trigger()
                picker = d.findChildren(ViewerKeyDialog)[-1]
                picker.combo.setCurrentIndex(picker.combo.findData(79))
                self.assertEqual("My EHS" in picker.details.toPlainText(), assigned)
                self.assertEqual("unconfirmed" in picker.status.text().lower(), index == 0)
                picker.combo.setCurrentIndex(picker.combo.findData(2))
                self.assertFalse(picker.details.toPlainText())
                picker.reject()

    def test_assumed_conflicts_follow_saved_key_and_preserve_confirmed_counts(self):
        from keybind_manager.model import Severity
        from keybind_manager.scanner import summary

        from .helpers import TempTree
        from .test_plugin_defaults import BASE, plugin
        from .test_save_keys import save_bytes

        files = {
            BASE: plugin(),
            "bad.ess": b"",
            "same.ess": save_bytes(24),
            "changed.ess": save_bytes(33),
            "clear.ess": save_bytes(-1),
            "mods/OAR/SKSE/Plugins/OpenAnimationReplacer.ini": "[UI]\nbEnableUI = true\nuToggleUIKey = 24\nuToggleUIKeyShift = 1\n"
            "uToggleUIKeyCtrl = 0\nuToggleUIKeyAlt = 0\n",
        }
        with TempTree(files) as root:
            paths = [os.path.join(root, name) for name in files if name.endswith(".ess")]
            store = MemoryStore()
            d = KeybindDialog(
                lambda: DirVfs(root, load_order=("OBody.esp",)), "NAC", store, saves=lambda: paths
            )
            self.addCleanup(d.deleteLater)
            self.addCleanup(d.reject)
            self.app.processEvents()

            def wait_row():
                self.assertTrue(d._worker.wait(5000))
                self.app.processEvents()
                return next(b for b in d.result.binds if b.mod == "OBody Next Generation")

            row = wait_row()
            before = summary(d.result)
            self.assertNotIn(row.id, d.result.by_bind)
            self.assertFalse(d.assume_defaults.isChecked())
            d.assume_defaults.click()
            self.assertEqual(summary(d.result), before)
            self.assertFalse(row.counts)
            for index in (0, 1, 2, 3, 4, 0):
                self.choose_save(d, paths[index - 1] if index else "")
                row = wait_row()
                findings = d.result.by_bind.get(row.id, [])
                assumed = [f for f in findings if f.severity is Severity.ASSUMED]
                self.assertEqual(len(assumed), int(index in (0, 1)))
                if assumed:
                    self.assertIn("LShift + O", assumed[0].summary)
                    self.assertIn("OBody", assumed[0].summary)
                    self.assertIn("Assumed", view.detail(row, d.result).notes[0][1])
                if index == 1:
                    self.assertTrue(any("bad.ess" in w for w in d.result.warnings))
                if index == 2:
                    self.assertEqual([f.severity for f in findings], [Severity.OVERLAP])
                if index == 4:
                    self.assertIsNone(row.chord)
            d._save()
            self.assertEqual(store.data["assume_defaults"], "1")
            d.assume_defaults.click()
            self.assertNotIn(row.id, d.result.by_bind)

    def test_choose_change_and_clear_profile_save(self):
        from pathlib import Path

        from keybind_manager.ui.viewer_key import ViewerKeyDialog

        from .helpers import TempTree
        from .test_plugin_defaults import BASE, plugin
        from .test_save_keys import save_bytes

        files = {BASE: plugin(), "saves/A.ess": save_bytes(), "saves/B.ess": save_bytes(-1)}
        with TempTree(files) as root:
            paths = [os.path.join(root, "saves", name) for name in ("A.ess", "B.ess")]
            d = KeybindDialog(
                lambda: DirVfs(root, load_order=("OBody.esp",)),
                "NAC",
                saves=lambda: paths,
                viewer_settings=(Path(root, "Magelight.json"), None),
            )
            self.addCleanup(d.deleteLater)
            self.addCleanup(d.reject)
            self.app.processEvents()

            def wait_for_row():
                self.assertTrue(d._worker.wait(5000))
                self.app.processEvents()
                (row,) = [b for b in d.result.binds if b.mod == "OBody Next Generation"]
                return row

            self.assertFalse(wait_for_row().counts)
            self.assertEqual(d.selected_save, "")
            self.choose_save(d, paths[0])
            self.assertFalse(d.viewer_button.isEnabled())
            row = wait_for_row()
            self.assertEqual(row.chord.code, 33)
            self.assertEqual(row.source.origin, "NAC")
            self.assertTrue(d.viewer_button.isEnabled())
            d.viewer_button.trigger()
            picker = d.findChild(ViewerKeyDialog)
            picker.combo.setCurrentIndex(picker.combo.findData(33))
            self.assertIn("Presets list key", picker.details.toPlainText())
            picker.combo.setCurrentIndex(picker.combo.findData(24))
            self.assertNotIn("Presets list key", picker.details.toPlainText())
            picker.reject()
            self.assertIn("A.ess", d.save_button.text())
            self.assertTrue(d.save_button.isEnabled())
            paths.reverse()  # refresh must retain the exact selected file, not its index
            d.rescan()
            self.assertEqual(wait_for_row().chord.code, 33)
            self.assertEqual(d.selected_save, paths[1])
            first = paths.pop()  # still on disk, outside the profile list
            d.rescan()
            self.assertFalse(wait_for_row().counts)
            self.assertEqual(d.selected_save, "")
            self.assertTrue(d.result.warnings)
            paths.insert(0, first)
            d.rescan()
            wait_for_row()
            self.choose_save(d, paths[1])
            self.assertIsNone(wait_for_row().chord)
            self.choose_save(d, "")
            self.assertFalse(wait_for_row().counts)

    def test_publish_viewer_snapshot_is_explicit_and_tracks_the_successful_scan(self):
        from pathlib import Path

        from keybind_manager.model import SetIn

        from .helpers import TempTree
        from .test_plugin_defaults import BASE, plugin
        from .test_save_keys import save_bytes

        files = {BASE: plugin(), "saves/Hero.ess": save_bytes(33)}
        published = unittest.mock.Mock()
        changed = unittest.mock.Mock()
        with TempTree(files) as root:
            path = str(Path(root, "saves/Hero.ess"))
            paths = [path]
            d = self.open(
                root=root,
                load_order=("OBody.esp",),
                saves=lambda: paths,
                publish_viewer=published,
                viewer_selection_changed=changed,
            )
            self.shown(d)
            wait_for(d.publish_viewer_button.isEnabled, "profile-only publication")
            self.assertIn(d.publish_viewer_button, d.tools_button.menu().actions())
            self.assertIn("profile-only", d.publish_viewer_button.text())
            published.assert_not_called()
            self.choose_save(d, path)
            self.assertFalse(d.publish_viewer_button.isEnabled())
            wait_for(d.publish_viewer_button.isEnabled, "save publication")
            self.assertIn("selected save", d.publish_viewer_button.text())
            changed.assert_called_once_with(path)
            published.assert_not_called()
            with unittest.mock.patch.object(QMessageBox, "information"):
                d.publish_viewer_button.trigger()
            result, selected, _, _, revision = published.call_args.args
            self.assertEqual(selected, path)
            self.assertEqual(revision, d._scan_save_revision)
            self.assertTrue(any(row.source.set_in is SetIn.SAVE for row in result.binds))

            self.choose_save(d, "")
            wait_for(d.publish_viewer_button.isEnabled, "profile-only publication")
            self.assertEqual(changed.call_args.args, ("",))
            with unittest.mock.patch.object(QMessageBox, "information"):
                d.publish_viewer_button.trigger()
            result, selected, _, _, revision = published.call_args.args
            self.assertFalse(selected)
            self.assertIsNone(revision)
            self.assertFalse(any(row.source.set_in is SetIn.SAVE for row in result.binds))

    def test_classic_tools_menu_omits_external_browser_actions(self):
        publish = unittest.mock.Mock()
        d = self.open(publish_viewer=publish)
        wait_for(d.publish_viewer_button.isEnabled, "profile-only publication")
        actions = d.tools_button.menu().actions()
        labels = {action.text() for action in actions}
        self.assertNotIn("Open in browser", labels)
        self.assertNotIn("Export browser viewer…", labels)
        self.assertIn(d.publish_viewer_button, actions)
        self.assertIn(d.contexts_button, actions)
        d.assume_defaults.setChecked(True)
        with unittest.mock.patch.object(QMessageBox, "information"):
            d.publish_viewer_button.trigger()
        publish.assert_called_once()
        self.assertEqual(publish.call_args.kwargs, {"assume_defaults": True})

    def test_legacy_assumed_defaults_publication_survives_launch_before_close(self):
        from pathlib import Path
        from tempfile import TemporaryDirectory

        from .test_viewer import Organizer, plugin_tools

        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        organizer = Organizer()
        organizer.root = Path(temp.name)
        organizer.profile = "Test profile"
        tool = plugin_tools.KeybindManagerTool()
        tool.init(organizer)
        store = plugin_tools._PersistentStore(organizer, tool.name())

        def publish(*args, **kwargs):
            tool._publish_viewer_snapshot(organizer.profile, *args, **kwargs)

        d = self.shown(self.open(store, publish_viewer=publish))
        wait_for(d.publish_viewer_button.isEnabled, "profile-only publication")
        target = organizer.root / "SKSE/Plugins/KeybindManager/projection.json"
        with (
            unittest.mock.patch.object(QMessageBox, "information"),
            unittest.mock.patch("keybind_manager.vfs.OrganizerVfs", return_value=DirVfs(GOLDEN)),
        ):
            for assumed in (True, False):
                with self.subTest(assumed=assumed):
                    click(d.assume_defaults)
                    self.assertEqual(d.assume_defaults.isChecked(), assumed)
                    d.publish_viewer_button.trigger()
                    published = json.loads(target.read_bytes())
                    self.assertEqual(published["assumeDefaults"], assumed)
                    self.assertTrue(organizer.launch("skse64_loader.exe"))
                    refreshed = json.loads(target.read_bytes())
                    self.assertNotEqual(refreshed["publicationId"], published["publicationId"])
                    self.assertEqual(refreshed["assumeDefaults"], assumed)
                    self.assertEqual(store.get("assume_defaults"), "1" if assumed else "")
                    self.assertFalse(d._closing)

    def test_publish_viewer_requires_rescan_when_selected_file_changes(self):
        from pathlib import Path

        from .helpers import TempTree
        from .test_plugin_defaults import BASE, plugin
        from .test_save_keys import save_bytes

        files = {BASE: plugin(), "saves/Hero.ess": save_bytes(33)}
        published = unittest.mock.Mock()
        changed = unittest.mock.Mock()
        with TempTree(files) as root:
            path = str(Path(root, "saves/Hero.ess"))
            paths = [path]
            d = self.open(
                root=root,
                load_order=("OBody.esp",),
                saves=lambda: paths,
                publish_viewer=published,
                viewer_selection_changed=changed,
            )
            self.choose_save(d, path)
            wait_for(d.publish_viewer_button.isEnabled, "save publication")
            with open(path, "ab") as file:
                file.write(b"changed")
            with unittest.mock.patch.object(QMessageBox, "warning") as warning:
                d.publish_viewer_button.trigger()
            warning.assert_called_once()
            self.assertIn("Rescan", warning.call_args.args[-1])
            published.assert_not_called()
            self.assertEqual(changed.call_count, 2)
            self.assertEqual(changed.call_args.args, (path,))
            paths.clear()
            d.rescan()
            wait_for(d.publish_viewer_button.isEnabled, "profile-only publication")
            changed.assert_called_with("")
            self.assertFalse(d.selected_save)

    def test_publish_viewer_invalidates_when_file_changes_inside_callback(self):
        from pathlib import Path

        from .helpers import TempTree
        from .test_plugin_defaults import BASE, plugin
        from .test_save_keys import save_bytes

        with TempTree({BASE: plugin(), "saves/Hero.ess": save_bytes(33)}) as root:
            path = str(Path(root, "saves/Hero.ess"))
            changed = unittest.mock.Mock()

            def publish(*args, **kwargs):
                Path(path).write_bytes(save_bytes(34))
                raise ValueError("Selected save changed. Rescan first.")

            d = self.open(
                root=root,
                load_order=("OBody.esp",),
                saves=lambda: [path],
                publish_viewer=publish,
                viewer_selection_changed=changed,
            )
            self.choose_save(d, path)
            wait_for(d.publish_viewer_button.isEnabled, "save publication")
            with unittest.mock.patch.object(QMessageBox, "warning"):
                d.publish_viewer_button.trigger()
            self.assertEqual(changed.call_count, 2)
            self.assertEqual(changed.call_args.args, (path,))
            self.assertIsNone(d._scan_save_revision)

    def test_save_browser_highlight_filter_refresh_cancel_do_not_scan(self):
        from .helpers import TempTree
        from .test_plugin_defaults import BASE, plugin
        from .test_save_keys import save_bytes

        files = {BASE: plugin(), "saves/A.ess": save_bytes(33), "saves/B.ess": save_bytes(24)}
        with TempTree(files) as root:
            a, b = (os.path.join(root, "saves", name) for name in ("A.ess", "B.ess"))
            d = self.shown(self.open(root=root, load_order=("OBody.esp",), saves=lambda: [a, b]))
            initial = d.result
            initial_worker = d._worker
            browser = self.open_save_browser(d)
            self.assertTrue(browser.select_path(a))
            browser.search.setText("B.ess")
            self.assertTrue(browser.select_path(b))
            click(browser.refresh_button)
            wait_for(lambda: not browser.loading, "refreshed save catalog")
            self.assertTrue(browser.select_path(b))
            self.assertIs(d.result, initial)
            self.assertIs(d._worker, initial_worker)
            self.assertEqual(d.selected_save, "")
            click(browser.cancel_button)
            self.app.processEvents()
            self.assertIsNone(d._save_browser)
            self.assertIs(d.result, initial)
            self.assertIs(d._worker, initial_worker)
            self.assertEqual(d.selected_save, "")

            with unittest.mock.patch.object(d, "rescan", wraps=d.rescan) as rescan:
                self.choose_save(d, a)
                wait_for(lambda: d.result is not initial and d.save_button.isEnabled(), "saved A")
                rescan.assert_called_once_with()
            self.assertEqual(d.selected_save, a)
            saved_result = d.result
            saved_worker = d._worker
            browser = self.open_save_browser(d)
            self.assertEqual(browser.save_list.currentItem().data(0, Qt.ItemDataRole.UserRole), a)
            self.assertTrue(browser.select_path(b))
            click(browser.cancel_button)
            self.app.processEvents()
            self.assertEqual(d.selected_save, a)
            self.assertIs(d.result, saved_result)
            self.assertIs(d._worker, saved_worker)

    def test_unavailable_save_directory_still_scans_mod_files(self):
        def denied():
            raise PermissionError("saves unavailable")

        d = KeybindDialog(lambda: DirVfs(GOLDEN), "NAC", saves=denied)
        self.addCleanup(d.deleteLater)
        self.addCleanup(d.reject)
        self.app.processEvents()
        self.assertIsNotNone(d._worker)
        d._worker.wait()
        self.app.processEvents()
        self.assertEqual(len(d.result.binds), 19)
        self.assertTrue(d.result.warnings)
        self.assertTrue(d.save_button.isEnabled())
        browser = self.open_save_browser(d)
        self.assertEqual(browser.save_list.topLevelItemCount(), 0)
        self.assertTrue(browser.status.text())
        self.assertFalse(browser.use_button.isEnabled())
        self.assertTrue(browser.refresh_button.isEnabled())
        click(browser.cancel_button)

    def test_plugin_default_cannot_open_binary_in_text_editor(self):
        from keybind_manager.opener import Opened

        from .helpers import TempTree
        from .test_plugin_defaults import BASE, plugin

        d, _, calls = self._open_target(Opened(True, "VS Code"))
        with TempTree({BASE: plugin()}) as root:
            result = scan(DirVfs(root, load_order=("OBody.esp",)))
            (row,) = [b for b in result.binds if b.mod == "OBody Next Generation"]
            d.detail.show_detail(view.detail(row, result))
            d._open(row)
            self.assertFalse(calls)
            self.assertFalse(d.detail.open_btn.isEnabled())
            self.assertTrue(d.detail.folder_btn.isEnabled())
            self.assertTrue(d.detail.copy_btn.isEnabled())

    def test_open_uses_the_editor_at_the_line(self):
        from keybind_manager.opener import Opened

        d, target, calls = self._open_target(Opened(True, "VS Code"))
        with unittest.mock.patch("keybind_manager.ui.native_host.QDesktopServices.openUrl") as url:
            d._open(target)
        url.assert_not_called()
        self.assertEqual(calls, [(target.source.real_path, target.source.line, "ed {path}")])
        self.assertEqual(d.detail.notice.text(), f"Opened in VS Code at line {target.source.line}.")

    def test_open_falls_back_to_the_default_app(self):
        from keybind_manager.opener import Opened

        d, target, _ = self._open_target(Opened(False, ""))
        with unittest.mock.patch("keybind_manager.ui.native_host.QDesktopServices.openUrl") as url:
            d._open(target)
        url.assert_called_once()
        self.assertEqual(
            d.detail.notice.text(),
            f"VS Code not found. Opened in the default app; look for "
            f"{target.source.setting} on line {target.source.line}.",
        )

    def test_selection_survives_a_refilter(self):
        d = self.open()
        target = next(b for b in d.result.binds if b.action == "Sprint")
        d.tree.setCurrentIndex(d._find_row(target.id))
        d.grouping.setCurrentText("Mod")
        self.assertEqual(d.tree.currentIndex().data(ID_ROLE), target.id)

    def test_header_click_sorts_and_toggles(self):
        d = self.open()
        d.grouping.setCurrentText("None")
        d._sort_clicked(2)
        mods = [t for _, t in self.rows(d)]
        self.assertGreater(len(set(mods)), 1)
        self.assertEqual(mods, sorted(mods, key=str.casefold))
        d._sort_clicked(2)
        mods = [t for _, t in self.rows(d)]
        self.assertEqual(mods, sorted(mods, key=str.casefold, reverse=True))
        self.assertEqual(d.model.headerData(2, Qt.Orientation.Horizontal), "Mod")
        self.assertEqual(
            d.model.headerData(2, Qt.Orientation.Horizontal, Qt.ItemDataRole.AccessibleTextRole),
            "Mod, descending",
        )

    def test_choices_persist_and_theme_stays_in_the_dialog(self):
        store = MemoryStore()
        d = self.open(store)
        d.grouping.setCurrentText("Mod")
        d.accept()
        self.assertEqual(store.data["group_by"], "Mod")
        self.assertTrue(store.data["geometry"])
        self.assertEqual(self.app.styleSheet(), "")
        again = self.open(store)
        self.assertEqual(again.grouping.currentText(), "Mod")

    def test_closing_mid_scan_does_not_block(self):
        from threading import Event

        from keybind_manager.ui import native_host as dialog_module

        release = Event()

        class SlowParser:
            name = "Slow"

            def parse(self, vfs):
                from keybind_manager.model import ParseResult

                release.wait(5)
                return ParseResult()

        d = self.open()

        def slow_scan(snap, **kwargs):
            return scan(snap, parsers=[SlowParser()], **kwargs)

        with unittest.mock.patch.object(dialog_module, "scan", slow_scan):
            d.rescan()
            worker = d._worker
            self.assertTrue(worker.isRunning())
            started = time.monotonic()
            d.reject()
            self.assertLess(time.monotonic() - started, 1)
            self.assertIn(worker, dialog_module._ORPHANS)
            release.set()
            worker.wait()
            self.app.processEvents()
        self.assertNotIn(worker, dialog_module._ORPHANS)

    def test_refilter_keeps_the_scan_status(self):
        d = self.open()
        d._show_message("The scan failed: boom")
        d.conflicts_only.setChecked(True)
        self.assertIs(d.stack.currentWidget(), d.message)
        self.assertEqual(d.message.text(), "The scan failed: boom")
        self.assertTrue(d.pills["binds"].property("stale"))
        self.assertEqual(d.detail.action.text(), "No bind selected")

    def test_save_and_rescan_wait_for_worker_exit_after_success_or_failure(self):
        from threading import Event

        from keybind_manager.ui import native_host as dialog_module

        for failed in (False, True):
            with self.subTest(failed=failed):
                reported, release = Event(), Event()

                class SlowExitWorker(dialog_module.ScanWorker):
                    def run(self):
                        if failed:
                            self.failed.emit("scan error")
                        else:
                            super().run()
                        reported.set()
                        release.wait(5)

                d = KeybindDialog(lambda: DirVfs(GOLDEN), "NAC", saves=lambda: ["A.ess"])
                self.addCleanup(d.deleteLater)
                self.addCleanup(d.reject)
                with unittest.mock.patch.object(dialog_module, "ScanWorker", SlowExitWorker):
                    self.app.processEvents()
                try:
                    self.assertTrue(reported.wait(5))
                    self.app.processEvents()
                    if failed:
                        self.assertIn("scan error", d.message.text())
                    else:
                        self.assertIsNotNone(d.result)
                    self.assertTrue(d._worker.isRunning())
                    self.assertFalse(d.save_button.isEnabled())
                    self.assertFalse(d.rescan_btn.isEnabled())
                finally:
                    release.set()
                    self.assertTrue(d._worker.wait(5000))
                self.app.processEvents()
                self.assertTrue(d.save_button.isEnabled())
                self.assertTrue(d.rescan_btn.isEnabled())

    def test_scan_failure_is_shown_not_raised(self):
        def broken():
            raise RuntimeError("organizer gone")

        d = KeybindDialog(broken, "Test profile", MemoryStore(), saves=lambda: ["A.ess"])
        self.addCleanup(d.deleteLater)
        self.app.processEvents()
        self.assertIn("organizer gone", d.message.text())
        self.assertIsNone(d._worker)
        self.assertTrue(d.save_button.isEnabled())
        self.assertTrue(d.rescan_btn.isEnabled())

    def assert_initial_scan_page(self, d):
        self.assertTrue(d.initial_status.isVisible())
        for widget in (
            d.pills["binds"],
            d.filter_box,
            d.sidebar_toggle,
            d.scope_sidebar,
            d.add_filter_button,
            d.visibility_button,
            d.tree,
            d.detail,
            d.footer_text,
            d.tools_button,
            d.save_button,
            d.rescan_btn,
        ):
            self.assertFalse(widget.isVisible(), widget)
        self.assertTrue(all(not s.isEnabled() for s in d.findChildren(QShortcut)))

    def test_initial_scan_reveals_main_interface_after_result(self):
        from threading import Event

        from keybind_manager.ui import native_host as dialog_module

        entered, release = Event(), Event()

        def slow_scan(snap, **kwargs):
            entered.set()
            release.wait(5)
            result = scan(snap, **kwargs)
            result.warnings.append("Test scan warning")
            return result

        store = MemoryStore({"group_by": "Mod", "excluded_mods": "Wheeler"})
        d = KeybindDialog(lambda: DirVfs(GOLDEN), "Test profile", store)
        self.addCleanup(d.deleteLater)
        self.addCleanup(d.reject)
        d.show()
        self.assert_initial_scan_page(d)
        self.assertIsNone(d._worker)
        self.assertIn("Scanning", d.initial_status.text())
        self.assertIn("Test profile", d.initial_profile.text())
        self.assertTrue(d.initial_profile.isVisible())
        self.assertTrue(d.initial_progress.isVisible())
        self.assertFalse(d.retry_btn.isVisible())

        with unittest.mock.patch.object(dialog_module, "scan", slow_scan):
            try:
                wait_for(entered.is_set, "initial scan worker")
                self.assert_initial_scan_page(d)
                QTest.keyClick(d, Qt.Key.Key_B, Qt.KeyboardModifier.ControlModifier)
                QTest.keyClick(d, Qt.Key.Key_M, Qt.KeyboardModifier.ControlModifier)
                QTest.keyClick(d, Qt.Key.Key_F, Qt.KeyboardModifier.ControlModifier)
                self.assertTrue(d.sidebar_collapsed)
                self.assertFalse(d.contexts_window.isVisible())
                self.assertFalse(d.filter_box.hasFocus())
            finally:
                release.set()
            wait_for(lambda: d.tree.isVisible(), "populated initial interface")
        self.assertFalse(d.initial_status.isVisible())
        self.assertTrue(d.filter_box.isVisible())
        self.assertFalse(d.scope_sidebar.isVisible())
        self.assertTrue(d.add_filter_button.isVisible())
        self.assertTrue(d.detail.isVisible())
        self.assertTrue(d.footer_text.isVisible())
        self.assertTrue(d.warnings_btn.isVisible())
        self.assertEqual(d.grouping.currentText(), "Mod")
        self.assertNotIn("Wheeler", self.binds(d))
        self.assertEqual(d.pills["binds"].text(), f"{len(d.result.binds)} binds")
        self.assertTrue(all(s.isEnabled() for s in d.findChildren(QShortcut)))

        wait_for(d.rescan_btn.isEnabled, "initial worker exit")
        d.filter_box.setText("key:g")
        d.set_sidebar_collapsed(True)
        entered.clear()
        release.clear()
        with unittest.mock.patch.object(dialog_module, "scan", slow_scan):
            try:
                click(d.rescan_btn)
                wait_for(entered.is_set, "subsequent scan worker")
                self.assertFalse(d.initial_status.isVisible())
                self.assertTrue(d.filter_box.isVisible())
                self.assertTrue(d.message.isVisible())
                self.assertEqual(d.message.text(), "Scanning…")
            finally:
                release.set()
            wait_for(d.rescan_btn.isEnabled, "subsequent worker exit")
        self.assertEqual(d.filter_box.text(), "key:g")
        self.assertTrue(d.sidebar_collapsed)
        self.assertNotIn("Wheeler", self.binds(d))

    def test_initial_dialog_can_close_before_capture_starts(self):
        source = unittest.mock.Mock(return_value=DirVfs(GOLDEN))
        d = KeybindDialog(source, "Test profile")
        self.addCleanup(d.deleteLater)
        d.show()
        QTest.keyClick(d, Qt.Key.Key_Escape)
        self.assertFalse(d.isVisible())
        self.app.processEvents()
        source.assert_not_called()

    def test_initial_empty_scan_reveals_normal_empty_state(self):
        from keybind_manager.model import ScanResult
        from keybind_manager.ui import native_host as dialog_module

        d = KeybindDialog(lambda: DirVfs(GOLDEN), "Test profile")
        self.addCleanup(d.deleteLater)
        self.addCleanup(d.reject)
        d.show()
        with unittest.mock.patch.object(dialog_module, "scan", return_value=ScanResult([], [], {})):
            wait_for(lambda: d.filter_box.isVisible(), "empty initial interface")
        self.assertFalse(d.initial_status.isVisible())
        self.assertTrue(d.message.isVisible())
        self.assertEqual(d.message.text(), "No keybinds found in this profile.")
        self.assertEqual(d.pills["binds"].text(), "0 binds")

    def test_initial_failure_can_retry_capture_or_worker(self):
        from keybind_manager.ui import native_host as dialog_module

        for capture_fails in (True, False):
            with self.subTest(capture_fails=capture_fails):
                source = unittest.mock.Mock(return_value=DirVfs(GOLDEN))
                if capture_fails:
                    source.side_effect = [RuntimeError("capture error"), DirVfs(GOLDEN)]
                d = KeybindDialog(source, "Test profile")
                self.addCleanup(d.deleteLater)
                self.addCleanup(d.reject)
                d.show()
                failure = "capture error" if capture_fails else "worker error"
                with unittest.mock.patch.object(
                    dialog_module,
                    "scan",
                    side_effect=RuntimeError(failure) if not capture_fails else scan,
                ):
                    wait_for(lambda: d.retry_btn.isVisible() and d.retry_btn.isEnabled(), "retry")
                    self.assert_initial_scan_page(d)
                    self.assertIn(failure, d.initial_status.text())
                    self.assertFalse(d.initial_progress.isVisible())
                click(d.retry_btn)
                wait_for(lambda: d.tree.isVisible(), "successful retry")
                self.assertFalse(d.initial_status.isVisible())
                self.assertTrue(d.filter_box.isVisible())
                d.reject()

    def test_viewer_search_enter_opens_choices_without_saving(self):
        from pathlib import Path
        from tempfile import TemporaryDirectory

        from keybind_manager.ui.viewer_key import ViewerKeyDialog

        for key in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            with self.subTest(key=key), TemporaryDirectory() as root:
                path = Path(root) / "Magelight.json"
                d = self.open(viewer_settings=(path, None))
                d.viewer_button.trigger()
                picker = d.findChild(ViewerKeyDialog)
                picker.search.setFocus()
                picker.search.setText("F10")
                self.assertTrue(picker.save_button.isEnabled())
                QTest.keyClick(picker.search, key)
                self.assertFalse(path.exists())
                self.assertTrue(picker.isVisible())
                self.assertTrue(picker.combo.view().isVisible())
                picker.combo.hidePopup()
                picker.reject()

    def test_release_categories(self):
        d = self.shown(self.open())
        counts = {key: pill.text() for key, pill in d.pills.items()}
        categories = {"conflicts": 9, "overlaps": 1, "modifier": 1, "unbound": 1, "unpaired": 1}
        button = d.pills["conflicts"]
        button.setFocus()
        for key, count in categories.items():
            with self.subTest(category=key):
                button = d.pills[key]
                self.assertTrue(button.hasFocus(), key)
                QTest.keyClick(button, Qt.Key.Key_Space)
                self.assertEqual([k for k in categories if d.pills[k].isChecked()], [key])
                self.assertEqual(len(self.binds(d)), count)
                self.assertEqual(d.selection_text.text(), f"Showing {count} of 19")
                self.assertEqual({k: p.text() for k, p in d.pills.items()}, counts)
                if key == "modifier":
                    self.assertEqual(self._current_key(d), "LAlt")
                if key == "unbound":
                    self.assertEqual(self.binds(d), ["SmoothCam"])
                if key == "unpaired":
                    self.assertEqual(self.binds(d), ["Dual Wield Parrying"])
                QTest.keyClick(button, Qt.Key.Key_Space)
                self.assertEqual(len(self.binds(d)), 19)
                if key != "unpaired":
                    QTest.keyClick(button, Qt.Key.Key_Tab)
        QTest.keyClick(button, Qt.Key.Key_Tab, Qt.KeyboardModifier.ShiftModifier)
        self.assertTrue(d.pills["unbound"].hasFocus())
        self.toggle_context_visibility(d, self.GAMEPLAY)
        click(d.pills["unbound"])
        self.assertEqual(d.pills["unbound"].text(), "0 unbound")
        self.assertIs(d.stack.currentWidget(), d.message)
        self.assertEqual(d.message.text(), "No binds match this filter.")

    def _current_key(self, dialog):
        (row,) = dialog.model.rows.values()
        return " + ".join([*row.modifiers, row.key])

    def test_release_home_filters(self):
        from .helpers import TempTree

        files = {
            "mods/Map/Interface/Controls/PC/controlmap.txt": "Jump\t0x39\t0xff\t0xff\t1\t0\t0\t0x8\n",
            "gameroot/enblocal.ini": "[INPUT]\nKeyCombination=16\nKeyFPSLimit=36\n",
            "gameroot/ReShade.ini": "[INPUT]\nKeyOverlay=36,0,0,0\n",
        }
        with TempTree(files) as root:
            d = self.shown(self.open(root=root))
            QTest.keyClicks(d.filter_box, "key:Home")
            wait_for(lambda: len(self.binds(d)) == 2, "bare and modified Home")
            self.assertCountEqual(self.binds(d), ["ENB", "ReShade"])
            click(d.pills["overlaps"])
            self.assertEqual(self.binds(d), ["ENB"])
            self.assertEqual(self._current_key(d), "LShift + Home")
            click_device(d, "Keyboard")
            open_filters(d, "Keys")
            popup = d.keys_popup
            QTest.keyClicks(popup.key_search, "Home")
            tree = popup.key_tree
            (home,) = tree.findItems(
                "Home ", Qt.MatchFlag.MatchStartsWith | Qt.MatchFlag.MatchRecursive
            )
            tree.setCurrentItem(home)
            QTest.keyClick(tree, Qt.Key.Key_Space)
            click(popup.modifier_buttons["Shift"])
            QTest.keyClick(d.filter_panel, Qt.Key.Key_Escape)
            d.filter_box.selectAll()
            QTest.keyClicks(d.filter_box, "mod:ENB")
            wait_for(lambda: not d._filter_timer.isActive(), "mod search")
            click_device(d, "Mouse")
            self.assertIs(d.stack.currentWidget(), d.message)
            click_device(d, "Keyboard")
            self.assertEqual(self.binds(d), ["ENB"])
            previous = d.result
            click(d.rescan_btn)
            wait_for(lambda: d.result is not previous, "Home overlap rescan")
            for active in (True, False):
                self.assertEqual(d.pills["overlaps"].isChecked(), active)
                self.assertEqual(d.filter_box.text(), "mod:ENB")
                self.assertEqual(d.devices, {"Keyboard"})
                self.assertEqual(d.key_filter, {"Home"})
                self.assertEqual(d.modifiers, {"shift"})
                self.assertEqual(self.binds(d), ["ENB"])
                if active:
                    click(d.pills["overlaps"])

    def toggle_owner(self, d, mod, context="Gameplay", keyboard=False):
        """Toggle a mod across contexts through Visibility."""
        if keyboard:
            self.open_visibility(d, 1)
            (item,) = d.mods.findItems(mod, Qt.MatchFlag.MatchExactly)
            d.mods.setCurrentItem(item)
            QTest.keyClick(d.mods, Qt.Key.Key_Space)
            click(d.visibility_dialog.done_button)
        else:
            self.click_mod(d, mod)

    def test_release_mod_labels_clear_checkboxes(self):
        """Check the painted gap, since Qt 6.7 can report a correct text rect but overlap it."""
        from keybind_manager.ui import theme

        self.addCleanup(self.app.setStyleSheet, self.app.styleSheet())
        long_name = "A Long Mod Name With Multiple Words " * 3
        for host in ("", "QListView::indicator { left: 10px; }"):
            # A host offset reproduces the overlap even on newer Qt versions.
            self.app.setStyleSheet(host)
            d = self.shown(self.open())
            self.open_visibility(d, 1)
            mods = d.mods
            mods.set_mods({"ENB", long_name}, {long_name})
            for width in (view.SIDEBAR_MIN, 290):
                mods.setFixedWidth(width)
                self.app.processEvents()
                self.assertEqual(mods.width(), width)
                for row in range(mods.count()):
                    item = mods.item(row)
                    with self.subTest(host=host, width=width, name=item.text()):
                        option = QStyleOptionViewItem()
                        option.initFrom(mods)
                        option.features |= QStyleOptionViewItem.ViewItemFeature.HasCheckIndicator
                        option.checkState = item.checkState()
                        option.rect = mods.visualItemRect(item)
                        check = mods.style().subElementRect(
                            QStyle.SubElement.SE_ItemViewItemCheckIndicator, option, mods
                        )
                        self.assertTrue(check.isValid() and option.rect.contains(check))
                        image = mods.viewport().grab(option.rect).toImage()
                        scale = image.devicePixelRatio()
                        start = round((check.right() + 1 - option.rect.left()) * scale)
                        ink = [
                            x
                            for x in range(start, image.width())
                            if any(
                                image.pixelColor(x, y).lightness() > 110
                                for y in range(image.height() // 4, 3 * image.height() // 4)
                            )
                        ]
                        self.assertTrue(ink, "Missing mod label")
                        self.assertGreaterEqual(
                            ink[0] - start,
                            round(theme.SP_XS * scale),
                            "Mod label touches the checkbox",
                        )
                        if item.text() == long_name:
                            self.assertEqual(mods.textElideMode(), Qt.TextElideMode.ElideRight)
                            self.assertLess(ink[-1], image.width() - theme.SP_XS * scale)
                            self.assertIn(long_name, item.toolTip())
            click(d.visibility_dialog.done_button)
            d.reject()

    def test_release_two_owners(self):
        store = MemoryStore()
        d = self.shown(self.open(store))
        before = [p.text() for p in d.pills.values()]
        owner = "Dynamic Animation Casting"
        pair = [owner, "Better Control Map"]
        QTest.keyClicks(d.filter_box, "key:f modifier:none")
        wait_for(lambda: len(self.binds(d)) == 2, "bare F pair")
        click(d.pills["conflicts"])
        self.assertCountEqual(self.binds(d), pair)
        self.toggle_owner(d, owner)
        self.assertEqual(self.binds(d), [])
        self.assertEqual(d.pills["conflicts"].text(), "3 conflicts · 7 binds")
        self.assertEqual(d.sidebar.rows[0].conflicts, 7)
        click(d.pills["conflicts"])
        self.assertEqual(self.binds(d), ["Better Control Map"])
        self.assertEqual(d.pills["binds"].text(), "18 binds")
        self.assertNotIn(owner, [r.mod for r in d.sidebar.rows])
        self.assertEqual(d.selection_text.toolTip(), owner)
        click(d.conflicts_only)
        self.assertEqual(self.binds(d), [])
        click(d.conflicts_only)
        click(d.pills["conflicts"])
        previous = d.result
        click(d.rescan_btn)
        wait_for(lambda: d.result is not previous, "excluded owner rescan")
        self.assertTrue(d.pills["conflicts"].isChecked())
        self.assertEqual(self.binds(d), [])
        self.assertEqual(d.selection_text.toolTip(), owner)
        d.accept()
        again = self.shown(self.open(store))
        self.assertFalse(again.pills["conflicts"].isChecked())
        self.assertEqual(again.selection_text.toolTip(), owner)
        self.assertEqual(again.sidebar.rows[0].conflicts, 7)
        self.toggle_owner(again, owner, keyboard=True)
        self.assertEqual([p.text() for p in again.pills.values()], before)
        self.assertEqual(again.selection_text.toolTip(), "")
        self.assertEqual(store.data["excluded_mods"], "")

    def test_release_three_owners(self):
        d = self.shown(self.open())
        QTest.keyClicks(d.filter_box, 'key:"Mouse 4"')
        wait_for(lambda: len(self.binds(d)) == 3, "three Mouse 4 owners")
        click(d.pills["conflicts"])
        first, second = "Wheeler", "SmoothCam"
        owners = [first, second, "Better Third Person Selection"]
        self.assertCountEqual(self.binds(d), owners)
        for mod, expected in (
            (first, owners[1:]),
            (second, []),
            (second, owners[1:]),
            (first, owners),
        ):
            self.toggle_owner(d, mod)
            self.assertCountEqual(self.binds(d), expected)

    def test_release_global_pairs(self):
        from pathlib import Path
        from tempfile import TemporaryDirectory

        from PyQt6.QtWidgets import QDialogButtonBox

        from keybind_manager.ui.viewer_key import ViewerKeyDialog

        from .helpers import bind

        with TemporaryDirectory() as root:
            path = Path(root) / "Magelight.json"
            original = b'{"hotkeys":{"KeybindManager/viewer":68}}'
            path.write_bytes(original)
            d = self.shown(self.open(viewer_settings=(path, None)))
            binds = [
                bind(1, 87, mod="ENB", context="Global", action="Wireframe"),
                bind(2, 87, mod="Compare"),
                bind(3, 87, mod="Debug", context="Debug overlay"),
                bind(4, 87, mod="Pick", context="Lockpicking"),
            ]
            d._scanned(dataclasses.replace(d._full, binds=binds))
            hidden = ("Lockpicking", None)
            self.toggle_context_visibility(d, hidden)
            click_device(d, "Keyboard")
            QTest.keyClicks(d.filter_box, "key:F11 modifier:none")
            wait_for(lambda: not d._filter_timer.isActive(), "F11 query")
            click(d.pills["conflicts"])

            def verify(count, owners):
                self.assertCountEqual(self.binds(d), owners)
                self.assertEqual(
                    d.pills["conflicts"].text(), f"{count} conflicts · {len(owners)} binds"
                )
                self.assertEqual(d.sidebar.rows[0].conflicts, len(owners))
                self.assertEqual(d._hidden, {"Lockpicking"})

            verify(2, ["ENB", "Compare", "Debug"])
            self.toggle_owner(d, "Compare")
            verify(1, ["ENB", "Debug"])
            self.toggle_owner(d, "ENB", "Global")
            verify(0, [])
            d.viewer_button.trigger()
            picker = d.findChild(ViewerKeyDialog)
            QTest.keyClicks(picker.search, "F11")
            picker.combo.setCurrentIndex(picker.combo.findData(87))
            for label in ("ENB", "Wireframe", "Pick", "Compare", "Debug"):
                self.assertIn(label, picker.details.toPlainText())
            box = picker.findChild(QDialogButtonBox)
            click(box.button(QDialogButtonBox.StandardButton.Cancel))
            self.assertFalse(picker.isVisible())
            self.assertEqual(path.read_bytes(), original)
            self.toggle_owner(d, "ENB", "Global")
            self.toggle_owner(d, "Compare")
            verify(2, ["ENB", "Compare", "Debug"])
            self.toggle_context_visibility(d, hidden)
            click(d.pills["conflicts"])
            click_device(d, "All")
            d.filter_box.clear()
            wait_for(lambda: not d._filter_timer.isActive(), "clear F11 query")
            self.assertEqual(d._hidden, set())
            self.assertEqual(d.pills["conflicts"].text(), "3 conflicts · 4 binds")
            self.assertCountEqual(self.binds(d), ["ENB", "Compare", "Debug", "Pick"])

    def test_release_assumed_overlap(self):
        from keybind_manager.model import SetIn, Severity

        from .helpers import TempTree
        from .test_plugin_defaults import BASE, plugin
        from .test_save_keys import save_bytes

        files = {
            BASE: plugin(),
            "sample.ess": save_bytes(24),
            "mods/Map/Interface/Controls/PC/controlmap.txt": "Jump\t0x39\t0xff\t0xff\t1\t0\t0\t0x8\n",
            "mods/OAR/SKSE/Plugins/OpenAnimationReplacer.ini": "[UI]\nbEnableUI = true\nuToggleUIKey = 24\nuToggleUIKeyShift = 1\n"
            "uToggleUIKeyCtrl = 0\nuToggleUIKeyAlt = 0\n",
        }
        with TempTree(files) as root:
            d = self.shown(
                self.open(
                    root=root,
                    load_order=("OBody.esp",),
                    saves=lambda: [os.path.join(root, "sample.ess")],
                )
            )
            owner = "OBody Next Generation"
            before = [p.text() for p in d.pills.values()]
            QTest.keyClicks(d.filter_box, "key:o")
            wait_for(lambda: len(self.binds(d)) == 2, "O and Shift+O")
            click(d.assume_defaults)
            self.assertEqual([p.text() for p in d.pills.values()], before)
            self.assertIn("(1)", d.assume_defaults.text())
            click(d.pills["overlaps"])
            self.assertEqual(self.binds(d), [])
            click(d.pills["overlaps"])
            click(d.conflicts_only)
            self.assertCountEqual(self.binds(d), [owner, "OAR"])
            self.toggle_owner(d, owner)
            self.assertEqual(self.binds(d), [])
            self.assertIn("(0)", d.assume_defaults.text())
            self.toggle_owner(d, owner)
            self.assertCountEqual(self.binds(d), [owner, "OAR"])
            click(d.conflicts_only)
            old = d.result
            self.choose_save(d, os.path.join(root, "sample.ess"))
            wait_for(lambda: d.result is not old and d.save_button.isEnabled(), "saved O")
            (row,) = [b for b in d.result.binds if b.mod == owner]
            self.assertEqual(row.source.set_in, SetIn.SAVE)
            self.assertEqual(row.source.vfs_path, "sample.ess")
            self.assertEqual([f.severity for f in d.result.by_bind[row.id]], [Severity.OVERLAP])
            self.assertIn("(0)", d.assume_defaults.text())
            click(d.pills["overlaps"])
            self.assertEqual(self.binds(d), ["OAR"])
            self.assertEqual(self._current_key(d), "LShift + O")
            click(d.pills["overlaps"])
            old = d.result
            self.choose_save(d, "")
            wait_for(lambda: d.result is not old, "return to plugin defaults")
            self.assertFalse(d.selected_save)
            self.assertIn("(1)", d.assume_defaults.text())
            self.assertEqual([p.text() for p in d.pills.values()], before)

    def test_release_start_and_restore(self):
        from tools.package_plugin import plugin_version

        initial = {
            "excluded_mods": "Wheeler",
            "hidden_contexts": "Menu Mode",
            "group_by": "Mod",
            "device": "Keyboard",
            "key_filter": ["G"],
            "modifiers": "shift",
            "assume_defaults": "1",
        }
        store = MemoryStore(initial)
        d = self.shown(self.open(store, version=plugin_version()))
        self.assertIn(plugin_version(), d.windowTitle())
        self.assertIn("Test profile", d.profile_label.text())
        self.assertTrue(d.rescan_btn.isEnabled())
        self.assertFalse(d.result.warnings)
        self.assertFalse(d.warnings_btn.isVisible())

        def snapshot(dialog):
            return (
                dialog.devices,
                dialog.grouping.currentText(),
                dialog.key_filter,
                dialog.key_groups,
                dialog.modifiers,
                dialog.assume_defaults.isChecked(),
                dialog.selected_save,
                dialog.selection_text.toolTip(),
                frozenset(dialog._hidden),
                dialog.filter_box.text(),
                dialog.conflicts_only.isChecked(),
                dialog.sidebar.selection,
            )

        start = snapshot(d)
        self.assertEqual(
            start,
            (
                {"Keyboard"},
                "Mod",
                {"G"},
                set(),
                {"shift"},
                True,
                "",
                "Wheeler",
                {"Menu Mode"},
                "",
                False,
                view.EMPTY_SELECTION,
            ),
        )
        self.toggle_owner(d, "Wheeler")
        self.toggle_context_visibility(d, self.MENU)
        click(d.assume_defaults)
        click_device(d, "All")
        d.grouping.setCurrentText("Key")
        open_filters(d, "Keys")
        click(d.keys_popup.clear_button)
        d.filter_panel.close()
        self.assertEqual(len(self.binds(d)), 19)
        self.assertEqual(d.pills["conflicts"].text(), "4 conflicts · 9 binds")
        click(d.conflicts_only)
        QTest.keyClicks(d.filter_box, "mod:Wheeler")
        wait_for(lambda: self.binds(d) == ["Wheeler"], "filtered Wheeler")
        d.filter_box.clear()
        click(d.conflicts_only)
        self.toggle_owner(d, "Wheeler")
        self.toggle_context_visibility(d, self.MENU)
        click(d.assume_defaults)
        click_device(d, "Keyboard")
        d.grouping.setCurrentText("Mod")
        d.set_key_filter(["G"])
        d.set_modifiers(["shift"])
        self.assertEqual(snapshot(d), start)
        d.accept()
        self.assertEqual({key: store.data[key] for key in initial}, initial)
        again = self.shown(self.open(store))
        self.assertEqual(snapshot(again), start)

    def test_release_rendered_key_cells(self):
        """Check ink inside the real viewport at both supported test widths."""
        from PyQt6.QtGui import QFontMetrics

        from keybind_manager.ui import theme
        from keybind_manager.ui.bind_model import COL_KEY
        from keybind_manager.ui.paint import paint_chord

        from .helpers import bind

        self.addCleanup(self.app.setStyleSheet, self.app.styleSheet())
        self.app.setStyleSheet("QPushButton:checked { margin: 4px; }")
        d = self.shown(self.open())
        binds = [bind(1, 87, (29, 42)), bind(2, 183, (29,)), bind(3, 29, mod="Bare Ctrl")]
        d._scanned(dataclasses.replace(d._full, binds=binds))
        metrics = QFontMetrics(theme.font(theme.BODY, theme.FS_XS))
        layouts = ((1280, False), (1280, True), (1800, False))
        for grouping, (width, collapsed) in [
            (g, layout) for g in ("Mod", "None") for layout in layouts
        ]:
            d.grouping.setCurrentText(grouping)
            d.resize(width, 860)
            d.set_sidebar_collapsed(collapsed)
            self.app.processEvents()
            for number, row in d.model.rows.items():
                with self.subTest(grouping=grouping, width=width, collapsed=collapsed, key=row.key):
                    index = d._find_row(number).siblingAtColumn(COL_KEY)
                    rect = d.tree.visualRect(index)
                    viewport = d.tree.viewport()
                    self.assertTrue(viewport.rect().contains(rect))
                    image = viewport.grab(rect).toImage()
                    scale = image.devicePixelRatio()

                    def has_text(left, top, right, bottom):
                        return any(
                            image.pixelColor(x, y).lightness() > 105
                            for x in range(round(left * scale), round(right * scale))
                            for y in range(round(top * scale), round(bottom * scale))
                        )

                    end = paint_chord(
                        None,
                        theme.SP_S,
                        0,
                        row.modifiers,
                        row.key,
                        big=False,
                        key_fg=theme.color("bone"),
                        key_border=theme.color("line_hi"),
                    )
                    needed = max(
                        end + 6 + metrics.horizontalAdvance(row.code),
                        theme.SP_L + metrics.horizontalAdvance(row.note),
                    )
                    self.assertGreaterEqual(rect.width(), needed, row.key)
                    self.assertTrue(has_text(end - 20, 8, end, 28), "missing main key")
                    self.assertTrue(has_text(end + 6, 8, rect.width(), 28), "code")
                    if number == 3:
                        self.assertTrue(row.note)
                        self.assertTrue(
                            has_text(theme.SP_S, 32, rect.width(), 48), "modifier warning"
                        )

    def test_release_owner_across_contexts(self):
        """Legacy exclusions cover both contexts but never affect export."""
        from keybind_manager import viewer

        owner = "Better Control Map"
        store = MemoryStore({"excluded_mods": owner})
        d = self.shown(self.open(store))
        self.assertNotIn(owner, self.binds(d))
        self.assertNotIn(owner, [row.mod for row in d.sidebar.rows])
        self.assertEqual(d.selection_text.toolTip(), owner)
        exported = viewer.export_data(
            DirVfs(GOLDEN),
            "Test profile",
            store.get("context_overrides"),
            store.get("hidden_contexts"),
        )
        self.assertIn(owner, {row["mod"] for row in exported["binds"]})
        self.toggle_owner(d, owner)
        self.assertEqual(self.binds(d).count(owner), 5)
        self.assertIn(self.MENU_MOD, [row.key for row in d.sidebar.rows])
        self.assertEqual(store.data["excluded_mods"], "")


@unittest.skipIf(QApplication is None, "PyQt6 not available")
class TestKeyFilterDialog(unittest.TestCase):
    """The filter-box query syntax, the Modifiers menu and the bare-key Key list (#23)."""

    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    open = TestDialog.open
    rows = TestDialog.rows

    def binds(self, dialog):
        """Actions of the bind rows shown, top to bottom."""
        action = {b.id: b.action for b in dialog.result.binds}
        out = []

        def walk(parent):
            for r in range(dialog.model.rowCount(parent)):
                idx = dialog.model.index(r, 0, parent)
                if idx.data(KIND_ROLE) == "bind":
                    out.append(action[idx.data(ID_ROLE)])
                walk(idx)

        walk(QModelIndex())
        return out

    def filtered(self, dialog, text):
        dialog.filter_box.setText(text)
        dialog._refresh()
        return self.binds(dialog)

    def test_ctrl_f_and_typing_update_results_through_the_filter_timer(self):
        d = self.open()
        d.show()
        d.activateWindow()
        d.tree.setFocus()
        wait_for(d.tree.hasFocus, "initial focus on the results")
        QTest.keyClick(d.tree, Qt.Key.Key_F, Qt.KeyboardModifier.ControlModifier)
        wait_for(d.filter_box.hasFocus, "Ctrl+F to focus the filter")
        QTest.keyClicks(d.filter_box, "key:g")
        matches = ["Target lock", "Toggle HUD", "Toggle UI"]
        wait_for(lambda: sorted(self.binds(d)) == matches, "the three G bindings")

        QTest.keyClicks(d.filter_box, " OR")
        wait_for(lambda: d.filter_box.property("queryError"), "incomplete query error")
        self.assertTrue(d.filter_box.toolTip())
        self.assertEqual(sorted(self.binds(d)), matches)
        QTest.keyClicks(d.filter_box, " action:sprint")
        wait_for(lambda: not d.filter_box.property("queryError"), "query correction")
        self.assertEqual(d.filter_box.toolTip(), "")
        self.assertCountEqual(self.binds(d), matches + ["Sprint"])

        QTest.keyClick(d.filter_box, Qt.Key.Key_A, Qt.KeyboardModifier.ControlModifier)
        QTest.keyClick(d.filter_box, Qt.Key.Key_Backspace)
        self.assertEqual(d.filter_box.text(), "")
        wait_for(lambda: len(self.binds(d)) == 19, "all bindings after clearing")

    def open_search_with_saves(self):
        d = self.open(saves=lambda: [])
        d.show()
        d.activateWindow()
        wait_for(d.save_button.isEnabled, "save browser control enabled")
        d.filter_box.setFocus()
        wait_for(d.filter_box.hasFocus, "search box focus")
        return d

    def test_search_enter_commits_removable_query_without_opening_save_browser(self):
        for key in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            with self.subTest(key=key):
                d = self.open_search_with_saves()
                try:
                    d.device.set_checked({"Keyboard"})
                    d._refresh()
                    before = self.binds(d)
                    result = d.result
                    QTest.keyClicks(d.filter_box, "key:g")
                    QTest.keyClick(d.filter_box, key)
                    self.assertIsNone(d._save_browser, "Enter opened the save browser")
                    self.assertCountEqual(self.binds(d), ["Target lock", "Toggle HUD", "Toggle UI"])
                    self.assertFalse(d._filter_timer.isActive())
                    active = chip(d, "query")
                    self.assertIsNotNone(active)
                    self.assertIn("key:g", active.text())
                    self.assertEqual(d.filter_box.text(), "key:g")

                    wait_for(active.isVisible, "committed query chip")
                    click(chip(d, "query", remove=True))
                    self.assertIsNone(chip(d, "query"))
                    self.assertEqual(d.filter_box.text(), "")
                    self.assertEqual(d.devices, {"Keyboard"})
                    self.assertIsNotNone(chip(d, "device"))
                    self.assertEqual(self.binds(d), before)
                    self.assertIs(d.result, result)
                    self.assertIsNone(d._save_browser)
                finally:
                    d.reject()

    def test_search_enter_keeps_invalid_query_feedback_and_last_valid_filter(self):
        for key in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            with self.subTest(key=key):
                d = self.open_search_with_saves()
                try:
                    QTest.keyClicks(d.filter_box, "key:g")
                    matches = ["Target lock", "Toggle HUD", "Toggle UI"]
                    wait_for(lambda: sorted(self.binds(d)) == matches, "valid query")
                    QTest.keyClicks(d.filter_box, " OR")
                    QTest.keyClick(d.filter_box, key)
                    self.assertIsNone(d._save_browser, "Enter opened the save browser")
                    self.assertEqual(d.filter_box.text(), "key:g OR")
                    self.assertTrue(d.filter_box.property("queryError"))
                    self.assertTrue(d.filter_box.toolTip())
                    self.assertFalse(d._filter_timer.isActive())
                    self.assertCountEqual(self.binds(d), matches)
                    self.assertEqual(chip(d, "query").text(), "Applied: key:g")
                finally:
                    d.reject()

    def test_mouse_selects_key_and_modifier_then_clears_both(self):
        d = self.open()
        d.show()
        popup = d.keys_popup
        self.addCleanup(d.filter_panel.close)
        open_filters(d, "Keys")
        wait_for(popup.isVisible, "Keys picker")
        QTest.keyClicks(popup.key_search, "g")
        tree = popup.key_tree
        item = self.keys_item(d, "key_tree", "G")
        tree.scrollToItem(item)
        # Ask the active style for the checkbox hit area, independent of DPI.
        option = QStyleOptionViewItem()
        option.initFrom(tree)
        option.rect = tree.visualItemRect(item)
        option.features |= QStyleOptionViewItem.ViewItemFeature.HasCheckIndicator
        indicator = tree.style().subElementRect(
            QStyle.SubElement.SE_ItemViewItemCheckIndicator, option, tree
        )
        self.assertTrue(indicator.isValid())
        self.assertTrue(tree.viewport().rect().contains(indicator.center()))
        QTest.mouseClick(tree.viewport(), Qt.MouseButton.LeftButton, pos=indicator.center())
        self.assertTrue(self.is_checked(d, "key_tree", "G"))
        self.assertCountEqual(self.binds(d), ["Target lock", "Toggle HUD", "Toggle UI"])
        click(popup.modifier_buttons["Shift"])
        self.assertEqual(self.binds(d), ["Toggle UI"])
        click(popup.clear_button)
        self.assertFalse(self.is_checked(d, "key_tree", "G"))
        self.assertFalse(popup.modifier_buttons["Shift"].isChecked())
        self.assertEqual(len(self.binds(d)), 19)

    def with_shift_ctrl_bind(self, dialog):
        """Rescan result where the Shift+G bind also needs Ctrl."""
        full = dialog._full
        src = next(b for b in full.binds if b.action == "Toggle UI")
        both = dataclasses.replace(
            src, chord=dataclasses.replace(src.chord, modifiers=frozenset({42, 29}))
        )
        binds = [both if b.id == src.id else b for b in full.binds]
        findings = conflicts.find(binds)
        dialog._scanned(
            dataclasses.replace(
                full, binds=binds, findings=findings, by_bind=conflicts.by_bind(findings)
            )
        )

    def entries(self, dialog, which):
        """Every item of a popup list; for key_tree, the key items under all groups."""
        if which == "modifier_buttons":
            return list(dialog.keys_popup.modifier_buttons.items())  # (name, button)
        widget = getattr(dialog.keys_popup, which)
        return [
            top.child(j)
            for i in range(widget.topLevelItemCount())
            for top in [widget.topLevelItem(i)]
            for j in range(top.childCount())
        ]

    def keys_item(self, dialog, which, label):
        """The popup's item for label; which is key_tree (a key) or modifier_buttons."""
        for item in self.entries(dialog, which):
            if self.role(item, which) == label:
                return item
        self.fail("no %r in %s: %r" % (label, which, self.labels(dialog, which)))

    @staticmethod
    def role(item, which):
        """The item's label; tree items take a column, list items do not."""
        if which == "key_tree":
            return item.data(0, Qt.ItemDataRole.UserRole)
        return item[0]

    @staticmethod
    def text_of(item, which):
        return item.text(0) if which == "key_tree" else item[1].text()

    @staticmethod
    def state_of(item, which):
        if which == "key_tree":
            return item.checkState(0)
        return Qt.CheckState.Checked if item[1].isChecked() else Qt.CheckState.Unchecked

    @staticmethod
    def set_state(item, which, state):
        if which == "key_tree":
            item.setCheckState(0, state)
        elif (state == Qt.CheckState.Checked) != item[1].isChecked():
            item[1].click()  # a real click toggles a checkable button

    def labels(self, dialog, which):
        return [self.role(i, which) for i in self.entries(dialog, which)]

    def counts(self, dialog, which):
        """{label: count} read from the item text, 'label   count'."""
        return {
            self.role(i, which): int(self.text_of(i, which).rsplit(None, 1)[1])
            for i in self.entries(dialog, which)
        }

    # ---- the key tree's group rows ----------------------------------------------------

    def tops(self, dialog):
        tree = dialog.keys_popup.key_tree
        return [tree.topLevelItem(i) for i in range(tree.topLevelItemCount())]

    def group_item(self, dialog, name):
        for top in self.tops(dialog):
            if top.data(0, Qt.ItemDataRole.UserRole) == name:
                return top
        self.fail(
            "no group %r in %r"
            % (name, [t.data(0, Qt.ItemDataRole.UserRole) for t in self.tops(dialog)])
        )

    def shown_groups(self, dialog):
        """Names of the group rows that are not hidden, in order."""
        return [t.data(0, Qt.ItemDataRole.UserRole) for t in self.tops(dialog) if not t.isHidden()]

    def group_counts(self, dialog):
        """{group: count} of the shown group rows, from the item text."""
        return {
            t.data(0, Qt.ItemDataRole.UserRole): int(t.text(0).rsplit(None, 1)[1])
            for t in self.tops(dialog)
            if not t.isHidden()
        }

    def set_group(self, dialog, name, on=True):
        state = Qt.CheckState.Checked if on else Qt.CheckState.Unchecked
        self.group_item(dialog, name).setCheckState(0, state)

    def group_state(self, dialog, name):
        return self.group_item(dialog, name).checkState(0)

    def set_checked(self, dialog, which, label, on=True):
        state = Qt.CheckState.Checked if on else Qt.CheckState.Unchecked
        self.set_state(self.keys_item(dialog, which, label), which, state)

    def is_checked(self, dialog, which, label):
        item = self.keys_item(dialog, which, label)
        return self.state_of(item, which) == Qt.CheckState.Checked

    def checked(self, dialog, name):
        return self.keys_item(dialog, "modifier_buttons", name)

    # ---- the header has no filter machinery -----------------------------------------

    def test_the_dialog_has_no_column_filter_machinery(self):
        d = self.open()
        for name in (
            "column_filter_menu",
            "set_column_filter",
            "open_column_filter",
            "clear_column_filters",
            "modifiers_button",
        ):
            self.assertFalse(hasattr(d, name), name)

    def test_the_table_header_is_a_plain_header(self):
        d = self.open()
        self.assertNotEqual(type(d.tree.header()).__name__, "FilterHeader")

    def test_clicking_a_header_section_still_sorts(self):
        d = self.open()
        d.grouping.setCurrentText("None")
        d._sort_clicked(2)
        mods = [t for _, t in self.rows(d)]
        self.assertEqual(mods, sorted(mods, key=str.casefold))

    # ---- the Keys button and popup ---------------------------------------------------

    def test_no_key_or_modifier_chip_when_nothing_is_checked(self):
        d = self.open()
        self.assertIsNone(chip(d, "keys"))
        self.assertIsNone(chip(d, "modifiers"))

    def test_the_popup_lists_bare_keys_with_counts_and_the_four_modifiers(self):
        d = self.open()
        keys = self.labels(d, "key_tree")
        self.assertTrue(keys)
        self.assertFalse([k for k in keys if " + " in k])
        self.assertEqual(len(keys), len(set(keys)))
        self.assertEqual(self.counts(d, "key_tree")["G"], 3)
        self.assertEqual(self.labels(d, "modifier_buttons"), list(view.MODIFIER_CHOICES))
        mods = self.counts(d, "modifier_buttons")
        self.assertEqual(mods["None"], 19 - 5)
        self.assertEqual(mods["Shift"], 1)
        self.assertEqual(mods["Alt"], 2)

    def test_every_popup_item_is_checkable_and_starts_unchecked(self):
        d = self.open()
        for which in ("key_tree", "modifier_buttons"):
            items = self.entries(d, which)
            self.assertGreater(len(items), 0)
            if which == "key_tree":
                items = items + self.tops(d)
            for item in items:
                if which == "key_tree":
                    self.assertTrue(item.flags() & Qt.ItemFlag.ItemIsUserCheckable)
                else:
                    self.assertTrue(item[1].isCheckable())
                self.assertEqual(self.state_of(item, which), Qt.CheckState.Unchecked)

    def test_the_button_opens_the_popup_and_it_stays_open_while_boxes_are_checked(self):
        d = self.open()
        d.resize(1400, 800)
        d.show()
        self.app.processEvents()
        self.addCleanup(d.filter_panel.close)
        self.assertFalse(d.keys_popup.isVisible())
        open_filters(d, "Keys")
        self.app.processEvents()
        self.assertTrue(d.keys_popup.isVisible())
        self.set_checked(d, "key_tree", "G")
        self.app.processEvents()
        self.assertTrue(d.keys_popup.isVisible())
        self.set_checked(d, "modifier_buttons", "Shift")
        self.app.processEvents()
        self.assertTrue(d.keys_popup.isVisible())

    def test_the_popup_has_a_key_search_box_and_a_clear_button(self):
        d = self.open()
        self.assertTrue(hasattr(d.keys_popup, "key_search"))
        self.assertTrue(hasattr(d.keys_popup, "clear_button"))

    def test_the_modifier_list_and_its_search_box_are_gone(self):
        d = self.open()
        self.assertFalse(hasattr(d.keys_popup, "modifier_list"))
        self.assertFalse(hasattr(d.keys_popup, "modifier_search"))

    def test_the_modifiers_are_a_row_of_checkable_buttons_in_choice_order(self):
        from PyQt6.QtWidgets import QPushButton

        d = self.open()
        buttons = d.keys_popup.modifier_buttons
        self.assertEqual(list(buttons), ["Shift", "Ctrl", "Alt", "None"])
        self.assertEqual(list(buttons), list(view.MODIFIER_CHOICES))
        for button in buttons.values():
            self.assertIsInstance(button, QPushButton)
            self.assertTrue(button.isCheckable())
            self.assertFalse(button.isChecked())

    def test_each_modifier_button_reads_name_and_count(self):
        d = self.open()
        want = {"Shift": 1, "Ctrl": None, "Alt": 2, "None": 19 - 5}
        for name, button in d.keys_popup.modifier_buttons.items():
            parts = button.text().split()
            self.assertEqual(parts[0], name)
            self.assertEqual(len(parts), 2, button.text())
            self.assertTrue(parts[1].isdigit(), button.text())
            if want[name] is not None:
                self.assertEqual(int(parts[1]), want[name])

    def test_the_keys_tree_spans_the_full_popup_width(self):
        d = self.open()
        d.resize(1400, 800)
        d.show()
        self.app.processEvents()
        self.addCleanup(d.filter_panel.close)
        open_filters(d, "Keys")
        self.app.processEvents()
        popup = d.keys_popup
        self.assertTrue(popup.isVisible())
        self.assertGreaterEqual(popup.key_tree.width(), 0.9 * popup.width())
        for button in popup.modifier_buttons.values():
            self.assertTrue(button.isVisible())
            self.assertGreaterEqual(
                button.mapTo(popup, button.rect().topLeft()).y(), popup.key_tree.geometry().bottom()
            )

    def test_clicking_a_modifier_button_filters_the_table_and_keeps_the_popup_open(self):
        d = self.open()
        d.resize(1400, 800)
        d.show()
        self.app.processEvents()
        self.addCleanup(d.filter_panel.close)
        open_filters(d, "Keys")
        self.app.processEvents()
        d.keys_popup.modifier_buttons["Alt"].click()
        self.app.processEvents()
        self.assertTrue(d.keys_popup.isVisible())
        self.assertTrue(d.keys_popup.modifier_buttons["Alt"].isChecked())
        self.assertEqual(d.modifiers, frozenset({"alt"}))
        self.assertEqual(sorted(self.binds(d)), ["Open UI", "Toggle on-screen display"])
        d.keys_popup.modifier_buttons["Alt"].click()
        self.assertEqual(d.modifiers, frozenset())
        self.assertFalse(d.keys_popup.modifier_buttons["Alt"].isChecked())

    def test_a_zero_count_modifier_button_stays_enabled_and_clickable(self):
        d = self.open()
        d.set_key_filter(["G"])
        ctrl = d.keys_popup.modifier_buttons["Ctrl"]
        self.assertEqual(int(ctrl.text().rsplit(None, 1)[1]), 0)
        self.assertTrue(ctrl.isEnabled())
        ctrl.click()
        self.assertEqual(d.modifiers, frozenset({"ctrl"}))
        self.assertTrue(ctrl.isChecked())

    def test_a_stale_checked_modifier_is_shown_checked_after_a_rescan(self):
        store = MemoryStore({"modifiers": ["shift", "ctrl"]})
        d = self.open(store)
        self.with_shift_ctrl_bind(d)
        d.set_key_filter(["Gone Key"])  # nothing matches: counts drop to zero
        for name in ("Shift", "Ctrl"):
            button = d.keys_popup.modifier_buttons[name]
            self.assertTrue(button.isChecked(), name)
            self.assertEqual(int(button.text().rsplit(None, 1)[1]), 0, name)
        d.rescan()
        d._worker.wait()
        self.app.processEvents()
        self.assertEqual(d.modifiers, frozenset({"shift", "ctrl"}))
        self.assertTrue(d.keys_popup.modifier_buttons["Shift"].isChecked())
        self.assertTrue(d.keys_popup.modifier_buttons["Ctrl"].isChecked())

    def test_the_keys_pane_is_a_tree_not_a_flat_list(self):
        from PyQt6.QtWidgets import QTreeWidget

        d = self.open()
        self.assertIsInstance(d.keys_popup.key_tree, QTreeWidget)
        self.assertFalse(hasattr(d.keys_popup, "key_list"))
        for top in self.tops(d):
            self.assertGreater(top.childCount(), 0)  # no childless group rows

    # ---- applying the checks -----------------------------------------------------

    def test_checking_a_key_filters_the_table_at_once(self):
        d = self.open()
        d.grouping.setCurrentText("None")
        self.set_checked(d, "key_tree", "G")
        self.assertEqual(d.key_filter, frozenset({"G"}))
        self.assertEqual(len(self.binds(d)), 3)
        self.assertIn("Toggle UI", self.binds(d))  # Shift + G: any modifiers
        self.set_checked(d, "key_tree", "G", False)
        self.assertEqual(d.key_filter, frozenset())
        self.assertEqual(len(self.binds(d)), 19)

    def test_checked_keys_are_an_or(self):
        d = self.open()
        d.grouping.setCurrentText("None")
        other = next(k for k, n in self.counts(d, "key_tree").items() if k != "G" and n)
        want = 3 + self.counts(d, "key_tree")[other]
        self.set_checked(d, "key_tree", "G")
        self.set_checked(d, "key_tree", other)
        self.assertEqual(d.key_filter, frozenset({"G", other}))
        self.assertEqual(len(self.binds(d)), want)

    def test_set_key_filter_checks_the_boxes_filters_and_labels_the_chip(self):
        d = self.open()
        d.grouping.setCurrentText("None")
        d.set_key_filter(["G"])
        self.assertEqual(d.key_filter, frozenset({"G"}))
        self.assertIsInstance(d.key_filter, frozenset)
        self.assertTrue(self.is_checked(d, "key_tree", "G"))
        self.assertEqual(len(self.binds(d)), 3)
        self.assertTrue(chip(d, "keys").text().startswith("Keys"))
        self.assertIn("G", chip(d, "keys").text())
        d.set_key_filter([])
        self.assertIsNone(chip(d, "keys"))
        self.assertEqual(len(self.binds(d)), 19)

    def test_set_modifiers_filters_the_table_and_labels_the_chip(self):
        d = self.open()
        d.grouping.setCurrentText("None")
        d.set_modifiers(["shift"])
        self.assertEqual(d.modifiers, frozenset({"shift"}))
        self.assertEqual(self.binds(d), ["Toggle UI"])
        self.assertIn("Shift", chip(d, "modifiers").text())
        self.assertTrue(self.is_checked(d, "modifier_buttons", "Shift"))
        d.set_modifiers([])
        self.assertEqual(len(self.binds(d)), 19)
        self.assertIsNone(chip(d, "modifiers"))

    def test_keys_and_modifiers_have_independent_removable_chips(self):
        d = self.open()
        d.show()
        d.set_key_filter(["G"])
        d.set_modifiers(["shift"])
        self.assertIn("G", chip(d, "keys").text())
        self.assertIn("Shift", chip(d, "modifiers").text())
        wait_for(
            lambda: (
                chip(d, "keys", remove=True).isVisible()
                and not chip(d, "keys", remove=True).size().isEmpty()
            ),
            "clickable key chip",
        )
        click(chip(d, "keys", remove=True))
        self.assertIsNone(chip(d, "keys"))
        self.assertEqual(d.modifiers, {"shift"})
        self.assertEqual(self.binds(d), ["Toggle UI"])
        wait_for(
            lambda: (
                chip(d, "modifiers", remove=True).isVisible()
                and not chip(d, "modifiers", remove=True).size().isEmpty()
            ),
            "clickable modifier chip",
        )
        click(chip(d, "modifiers", remove=True))
        self.assertEqual(len(self.binds(d)), 19)

    def test_checking_a_modifier_in_the_popup_filters_the_table(self):
        d = self.open()
        self.set_checked(d, "modifier_buttons", "Alt")
        self.assertEqual(d.modifiers, frozenset({"alt"}))
        self.assertEqual(sorted(self.binds(d)), ["Open UI", "Toggle on-screen display"])

    def test_several_checked_modifiers_require_all_of_them(self):
        d = self.open()
        self.with_shift_ctrl_bind(d)
        d.set_modifiers({"shift", "ctrl"})
        self.assertEqual(self.binds(d), ["Toggle UI"])
        self.assertIn("Shift", chip(d, "modifiers").text())
        self.assertIn("Ctrl", chip(d, "modifiers").text())
        d.set_modifiers({"shift"})
        self.assertEqual(self.binds(d), ["Toggle UI"])
        d.set_modifiers({"ctrl"})
        self.assertEqual(sorted(self.binds(d)), ["Parry", "Toggle UI", "Toggle head tracking"])

    def test_none_selects_binds_without_modifiers(self):
        d = self.open()
        d.set_modifiers(["none"])
        shown = self.binds(d)
        self.assertEqual(len(shown), 19 - 5)
        self.assertNotIn("Toggle UI", shown)

    def test_checking_none_unchecks_the_others_and_checking_another_unchecks_none(self):
        d = self.open()
        self.set_checked(d, "modifier_buttons", "Shift")
        self.set_checked(d, "modifier_buttons", "Ctrl")
        self.assertEqual(d.modifiers, frozenset({"shift", "ctrl"}))
        self.set_checked(d, "modifier_buttons", "None")
        self.assertEqual(d.modifiers, frozenset({"none"}))
        self.assertFalse(self.is_checked(d, "modifier_buttons", "Shift"))
        self.assertFalse(self.is_checked(d, "modifier_buttons", "Ctrl"))
        self.set_checked(d, "modifier_buttons", "Alt")
        self.assertEqual(d.modifiers, frozenset({"alt"}))
        self.assertFalse(self.is_checked(d, "modifier_buttons", "None"))

    def test_keys_modifiers_and_text_are_anded(self):
        d = self.open()
        d.grouping.setCurrentText("None")
        d.set_key_filter(["G"])
        d.set_modifiers(["shift"])
        self.assertEqual(self.binds(d), ["Toggle UI"])
        self.assertEqual(self.filtered(d, "toggle"), ["Toggle UI"])
        self.assertEqual(self.filtered(d, "target"), [])
        self.assertEqual(self.filtered(d, ""), ["Toggle UI"])

    def test_filter_passes_keys_and_modifiers_and_ands_with_the_text_box(self):
        d = self.open()
        d.set_modifiers(["alt"])
        d.set_key_filter(["G"])
        flt = d.current_filter()
        self.assertEqual(flt.modifiers, frozenset({"alt"}))
        self.assertEqual(flt.keys, frozenset({"G"}))
        d.set_key_filter([])
        self.assertEqual(self.filtered(d, "open"), ["Open UI"])
        self.assertEqual(self.filtered(d, "key:g"), [])
        self.assertEqual(sorted(self.filtered(d, "")), ["Open UI", "Toggle on-screen display"])

    # ---- the search boxes --------------------------------------------------------

    def test_typing_in_the_key_search_hides_the_labels_that_do_not_match(self):
        d = self.open()
        d.keys_popup.key_search.setText("G")
        letters = self.group_item(d, "Letters")
        self.assertFalse(letters.isHidden())
        shown = [
            self.role(letters.child(j), "key_tree")
            for j in range(letters.childCount())
            if not letters.child(j).isHidden()
        ]
        self.assertEqual(shown, ["G"])
        self.assertTrue(letters.isExpanded())
        self.assertEqual(self.shown_groups(d), ["Letters"])

    def test_clearing_the_search_shows_everything_again(self):
        d = self.open()
        every = self.shown_groups(d)
        d.keys_popup.key_search.setText("zzz-no-such-key")
        self.assertEqual(self.shown_groups(d), [])
        d.keys_popup.key_search.setText("")
        self.assertEqual(self.shown_groups(d), every)
        self.assertFalse(any(i.isHidden() for i in self.entries(d, "key_tree")))

    def test_a_checked_key_hidden_by_the_search_stays_checked_and_still_filters(self):
        d = self.open()
        d.grouping.setCurrentText("None")
        self.set_checked(d, "key_tree", "G")
        d.keys_popup.key_search.setText("zzz-no-such-key")
        self.assertTrue(
            self.group_item(d, "Letters").isHidden()
            or self.keys_item(d, "key_tree", "G").isHidden()
        )
        self.assertTrue(self.is_checked(d, "key_tree", "G"))
        self.assertEqual(d.key_filter, frozenset({"G"}))
        self.assertEqual(len(self.binds(d)), 3)

    # ---- Clear and jump ------------------------------------------------------------

    def test_clear_empties_both_lists_and_the_filter(self):
        d = self.open()
        d.grouping.setCurrentText("None")
        self.set_checked(d, "key_tree", "G")
        self.set_checked(d, "modifier_buttons", "Shift")
        self.assertEqual(len(self.binds(d)), 1)
        d.keys_popup.clear_button.click()
        self.assertEqual(d.key_filter, frozenset())
        self.assertEqual(d.modifiers, frozenset())
        self.assertFalse(self.is_checked(d, "key_tree", "G"))
        self.assertFalse(self.is_checked(d, "modifier_buttons", "Shift"))
        self.assertEqual(len(self.binds(d)), 19)
        self.assertIsNone(chip(d, "keys"))

    def test_jump_also_clears_keys_and_modifiers(self):
        d = self.open()
        target = next(b for b in d.result.binds if b.action == "Activate")
        d.set_modifiers(["alt"])
        d.set_key_filter(["G"])
        d.jump_to(target.id)
        self.assertEqual(d.modifiers, frozenset())
        self.assertEqual(d.key_filter, frozenset())
        self.assertFalse(self.is_checked(d, "key_tree", "G"))
        self.assertIsNone(chip(d, "keys"))
        self.assertEqual(d.tree.currentIndex().data(ID_ROLE), target.id)

    # ---- persistence -------------------------------------------------------------

    def test_keys_and_modifiers_persist_and_are_restored(self):
        store = MemoryStore()
        d = self.open(store)
        d.set_key_filter(["G"])
        d.set_modifiers(["shift"])
        d.accept()
        self.assertIn("key_filter", store.data)
        self.assertIn("modifiers", store.data)
        again = self.open(store)
        self.assertEqual(again.key_filter, frozenset({"G"}))
        self.assertEqual(again.modifiers, frozenset({"shift"}))
        self.assertTrue(self.is_checked(again, "key_tree", "G"))
        self.assertTrue(self.is_checked(again, "modifier_buttons", "Shift"))
        self.assertTrue(chip(again, "keys").text().startswith("Keys:"))
        self.assertEqual(self.binds(again), ["Toggle UI"])

    def test_modifiers_alone_persist_and_are_restored(self):
        store = MemoryStore()
        d = self.open(store)
        d.set_modifiers(["shift", "ctrl"])
        d.accept()
        again = self.open(store)
        self.assertEqual(again.modifiers, frozenset({"shift", "ctrl"}))
        self.assertTrue(self.is_checked(again, "modifier_buttons", "Shift"))
        self.assertTrue(self.is_checked(again, "modifier_buttons", "Ctrl"))
        self.assertFalse(self.is_checked(again, "modifier_buttons", "Alt"))
        self.assertEqual(len(self.binds(again)), 0)

    def test_a_checked_key_missing_after_a_rescan_stays_checked_with_count_zero(self):
        store = MemoryStore({"key_filter": ["Gone Key"]})
        d = self.open(store)
        self.assertEqual(d.key_filter, frozenset({"Gone Key"}))
        self.assertIn("Gone Key", self.labels(d, "key_tree"))
        self.assertTrue(self.is_checked(d, "key_tree", "Gone Key"))
        self.assertEqual(self.counts(d, "key_tree")["Gone Key"], 0)
        self.assertEqual(self.binds(d), [])  # still filtering: hidden, not shown
        d.rescan()
        d._worker.wait()
        self.app.processEvents()
        self.assertEqual(d.key_filter, frozenset({"Gone Key"}))
        self.assertEqual(self.counts(d, "key_tree")["Gone Key"], 0)

    # ---- counts follow the other filters -------------------------------------------

    def bare(self, bind):
        return view.modifier_names(bind), view.key_parts(bind)[1]

    def test_key_counts_follow_the_modifiers_that_are_checked(self):
        d = self.open()
        d.set_modifiers(["shift"])
        want = {}
        for b in d.result.binds:
            mods, key = self.bare(b)
            if "shift" in mods:
                want[key] = want.get(key, 0) + 1
        self.assertEqual(want, {"G": 1})
        got = {k: n for k, n in self.counts(d, "key_tree").items() if n}
        self.assertEqual(got, want)

    def test_modifier_counts_follow_the_keys_that_are_checked(self):
        d = self.open()
        d.set_key_filter(["G"])
        mods = self.counts(d, "modifier_buttons")
        g = [self.bare(b)[0] for b in d.result.binds if self.bare(b)[1] == "G"]
        self.assertEqual(len(g), 3)
        self.assertEqual(mods["Shift"], sum(1 for m in g if "shift" in m))
        self.assertEqual(mods["Ctrl"], sum(1 for m in g if "ctrl" in m))
        self.assertEqual(mods["Alt"], sum(1 for m in g if "alt" in m))
        self.assertEqual(mods["None"], sum(1 for m in g if not m))

    def test_a_list_does_not_count_against_its_own_selection(self):
        d = self.open()
        before = self.counts(d, "key_tree")
        d.set_key_filter(["G"])
        self.assertEqual(self.counts(d, "key_tree"), before)

    def test_key_counts_follow_the_text_box(self):
        d = self.open()
        self.filtered(d, "key:g")
        shown = {k: n for k, n in self.counts(d, "key_tree").items() if n}
        self.assertEqual(shown, {"G": 3})

    def test_hidden_mod_leaves_no_keys_in_the_popup(self):
        d = self.open(MemoryStore({"excluded_mods": "Wheeler"}))
        counts = self.counts(d, "key_tree")
        self.assertNotIn("LB", counts)
        self.assertEqual(counts["Mouse 4"], 2)
        self.assertEqual(self.filtered(d, "mod:Wheeler"), [])
        self.assertFalse(any(self.counts(d, "key_tree").values()))

    def test_key_counts_follow_the_sidebar_selection(self):
        d = self.open()
        d.grouping.setCurrentText("None")
        d.sidebar.select(TestDialog.MENU)
        total = sum(self.counts(d, "key_tree").values())
        self.assertEqual(total, len(self.binds(d)))
        self.assertLess(total, 19)

    def test_the_popup_counts_keep_using_the_last_valid_filter(self):
        d = self.open()
        self.filtered(d, "key:g")
        self.filtered(d, "key:g (")
        shown = {k: n for k, n in self.counts(d, "key_tree").items() if n}
        self.assertEqual(shown, {"G": 3})

    # ---- key groups in the Keys tree ----------------------------------------------------

    LETTERS = ["E", "F", "G", "K", "M", "N"]

    def test_the_tree_lists_the_groups_that_exist_in_order_with_rolled_up_counts(self):
        d = self.open()
        self.assertEqual(
            self.shown_groups(d), ["Letters", "Modifier keys", "Mouse", "Gamepad", "Other"]
        )
        self.assertEqual(
            self.group_counts(d),
            {"Letters": 12, "Modifier keys": 2, "Mouse": 3, "Gamepad": 1, "Other": 1},
        )
        for name in (
            "Numbers",
            "Symbols",
            "Function",
            "Navigation",
            "Editing",
            "Numpad",
            "Media & system",
        ):
            self.assertNotIn(name, self.shown_groups(d))

    def test_group_rows_are_checkable_and_show_name_and_count(self):
        d = self.open()
        letters = self.group_item(d, "Letters")
        self.assertTrue(letters.flags() & Qt.ItemFlag.ItemIsUserCheckable)
        self.assertEqual(letters.text(0).split(), ["Letters", "12"])
        self.assertEqual(self.group_item(d, "Modifier keys").text(0).rsplit(None, 1)[1], "2")

    def test_keys_sit_under_their_group_and_counts_add_up(self):
        d = self.open()
        letters = self.group_item(d, "Letters")
        kids = [self.role(letters.child(j), "key_tree") for j in range(letters.childCount())]
        self.assertEqual(kids, self.LETTERS)
        for top in self.tops(d):
            total = sum(
                int(top.child(j).text(0).rsplit(None, 1)[1]) for j in range(top.childCount())
            )
            self.assertEqual(total, int(top.text(0).rsplit(None, 1)[1]))
        mod_keys = self.group_item(d, "Modifier keys")
        under = {self.role(mod_keys.child(j), "key_tree") for j in range(mod_keys.childCount())}
        self.assertEqual(under, {"LAlt", "?"})  # the unpaired modifier too

    def test_checking_a_group_filters_to_the_whole_group(self):
        d = self.open()
        d.grouping.setCurrentText("None")
        self.set_group(d, "Letters")
        self.assertEqual(d.key_groups, frozenset({"Letters"}))
        self.assertIsInstance(d.key_groups, frozenset)
        self.assertEqual(d.key_filter, frozenset())
        self.assertEqual(len(self.binds(d)), 12)
        self.assertNotIn("Cycle target", self.binds(d))
        self.set_group(d, "Letters", False)
        self.assertEqual(d.key_groups, frozenset())
        self.assertEqual(len(self.binds(d)), 19)

    def test_the_members_of_a_checked_group_display_as_checked(self):
        d = self.open()
        self.set_group(d, "Letters")
        for label in self.LETTERS:
            self.assertTrue(self.is_checked(d, "key_tree", label), label)
        self.assertFalse(self.is_checked(d, "key_tree", "Mouse 4"))
        self.assertEqual(self.group_state(d, "Letters"), Qt.CheckState.Checked)

    def test_checked_groups_and_keys_are_an_or(self):
        d = self.open()
        d.grouping.setCurrentText("None")
        self.set_group(d, "Mouse")
        self.set_checked(d, "key_tree", "LB")
        self.assertEqual(d.key_groups, frozenset({"Mouse"}))
        self.assertEqual(d.key_filter, frozenset({"LB"}))
        self.assertEqual(len(self.binds(d)), 3 + 1)

    def test_a_group_is_anded_with_modifiers_and_text(self):
        d = self.open()
        d.grouping.setCurrentText("None")
        d.set_key_groups(["Letters"])
        d.set_modifiers(["alt"])
        self.assertEqual(sorted(self.binds(d)), ["Open UI", "Toggle on-screen display"])
        d.set_modifiers([])
        self.assertEqual(
            sorted(self.filtered(d, "key:g")), ["Target lock", "Toggle HUD", "Toggle UI"]
        )

    def test_set_key_groups_checks_the_row_filters_and_labels_the_button(self):
        d = self.open()
        d.grouping.setCurrentText("None")
        d.set_key_groups(("Mouse",))
        self.assertEqual(d.key_groups, frozenset({"Mouse"}))
        self.assertIsInstance(d.key_groups, frozenset)
        self.assertEqual(self.group_state(d, "Mouse"), Qt.CheckState.Checked)
        self.assertEqual(len(self.binds(d)), 3)
        self.assertEqual(chip(d, "keys").text(), "Keys: Mouse")
        self.assertIn("Mouse", chip(d, "keys").toolTip())
        d.set_key_groups([])
        self.assertIsNone(chip(d, "keys"))
        self.assertEqual(len(self.binds(d)), 19)

    def test_a_checked_group_with_no_binds_still_filters_and_stays_listed_checked(self):
        d = self.open()
        d.set_key_groups(["Numbers"])
        self.assertEqual(self.binds(d), [])
        self.assertIn("Numbers", self.shown_groups(d))
        self.assertEqual(self.group_state(d, "Numbers"), Qt.CheckState.Checked)
        self.assertEqual(self.group_counts(d)["Numbers"], 0)

    def test_the_group_counts_ignore_the_keys_and_groups_selection(self):
        d = self.open()
        before = self.group_counts(d)
        d.set_key_groups(["Letters"])
        self.assertEqual(self.group_counts(d), before)
        d.set_key_groups([])
        d.set_key_filter(["G"])
        self.assertEqual(self.group_counts(d), before)

    def test_the_group_counts_follow_the_other_filters(self):
        d = self.open()
        d.set_modifiers(["shift"])
        self.assertEqual(self.group_counts(d), {"Letters": 1})
        self.assertEqual(self.shown_groups(d), ["Letters"])
        d.set_modifiers([])
        self.filtered(d, "key:g")
        self.assertEqual(self.group_counts(d), {"Letters": 3})

    def test_partly_checked_keys_show_the_group_partially_checked(self):
        d = self.open()
        self.assertEqual(self.group_state(d, "Letters"), Qt.CheckState.Unchecked)
        self.set_checked(d, "key_tree", "G")
        self.assertEqual(self.group_state(d, "Letters"), Qt.CheckState.PartiallyChecked)
        self.assertEqual(self.group_state(d, "Mouse"), Qt.CheckState.Unchecked)
        self.assertEqual(d.key_groups, frozenset())

    def test_unchecking_a_member_of_a_checked_group_turns_the_group_off(self):
        d = self.open()
        d.grouping.setCurrentText("None")
        self.set_group(d, "Letters")
        self.set_checked(d, "key_tree", "G", False)
        self.assertEqual(d.key_groups, frozenset())
        self.assertEqual(d.key_filter, frozenset({"E", "F", "K", "M", "N"}))
        self.assertFalse(self.is_checked(d, "key_tree", "G"))
        for label in ("E", "F", "K", "M", "N"):
            self.assertTrue(self.is_checked(d, "key_tree", label), label)
        self.assertEqual(self.group_state(d, "Letters"), Qt.CheckState.PartiallyChecked)
        self.assertEqual(len(self.binds(d)), 12 - 3)

    def test_checking_every_member_by_hand_stays_individual_keys(self):
        d = self.open()
        for label in self.LETTERS:
            self.set_checked(d, "key_tree", label)
        self.assertEqual(d.key_groups, frozenset())
        self.assertEqual(d.key_filter, frozenset(self.LETTERS))

    def test_checking_a_group_does_not_close_the_popup(self):
        d = self.open()
        d.resize(1400, 800)
        d.show()
        self.app.processEvents()
        self.addCleanup(d.filter_panel.close)
        open_filters(d, "Keys")
        self.app.processEvents()
        self.set_group(d, "Mouse")
        self.app.processEvents()
        self.assertTrue(d.keys_popup.isVisible())

    def test_searching_expands_the_groups_with_matches_and_hides_the_rest(self):
        d = self.open()
        d.keys_popup.key_search.setText("mouse")
        self.assertEqual(self.shown_groups(d), ["Mouse"])
        self.assertTrue(self.group_item(d, "Mouse").isExpanded())
        d.keys_popup.key_search.setText("a")
        shown = self.shown_groups(d)
        self.assertIn("Modifier keys", shown)  # LAlt
        self.assertNotIn("Mouse", shown)

    def test_search_keeps_checks_and_expansion(self):
        d = self.open()
        d.grouping.setCurrentText("None")
        self.group_item(d, "Letters").setExpanded(True)
        self.set_checked(d, "key_tree", "G")
        self.set_group(d, "Mouse")
        d.keys_popup.key_search.setText("zzz-no-such-key")
        self.assertEqual(self.shown_groups(d), [])
        self.assertEqual(d.key_filter, frozenset({"G"}))
        self.assertEqual(d.key_groups, frozenset({"Mouse"}))
        self.assertEqual(len(self.binds(d)), 3 + 3)  # G binds (3) plus Mouse (3)
        d.keys_popup.key_search.setText("")
        self.assertTrue(self.group_item(d, "Letters").isExpanded())
        self.assertTrue(self.is_checked(d, "key_tree", "G"))
        self.assertEqual(self.group_state(d, "Mouse"), Qt.CheckState.Checked)

    def test_clear_also_empties_the_groups(self):
        d = self.open()
        d.grouping.setCurrentText("None")
        self.set_group(d, "Mouse")
        self.set_checked(d, "key_tree", "G")
        self.set_checked(d, "modifier_buttons", "Shift")
        d.keys_popup.clear_button.click()
        self.assertEqual(d.key_groups, frozenset())
        self.assertEqual(d.key_filter, frozenset())
        self.assertEqual(d.modifiers, frozenset())
        self.assertEqual(self.group_state(d, "Mouse"), Qt.CheckState.Unchecked)
        self.assertEqual(len(self.binds(d)), 19)
        self.assertIsNone(chip(d, "keys"))

    def test_jump_also_clears_the_groups(self):
        d = self.open()
        target = next(b for b in d.result.binds if b.action == "Activate")
        d.set_key_groups(["Mouse"])
        d.jump_to(target.id)
        self.assertEqual(d.key_groups, frozenset())
        self.assertEqual(self.group_state(d, "Mouse"), Qt.CheckState.Unchecked)
        self.assertIsNone(chip(d, "keys"))

    def test_current_filter_carries_the_groups(self):
        d = self.open()
        d.set_key_groups(["Mouse", "Gamepad"])
        d.set_key_filter(["G"])
        flt = d.current_filter()
        self.assertEqual(flt.key_groups, frozenset({"Mouse", "Gamepad"}))
        self.assertEqual(flt.keys, frozenset({"G"}))

    def test_key_chip_text_and_tip_include_groups_and_keys(self):
        d = self.open()
        d.set_key_groups(["Mouse"])
        d.set_key_filter(["G"])
        d.set_modifiers(["shift"])
        for value in ("G", "Mouse"):
            self.assertIn(value, chip(d, "keys").text())
            self.assertIn(value, chip(d, "keys").toolTip())
        self.assertIn("Shift", chip(d, "modifiers").toolTip())

    def test_a_checked_group_still_filters_after_a_rescan_adds_a_key_to_it(self):
        d = self.open()
        d.grouping.setCurrentText("None")
        d.set_key_groups(["Mouse"])
        full = d._full
        src = next(b for b in full.binds if b.action == "Next preset")
        moved = dataclasses.replace(src, chord=dataclasses.replace(src.chord, code=260))
        binds = [moved if b.id == src.id else b for b in full.binds]
        findings = conflicts.find(binds)
        d._scanned(
            dataclasses.replace(
                full, binds=binds, findings=findings, by_bind=conflicts.by_bind(findings)
            )
        )
        self.assertEqual(d.key_groups, frozenset({"Mouse"}))
        self.assertEqual(len(self.binds(d)), 3)
        self.assertIn("Next preset", self.binds(d))
        self.assertTrue(self.is_checked(d, "key_tree", "Mouse 5"))

    def test_groups_persist_and_are_restored(self):
        store = MemoryStore()
        d = self.open(store)
        d.set_key_groups(["Mouse", "Letters"])
        d.accept()
        self.assertIsInstance(store.data["key_groups"], list)
        self.assertEqual(sorted(store.data["key_groups"]), ["Letters", "Mouse"])
        again = self.open(store)
        self.assertEqual(again.key_groups, frozenset({"Letters", "Mouse"}))
        self.assertIsInstance(again.key_groups, frozenset)
        self.assertEqual(self.group_state(again, "Mouse"), Qt.CheckState.Checked)
        self.assertEqual(
            chip(again, "keys").text(),
            view.keys_button_text(frozenset(), frozenset(), frozenset({"Letters", "Mouse"})),
        )
        again.grouping.setCurrentText("None")
        self.assertEqual(len(self.binds(again)), 12 + 3)

    def test_a_stored_group_list_restores_without_other_keys(self):
        d = self.open(MemoryStore({"key_groups": ["Gamepad"]}))
        self.assertEqual(d.key_groups, frozenset({"Gamepad"}))
        self.assertEqual(d.key_filter, frozenset())

    # ---- bad syntax --------------------------------------------------------------

    def test_bad_syntax_outlines_the_box_and_keeps_the_last_valid_rows(self):
        d = self.open()
        good = self.filtered(d, "key:d OR key:g")
        self.assertTrue(good)
        self.assertFalse(d.filter_box.property("queryError"))
        self.assertEqual(self.filtered(d, "key:g OR"), good)
        self.assertTrue(d.filter_box.property("queryError"))
        self.assertTrue(d.filter_box.toolTip())

    def test_the_tooltip_carries_the_parse_message(self):
        d = self.open()
        self.filtered(d, "key:g OR")
        self.assertIn(view.Filter("key:g OR").error.message, d.filter_box.toolTip())

    def test_fixing_the_text_clears_the_error_and_applies_the_new_filter(self):
        d = self.open()
        before = self.filtered(d, "key:g")
        self.filtered(d, "key:g OR")
        self.assertTrue(d.filter_box.property("queryError"))
        fixed = self.filtered(d, "key:g OR key:m")
        self.assertFalse(d.filter_box.property("queryError"))
        self.assertEqual(d.filter_box.toolTip(), "")
        self.assertGreater(len(fixed), len(before))

    def test_clearing_the_box_clears_the_error_and_shows_everything(self):
        d = self.open()
        self.filtered(d, "bogus:x")
        self.assertTrue(d.filter_box.property("queryError"))
        self.assertEqual(len(self.filtered(d, "")), 19)
        self.assertFalse(d.filter_box.property("queryError"))
        self.assertEqual(d.filter_box.toolTip(), "")

    def test_the_footer_still_renders_with_a_filter_active(self):
        d = self.open()
        self.filtered(d, "key:g")
        self.assertIn("3", d.selection_text.text())

    def test_search_help_describes_the_syntax(self):
        d = self.open()
        self.assertIn("mods, actions or keys", d.filter_box.placeholderText())
        help_button = next(
            b for b in d.findChildren(QToolButton) if b.accessibleName() == "Search syntax help"
        )
        with unittest.mock.patch.object(QMessageBox, "information") as message:
            help_button.click()
        hint = message.call_args.args[-1]
        for word in ("key:", "modifier:", "OR"):
            self.assertIn(word, hint)


@unittest.skipIf(QApplication is None, "PyQt6 not available")
class TestSharedKeyLabelPopup(unittest.TestCase):
    """A label shared by two key groups (keyboard A, gamepad A) is listed under both (#23)."""

    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    open = TestDialog.open

    def shared_dialog(self):
        from .helpers import bind

        dialog = self.open()
        binds = [
            bind(901, 0x1E, action="Kb A"),
            bind(902, 276, action="Pad A"),
            bind(903, 0x22, action="Kb G"),
        ]
        findings = conflicts.find(binds)
        dialog._scanned(
            dataclasses.replace(
                dialog._full, binds=binds, findings=findings, by_bind=conflicts.by_bind(findings)
            )
        )
        return dialog

    def keys_under(self, dialog):
        """{group: [labels]} from the popup's key tree."""
        tree = dialog.keys_popup.key_tree
        out = {}
        for i in range(tree.topLevelItemCount()):
            top = tree.topLevelItem(i)
            out[top.data(0, Qt.ItemDataRole.UserRole)] = [
                top.child(j).data(0, Qt.ItemDataRole.UserRole) for j in range(top.childCount())
            ]
        return out

    def test_all_devices_lists_a_under_letters_and_gamepad(self):
        under = self.keys_under(self.shared_dialog())
        self.assertIn("A", under["Letters"])
        self.assertIn("A", under["Gamepad"])

    def test_gamepad_device_lists_a_under_gamepad_only(self):
        dialog = self.shared_dialog()
        dialog.device.set_checked({"Gamepad"})
        dialog._refresh()
        under = self.keys_under(dialog)
        self.assertIn("A", under["Gamepad"])
        self.assertNotIn("A", under.get("Letters", []))


@unittest.skipIf(QApplication is None, "PyQt6 not available")
class TestKeysButtonFit(unittest.TestCase):
    """The Keys button stays compact and the popup fits the screen (#23)."""

    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    open = TestDialog.open
    shown = TestDialog.shown

    def wide(self, dialog):
        dialog.resize(1400, 700)
        return self.shown(dialog)

    def many_keys(self, n=30):
        return ["Key%02d" % i for i in range(n)]

    def popup(self):
        from keybind_manager.ui.widgets import KeysPopup

        popup = KeysPopup()
        self.addCleanup(popup.deleteLater)
        return popup

    # ---- the button ----------------------------------------------------------------

    def test_chip_text_and_tip_describe_all_active_keys_and_modifiers(self):
        d = self.open()
        d.set_key_filter(["G", "D"])
        d.set_modifiers(["shift"])
        for key in ("G", "D"):
            self.assertIn(key, chip(d, "keys").text())
            self.assertIn(key, chip(d, "keys").toolTip())
        self.assertIn("Shift", chip(d, "modifiers").text())
        d.set_key_filter([])
        d.set_modifiers([])
        self.assertIsNone(chip(d, "keys"))
        self.assertIsNone(chip(d, "modifiers"))

    def test_thirty_checked_keys_keep_the_label_short_and_the_tooltip_complete(self):
        d = self.wide(self.open())
        d.set_key_filter(self.many_keys())
        self.app.processEvents()
        button = chip(d, "keys")
        self.assertLess(len(button.text()), 60)
        for key in self.many_keys():
            self.assertIn(key, button.toolTip())

    def test_checking_many_keys_does_not_shrink_the_filter_box(self):
        d = self.wide(self.open())
        before = d.filter_box.width()
        d.set_key_filter(self.many_keys())
        self.app.processEvents()
        self.assertGreaterEqual(d.filter_box.width(), before)

    # ---- the popup fits the screen ---------------------------------------------------

    def test_a_tall_screen_leaves_the_lists_at_280(self):
        p = self.popup()
        base = p.sizeHint()
        p.fit_to(QRect(0, 0, 1920, 1080))
        self.assertEqual(p.sizeHint().height(), base.height())
        self.assertEqual(p.sizeHint().width(), base.width())

    def test_a_short_screen_shrinks_the_popup_to_fit(self):
        p = self.popup()
        p.fit_to(QRect(0, 0, 1920, 400))
        self.assertLessEqual(p.sizeHint().height(), 400 - 24)
        self.assertGreater(p.sizeHint().height(), 0)

    def test_the_lists_never_go_below_120(self):
        p = self.popup()
        chrome = p.sizeHint().height() - 280
        p.fit_to(QRect(0, 0, 1920, 200))
        self.assertEqual(p.sizeHint().height(), chrome + 120)

    def test_a_narrow_screen_shrinks_the_columns(self):
        p = self.popup()
        p.fit_to(QRect(0, 0, 400, 1080))
        self.assertLessEqual(p.sizeHint().width(), 400 - 24)

    def test_the_keys_column_never_goes_below_100(self):
        p = self.popup()
        base = p.sizeHint().width()
        p.fit_to(QRect(0, 0, 100, 1080))
        self.assertEqual(p.key_tree.width(), 100)
        self.assertLessEqual(p.sizeHint().width(), base)

    def test_the_single_column_popup_is_no_wider_than_the_old_two_column_one(self):
        from keybind_manager.ui import theme

        old_columns = 200 + 140
        old_chrome = 2 * theme.SP_M + theme.SP_L
        self.assertLessEqual(self.popup().sizeHint().width(), old_columns + old_chrome)

    def test_fitting_again_to_a_big_screen_restores_the_size(self):
        p = self.popup()
        base = p.sizeHint()
        p.fit_to(QRect(0, 0, 400, 300))
        p.fit_to(QRect(0, 0, 1920, 1080))
        self.assertEqual(p.sizeHint(), base)

    def test_opening_keys_panel_leaves_a_visible_search_and_done_action(self):
        d = self.wide(self.open())
        open_filters(d, "Keys")
        self.assertTrue(d.keys_popup.isVisible())
        self.assertTrue(d.keys_popup.key_search.isVisible())
        self.assertTrue(d.filter_panel.done_button.isVisible())
        click(d.filter_panel.done_button)

    # ---- many items scroll, the popup does not grow ----------------------------------

    def test_long_lists_scroll_and_do_not_grow_the_popup(self):
        p = self.popup()
        mods = [(m, 0) for m in view.MODIFIER_CHOICES]
        p.set_counts([("Letters", 5, [("K%d" % i, 1) for i in range(5)])], mods)
        small = p.sizeHint()
        many = [
            ("Letters", 250, [("K%d" % i, 1) for i in range(250)]),
            ("Other", 250, [("L%d" % i, 1) for i in range(250)]),
        ]
        p.set_counts(many, mods)
        self.assertEqual(p.sizeHint(), small)
        self.assertNotEqual(
            p.key_tree.verticalScrollBarPolicy(), Qt.ScrollBarPolicy.ScrollBarAlwaysOff
        )


@unittest.skipIf(QApplication is None, "PyQt6 not available")
class TestDialogTitle(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def title(self, build, **kwargs):
        # Patch the source and any name the dialog module may have imported.
        with (
            unittest.mock.patch("keybind_manager.build_info.read_build", return_value=build),
            unittest.mock.patch(
                "keybind_manager.ui.native_host.read_build", return_value=build, create=True
            ),
        ):
            d = KeybindDialog(lambda: DirVfs(GOLDEN), "Test profile", MemoryStore(), **kwargs)
        self.addCleanup(d.deleteLater)
        self.addCleanup(d.reject)
        return d.windowTitle()

    def test_title_without_build_or_version(self):
        self.assertEqual(self.title(None), "Keybind Manager")

    def test_title_with_build(self):
        self.assertEqual(self.title("abc1234"), "Keybind Manager · abc1234")

    def test_title_with_version(self):
        self.assertEqual(self.title(None, version="1.0.0"), "Keybind Manager 1.0.0")

    def test_title_with_version_and_build(self):
        self.assertEqual(self.title("abc1234", version="1.0.0"), "Keybind Manager 1.0.0 · abc1234")


@unittest.skipIf(QApplication is None, "PyQt6 not available")
class TestContextOverridesDialog(unittest.TestCase):
    """Per-bind and per-mod context overrides through the dialog (issue #34)."""

    EMPTY = {"binds": {}, "mods": {}}
    TDM = "True Directional Movement"
    HUD_KEY = "Immersive HUD|keybinds[ToggleHUD]"

    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def open(self, store=None):
        dialog = KeybindDialog(lambda: DirVfs(GOLDEN), "Test profile", store or MemoryStore())
        self.addCleanup(dialog.deleteLater)
        self.addCleanup(dialog.reject)
        deadline = time.monotonic() + 10
        while dialog.result is None and time.monotonic() < deadline:
            self.app.processEvents()
            if dialog._worker is not None:
                dialog._worker.wait(50)
        self.assertIsNotNone(dialog.result)
        return dialog

    def pick(self, d, text):
        box = d.detail.context_box
        index = box.findText(text)
        self.assertGreaterEqual(index, 0, text)
        box.setCurrentIndex(index)
        box.activated.emit(index)
        self.app.processEvents()

    def bind(self, d, bind_id):
        return next(b for b in d._full.binds if b.id == bind_id)

    def context_of(self, d, mod, action):
        return view.context_text(
            next(b for b in d._full.binds if b.mod == mod and b.action == action)
        )

    def labels(self, d):
        return [label.text() for label in d.detail.findChildren(QLabel)]

    def pills(self, d):
        return d.pills["conflicts"].text(), d.pills["binds"].text()

    def test_pick_sets_a_per_bind_override_without_a_rescan(self):
        d = self.open()
        worker = d._worker
        d.jump_to(2)
        self.pick(d, "Menu Mode")
        self.assertEqual(self.pills(d), ("3 conflicts · 7 binds", "19 binds"))
        self.assertEqual(
            self.context_of(d, "Immersive HUD", "Toggle HUD"), "Menu Mode (set by you)"
        )
        self.assertIn("Detected: Gameplay (assumed)", self.labels(d))
        self.assertEqual(d.tree.currentIndex().data(ID_ROLE), 2)
        self.assertIs(d._worker, worker)
        self.pick(d, "Use detected")
        self.assertEqual(self.pills(d), ("4 conflicts · 9 binds", "19 binds"))
        self.assertEqual(self.context_of(d, "Immersive HUD", "Toggle HUD"), "Gameplay (assumed)")
        self.assertEqual(d._overrides, self.EMPTY)

    def test_choices_are_global_and_the_scan_contexts(self):
        d = self.open()
        d.jump_to(2)
        box = d.detail.context_box
        self.assertEqual(
            [box.itemText(i) for i in range(box.count())],
            ["Global", "Gameplay", "Menu Mode", "Use detected"],
        )

    def test_the_pane_has_no_apply_to_all(self):
        d = self.open()
        d.jump_to(2)
        self.assertFalse(hasattr(d.detail, "apply_all_btn"))
        buttons = d.detail.findChildren(QPushButton)
        self.assertFalse([b for b in buttons if b.text().startswith("Apply to all")])
        self.assertIsNotNone(d.detail.context_box)  # the dropdown is what replaces it

    def test_the_pane_marks_a_mod_override(self):
        d = self.open()
        d.set_mod_override(self.TDM, "Menu Mode")
        d.jump_to(5)
        self.assertEqual(d.detail.context_box.currentText(), "Menu Mode (set by you, mod)")
        self.assertIn("Detected: Gameplay (assumed)", self.labels(d))
        for bind_id in (5, 6):
            self.assertEqual(view.context_text(self.bind(d, bind_id)), "Menu Mode (set by you)")
        self.assertEqual(self.pills(d), ("3 conflicts · 7 binds", "19 binds"))
        d.set_mod_override(self.TDM, None)
        self.assertEqual(self.pills(d), ("4 conflicts · 9 binds", "19 binds"))
        self.assertEqual(d.detail.context_box.currentText(), "Use detected")

    def test_a_per_bind_override_beats_the_mod_override(self):
        d = self.open()
        d.set_mod_override(self.TDM, "Menu Mode")
        d.jump_to(6)
        self.pick(d, "Global")
        self.assertEqual(view.context_text(self.bind(d, 6)), "Global (set by you)")
        self.assertEqual(view.context_text(self.bind(d, 5)), "Menu Mode (set by you)")
        d.set_mod_override(self.TDM, None)
        self.assertEqual(view.context_text(self.bind(d, 6)), "Global (set by you)")
        self.assertEqual(view.context_text(self.bind(d, 5)), "Gameplay (assumed)")

    def test_overrides_round_trip_through_the_store(self):
        store = MemoryStore()
        d = self.open(store)
        d.jump_to(2)
        self.pick(d, "Menu Mode")
        d.set_mod_override("Wheeler", "Global")
        d.accept()
        self.assertEqual(
            json.loads(store.data["context_overrides"]),
            {"binds": {self.HUD_KEY: "Menu Mode"}, "mods": {"Wheeler": "Global"}},
        )
        again = self.open(store)
        self.assertEqual(view.context_text(self.bind(again, 2)), "Menu Mode (set by you)")
        for bind_id in (7, 8):
            self.assertEqual(view.context_text(self.bind(again, bind_id)), "Global (set by you)")

    def test_stale_entries_survive_a_save(self):
        raw = '{"binds": {"Gone|x": "Global"}, "mods": {"Gone Mod": "Menu Mode"}}'
        store = MemoryStore({"context_overrides": raw})
        d = self.open(store)
        d.accept()
        self.assertEqual(
            json.loads(store.data["context_overrides"]),
            {"binds": {"Gone|x": "Global"}, "mods": {"Gone Mod": "Menu Mode"}},
        )

    def test_bad_stored_value_opens_normally(self):
        d = self.open(MemoryStore({"context_overrides": "{{{"}))
        self.assertEqual(d.pills["binds"].text(), "19 binds")
        self.assertEqual(d._overrides, self.EMPTY)

    def test_rescan_keeps_the_overrides(self):
        d = self.open()
        d.jump_to(2)
        self.pick(d, "Menu Mode")
        d.rescan()
        d._worker.wait()
        self.app.processEvents()
        self.assertEqual(self.pills(d), ("3 conflicts · 7 binds", "19 binds"))

    def test_clear_overrides(self):
        d = self.open()
        d.jump_to(2)
        self.pick(d, "Menu Mode")
        d.set_mod_override(self.TDM, "Menu Mode")
        d.clear_overrides()
        self.assertEqual(d._overrides, self.EMPTY)
        self.assertEqual(self.pills(d), ("4 conflicts · 9 binds", "19 binds"))


@unittest.skipIf(QApplication is None, "PyQt6 not available")
class TestModContextsWindow(unittest.TestCase):
    """The non-modal Mod contexts window and its dialog entry points (issue #34)."""

    EMPTY = {"binds": {}, "mods": {}}
    TDM = "True Directional Movement"
    CONTEXTS = {"Global", "Gameplay", "Menu Mode", "Mixed"}

    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def open(self, store=None):
        dialog = KeybindDialog(lambda: DirVfs(GOLDEN), "Test profile", store or MemoryStore())
        self.addCleanup(dialog.deleteLater)
        self.addCleanup(dialog.reject)
        deadline = time.monotonic() + 10
        while dialog.result is None and time.monotonic() < deadline:
            self.app.processEvents()
            if dialog._worker is not None:
                dialog._worker.wait(50)
        self.assertIsNotNone(dialog.result)
        return dialog

    def settle(self):
        for _ in range(3):  # the tree is rebuilt from a zero-delay timer
            self.app.processEvents()

    def open_window(self, d):
        d.show()
        d.open_contexts()
        self.settle()
        return d.contexts_window

    def bind(self, d, bind_id):
        return next(b for b in d._full.binds if b.id == bind_id)

    def pills(self, d):
        return d.pills["conflicts"].text(), d.pills["binds"].text()

    def choose(self, combo, text):
        """Pick the item named text (or "text · ..." for the Mod setting entry)."""
        items = [combo.itemText(i) for i in range(combo.count())]
        index = next((i for i, t in enumerate(items) if t == text), None)
        if index is None:
            index = next((i for i, t in enumerate(items) if t.startswith(text + " ·")), None)
        self.assertIsNotNone(index, f"{text!r} not in {items}")
        combo.setCurrentIndex(index)
        combo.activated.emit(index)
        self.settle()

    def items(self, w):
        out = []

        def walk(item):
            out.append(item)
            for i in range(item.childCount()):
                walk(item.child(i))

        for i in range(w.tree.topLevelItemCount()):
            walk(w.tree.topLevelItem(i))
        return out

    def texts(self, w, item):
        found = [item.text(c) for c in range(w.tree.columnCount())]
        for c in range(w.tree.columnCount()):
            widget = w.tree.itemWidget(item, c)
            if widget is not None:
                found += [label.text() for label in widget.findChildren(QLabel)]
        return found

    def mod_items(self, w, known):
        """[(name, item)] for the mod bands, top to bottom."""
        out = []
        for item in self.items(w):
            names = known & set(self.texts(w, item))
            if names:
                out.append((next(iter(names)), item))
        return out

    def mod_names(self, d):
        known = {b.mod for b in d._full.binds}
        return [name for name, _ in self.mod_items(d.contexts_window, known)]

    def group_names(self, w):
        names = []
        for i in range(w.tree.topLevelItemCount()):
            found = [t for t in self.texts(w, w.tree.topLevelItem(i)) if t in self.CONTEXTS]
            if found:
                names.append(found[0])
        return names

    def mods_under(self, w, group, known):
        for i in range(w.tree.topLevelItemCount()):
            item = w.tree.topLevelItem(i)
            if group in self.texts(w, item):
                return [n for n, _ in self.mod_items_in(w, item, known)]
        return None

    def mod_items_in(self, w, group_item, known):
        out = []
        for i in range(group_item.childCount()):
            child = group_item.child(i)
            names = known & set(self.texts(w, child))
            if names:
                out.append((next(iter(names)), child))
        return out

    def mod_item(self, d, mod):
        known = {b.mod for b in d._full.binds}
        return next(i for n, i in self.mod_items(d.contexts_window, known) if n == mod)

    def expand(self, d, mod):
        d.contexts_window.tree.expandItem(self.mod_item(d, mod))
        self.settle()

    def use_text(self, d, stable_key):
        return d.contexts_window.key_combo(stable_key).currentText()

    # ---- entry points ----------------------------------------------------------

    def test_the_button_and_ctrl_m_open_the_window(self):
        d = self.open()
        d.show()
        self.assertEqual(d.contexts_button.text(), "Context rules…")
        self.assertIn("Ctrl+M", d.contexts_button.toolTip())
        self.assertFalse(d.contexts_window.isVisible())
        d.contexts_button.trigger()
        self.settle()
        self.assertTrue(d.contexts_window.isVisible())
        d.contexts_window.hide()
        shortcut = next(s for s in d.findChildren(QShortcut) if s.key() == QKeySequence("Ctrl+M"))
        shortcut.activated.emit()
        self.settle()
        self.assertTrue(d.contexts_window.isVisible())
        self.assertIn(d.contexts_button, d.tools_button.menu().actions())

    def test_it_is_a_non_modal_tool_window_at_the_top(self):
        d = self.open()
        w = self.open_window(d)
        self.assertFalse(w.isModal())
        flags = w.windowFlags() & Qt.WindowType.WindowType_Mask
        self.assertEqual(flags, Qt.WindowType.Tool)
        w.resize(520, 160)
        w.tree.expandAll()
        self.settle()
        bar = w.tree.verticalScrollBar()
        self.assertGreater(bar.maximum(), 0)
        bar.setValue(bar.maximum())
        d.open_contexts()
        self.settle()
        self.assertEqual(bar.value(), 0)

    def test_every_mod_is_a_full_width_band(self):
        d = self.open()
        w = self.open_window(d)
        known = {b.mod for b in d._full.binds}
        bands = self.mod_items(w, known)
        names = [n for n, _ in bands]
        self.assertEqual(names, sorted(known, key=str.casefold))
        for _, item in bands:
            self.assertTrue(item.isFirstColumnSpanned())
        w.tree.expandAll()
        self.settle()
        for _, item in self.mod_items(w, known):
            self.assertTrue(item.isFirstColumnSpanned())

    # ---- the dropdowns ---------------------------------------------------------

    def test_the_mod_dropdown_sets_and_clears_a_mod_override(self):
        d = self.open()
        w = self.open_window(d)
        self.choose(w.mod_combo(self.TDM), "Menu Mode")
        self.assertEqual(d._overrides["mods"], {self.TDM: "Menu Mode"})
        for bind_id in (5, 6):
            self.assertEqual(view.context_text(self.bind(d, bind_id)), "Menu Mode (set by you)")
        self.assertEqual(self.pills(d), ("3 conflicts · 7 binds", "19 binds"))
        self.assertIn("mod set", [t.lower() for t in self.texts(w, self.mod_item(d, self.TDM))])
        self.assertEqual(w.summary.text(), "1 mod and 0 keys overridden")
        self.choose(w.mod_combo(self.TDM), "Detected")
        self.assertEqual(d._overrides, self.EMPTY)
        self.assertEqual(self.pills(d), ("4 conflicts · 9 binds", "19 binds"))
        self.assertNotIn("mod set", [t.lower() for t in self.texts(w, self.mod_item(d, self.TDM))])

    def test_a_scan_that_finishes_after_an_override_change_keeps_it(self):
        d = self.open()
        stale = d._full  # what a worker started before the change returns
        d.set_mod_override(self.TDM, "Menu Mode")
        self.settle()
        d._scanned(stale)  # the worker finishes late
        self.assertEqual(d._overrides["mods"], {self.TDM: "Menu Mode"})
        for bind_id in (5, 6):
            self.assertEqual(view.context_text(self.bind(d, bind_id)), "Menu Mode (set by you)")
        self.assertEqual(self.pills(d), ("3 conflicts · 7 binds", "19 binds"))

    def test_the_key_dropdown(self):
        d = self.open()
        w = self.open_window(d)
        self.expand(d, self.TDM)
        key = self.bind(d, 6).stable_key
        self.assertEqual(self.use_text(d, key), "Mod setting · Gameplay")
        self.choose(w.key_combo(key), "Global")
        self.assertEqual(d._overrides["binds"], {key: "Global"})
        self.assertEqual(self.use_text(d, key), "Global (you)")
        self.assertEqual(view.context_text(self.bind(d, 6)), "Global (set by you)")
        self.choose(w.key_combo(key), "Mod setting")
        self.assertEqual(d._overrides["binds"], {})
        # with a mod override, one key's choice leaves its sibling on the mod setting
        d.set_mod_override(self.TDM, "Menu Mode")
        self.settle()
        self.expand(d, self.TDM)
        sibling = self.bind(d, 5).stable_key
        self.assertEqual(self.use_text(d, sibling), "Mod setting · Menu Mode")
        self.choose(w.key_combo(key), "Global")
        self.assertEqual(self.use_text(d, key), "Global (you)")
        self.assertEqual(self.use_text(d, sibling), "Mod setting · Menu Mode")

    def test_the_use_text_is_muted_or_gold(self):
        from keybind_manager.ui import theme

        d = self.open()
        w = self.open_window(d)
        self.expand(d, self.TDM)
        key = self.bind(d, 6).stable_key
        self.assertEqual(w.key_combo(key).property("tone"), "muted")
        self.choose(w.key_combo(key), "Global")
        self.assertEqual(w.key_combo(key).property("tone"), "gold")
        self.choose(w.key_combo(key), "Mod setting")
        self.assertEqual(w.key_combo(key).property("tone"), "muted")
        # a mod override is still "Mod setting", so still muted
        d.set_mod_override(self.TDM, "Menu Mode")
        self.settle()
        self.expand(d, self.TDM)
        self.assertEqual(w.key_combo(key).property("tone"), "muted")
        self.choose(w.key_combo(key), "Global")
        self.assertEqual(w.key_combo(key).property("tone"), "gold")
        # the stylesheet colours each tone from the palette
        qss = theme.stylesheet()
        muted = re.search(r'QComboBox\[tone="muted"\]\s*\{([^}]*)\}', qss)
        gold = re.search(r'QComboBox\[tone="gold"\]\s*\{([^}]*)\}', qss)
        self.assertIsNotNone(muted, "no QComboBox[tone=muted] rule")
        self.assertIsNotNone(gold, "no QComboBox[tone=gold] rule")
        self.assertIn(theme.PALETTE["dim"], muted.group(1))
        self.assertIn(theme.PALETTE["gold_hi"], gold.group(1))

    def test_open_mods_stay_open_after_a_change(self):
        d = self.open()
        w = self.open_window(d)
        self.expand(d, self.TDM)
        self.assertTrue(self.mod_item(d, self.TDM).isExpanded())
        self.choose(w.mod_combo(self.TDM), "Menu Mode")
        self.assertTrue(self.mod_item(d, self.TDM).isExpanded())
        self.assertFalse(self.mod_item(d, "Wheeler").isExpanded())

    # ---- grouping, filtering, clearing -----------------------------------------

    def test_group_by_context_with_mixed(self):
        from keybind_manager.ui.mod_contexts import ModContextsWindow

        from .helpers import bind

        binds = [
            bind(1, 10, mod="Mod G", context="Global"),
            bind(2, 11, mod="Mod P", context="Gameplay", action="Open"),
            bind(3, 12, mod="Mod P", context="Gameplay", action="Close"),
            bind(4, 13, mod="Mod Q", context="Gameplay"),
            bind(5, 14, mod="Mod Q", context="Menu Mode"),
            bind(6, 15, mod="Mod R", context="Gameplay"),
            bind(7, 16, mod="Mod R", context="Menu Mode"),
        ]
        overrides = {"binds": {}, "mods": {"Mod R": "Global"}}
        binds = [apply_overrides(b, overrides) for b in binds]
        choices = ["Global", "Gameplay", "Menu Mode"]
        known = {b.mod for b in binds}
        w = ModContextsWindow(None, "None", False)
        self.addCleanup(w.deleteLater)
        w.set_binds(binds, overrides, choices)
        w.grouping.set_value("Context")
        w.set_binds(binds, overrides, choices)
        self.settle()
        self.assertEqual(self.group_names(w), ["Global", "Gameplay", "Mixed"])
        self.assertEqual(self.mods_under(w, "Global", known), ["Mod G", "Mod R"])
        self.assertEqual(self.mods_under(w, "Mixed", known), ["Mod Q"])
        groups = view.group_mods(view.mod_rows(binds, overrides), "Context")
        top = {
            t
            for i in range(w.tree.topLevelItemCount())
            for t in self.texts(w, w.tree.topLevelItem(i))
        }
        self.assertIn(view.group_label(groups[0]), top)  # "2 mods · 2 keys"-style
        # a per-key override never moves a mod
        own = {"binds": {binds[1].stable_key: "Global"}, "mods": {"Mod R": "Global"}}
        binds = [apply_overrides(b, own) for b in binds]
        w.set_binds(binds, own, choices)
        self.settle()
        self.assertEqual(self.mods_under(w, "Gameplay", known), ["Mod P"])

    def test_overridden_only_and_filter(self):
        d = self.open()
        w = self.open_window(d)
        everything = self.mod_names(d)
        d.set_mod_override(self.TDM, "Menu Mode")
        d.set_bind_override(self.bind(d, 7).stable_key, "Global")
        self.settle()
        w.overridden_only.setChecked(True)
        self.settle()
        self.assertEqual(self.mod_names(d), sorted([self.TDM, "Wheeler"], key=str.casefold))
        w.overridden_only.setChecked(False)
        self.settle()
        self.assertEqual(self.mod_names(d), everything)
        w.filter_box.setText("toggle")
        self.settle()
        rows = view.mod_rows(d._full.binds, d._overrides, "toggle")
        self.assertEqual(self.mod_names(d), [r.mod for r in rows])
        self.assertTrue(0 < len(rows) < len(everything))
        for row in rows:
            self.expand(d, row.mod)
            self.assertEqual(self.mod_item(d, row.mod).childCount(), len(row.keys))
        w.filter_box.setText("")
        self.settle()
        self.assertEqual(self.mod_names(d), everything)

    def test_clear_all_asks_first(self):
        raw = '{"binds": {"Gone|x": "Global"}, "mods": {"Gone Mod": "Menu Mode"}}'
        d = self.open(MemoryStore({"context_overrides": raw}))
        w = self.open_window(d)
        d.set_mod_override(self.TDM, "Menu Mode")
        self.settle()
        before = json.loads(json.dumps(d._overrides))
        pills = self.pills(d)
        with unittest.mock.patch.object(
            QMessageBox, "question", return_value=QMessageBox.StandardButton.No
        ):
            w.clear_button.click()
        self.settle()
        self.assertEqual(d._overrides, before)
        self.assertEqual(self.pills(d), pills)
        with unittest.mock.patch.object(
            QMessageBox, "question", return_value=QMessageBox.StandardButton.Yes
        ):
            w.clear_button.click()
        self.settle()
        self.assertEqual(d._overrides, self.EMPTY)
        self.assertEqual(self.pills(d), ("4 conflicts · 9 binds", "19 binds"))
        self.assertEqual(w.summary.text(), "0 mods and 0 keys overridden")

    def test_close_hides_the_window(self):
        d = self.open()
        w = self.open_window(d)
        self.assertTrue(w.isVisible())
        w.close_button.click()
        self.settle()
        self.assertFalse(w.isVisible())
        self.assertTrue(d.isVisible())

    def test_group_by_and_overridden_only_persist(self):
        store = MemoryStore()
        d = self.open(store)
        w = d.contexts_window
        w.grouping.set_value("Context")
        w.overridden_only.setChecked(True)
        d.accept()
        self.assertEqual(store.data["contexts_group"], "Context")
        self.assertEqual(store.data["contexts_overridden_only"], "1")
        again = self.open(store)
        self.assertEqual(again.contexts_window.grouping.value(), "Context")
        self.assertTrue(again.contexts_window.overridden_only.isChecked())
        bogus = self.open(MemoryStore({"contexts_group": "Bogus"}))
        self.assertEqual(bogus.contexts_window.grouping.value(), "None")
        self.assertFalse(bogus.contexts_window.overridden_only.isChecked())


if __name__ == "__main__":
    unittest.main()
