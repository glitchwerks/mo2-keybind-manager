"""Native desktop contracts that survive retirement of the classic browse view."""

import dataclasses
import json
import os
import time
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
from unittest.mock import Mock, patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
try:
    from PyQt6.QtCore import Qt
    from PyQt6.QtTest import QTest
    from PyQt6.QtWidgets import (
        QApplication,
        QMessageBox,
        QPlainTextEdit,
        QPushButton,
        QStyle,
        QStyleOptionViewItem,
    )
except ImportError:
    if os.environ.get("REQUIRE_QT"):
        raise
    QApplication = None

from keybind_manager import projection, view
from keybind_manager.model import BindStatus, SetIn, Severity
from keybind_manager.opener import Opened
from keybind_manager.scanner import scan, summary, summary_with_rows
from keybind_manager.vfs import DirVfs

from .helpers import TempTree, bind
from .native_test_helpers import GOLDEN, MemoryStore, click, wait_for
from .test_plugin_defaults import BASE, plugin
from .test_save_keys import save_bytes

if QApplication is not None:
    from keybind_manager.ui import native_host, theme
    from keybind_manager.ui.viewer_key import ViewerKeyDialog

    class HostFixture(native_host.NativeHostDialog):
        """Exercise the native scan lifecycle without a browse presentation."""

        def __init__(self, *args, **kwargs):
            super().__init__(*args, **kwargs)
            self.source_notices = []
            self._build_visibility_window()
            self._build_contexts_window()
            self._restore()

        def _scanned(self, result):
            super()._scanned(result)
            self._apply_contexts()

        def _show_source_notice(self, message):
            self.source_notices.append(message)


@unittest.skipIf(QApplication is None, "PyQt6 not available")
class TestNativeControls(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def open(self, store=None, root=GOLDEN, load_order=(), **kwargs):
        host = HostFixture(
            lambda: DirVfs(root, load_order=load_order),
            "Test profile",
            store or MemoryStore(),
            **kwargs,
        )
        self.addCleanup(host.deleteLater)
        self.addCleanup(lambda: host.reject() if not host._closing else None)
        host.show()
        host.rescan()
        wait_for(lambda: not host._scan_active, "native host scan")
        self.assertIsNotNone(host.result, host._status)
        return host

    def save_browser(self, host):
        host._open_save_browser()
        browser = host._save_browser
        self.assertIsNotNone(browser)
        wait_for(lambda: not browser.loading, "save browser rows")
        return browser

    def choose_save(self, host, selected):
        before = host.result
        if selected:
            browser = self.save_browser(host)
            self.assertTrue(browser.select_path(selected))
            click(browser.use_button)
        else:
            host._select_save("")
            host.rescan()
        wait_for(lambda: host.result is not before and not host._scan_active, "saved scan")
        self.assertEqual(host.selected_save, selected)

    def visibility(self, host, tab=0):
        host._open_visibility()
        host.visibility_dialog.tabs.setCurrentIndex(tab)
        self.app.processEvents()
        return host.visibility_dialog

    def toggle_item(self, listing, name, key=Qt.Key.Key_Space if QApplication else 0):
        (item,) = listing.findItems(name, Qt.MatchFlag.MatchExactly)
        listing.setCurrentItem(item)
        QTest.keyClick(listing, key)
        self.app.processEvents()

    @staticmethod
    def conflict_owners(host, code):
        ids = summary_with_rows(host.result)[1]["conflicts"]
        return [
            row.mod
            for row in host.result.binds
            if row.id in ids and row.chord is not None and row.chord.code == code
        ]

    def test_release_two_owners(self):
        store = MemoryStore()
        host = self.open(store)
        initial = summary(host.result)
        owner = "Dynamic Animation Casting"
        self.assertCountEqual(self.conflict_owners(host, 33), [owner, "Better Control Map"])
        self.visibility(host, 1)
        self.toggle_item(host.mods, owner)
        self.assertEqual(summary(host.result).conflicts, 3)
        self.assertEqual(summary(host.result).conflict_binds, 7)
        self.assertEqual(summary(host.result).binds, 18)
        self.assertNotIn(owner, {row.mod for row in host.result.binds})
        self.assertEqual(self.conflict_owners(host, 33), [])
        self.assertEqual(store.data["excluded_mods"], owner)
        host.visibility_dialog.accept()
        host.rescan()
        wait_for(lambda: not host._scan_active, "excluded owner rescan")
        host.reject()
        again = self.open(store)
        self.assertEqual(summary(again.result).conflict_binds, 7)
        self.visibility(again, 1)
        self.toggle_item(again.mods, owner)
        self.assertEqual(summary(again.result), initial)
        self.assertEqual(store.data["excluded_mods"], "")

    def test_release_three_owners(self):
        host = self.open()
        self.visibility(host, 1)
        first, second = "Wheeler", "SmoothCam"
        owners = [first, second, "Better Third Person Selection"]
        self.assertCountEqual(self.conflict_owners(host, 259), owners)
        for owner, expected in (
            (first, owners[1:]),
            (second, []),
            (second, owners[1:]),
            (first, owners),
        ):
            with self.subTest(owner=owner, expected=expected):
                self.toggle_item(host.mods, owner)
                self.assertCountEqual(self.conflict_owners(host, 259), expected)

    def test_release_owner_across_contexts(self):
        """Stored exclusions remove an owner across every context of the analysis."""
        owner = "Better Control Map"
        store = MemoryStore({"excluded_mods": owner})
        publish = Mock()
        host = self.open(store, publish_viewer=publish)
        self.assertNotIn(owner, {row.mod for row in host.result.binds})
        with patch.object(QMessageBox, "information"):
            host._publish_viewer_snapshot()
        self.assertEqual(publish.call_args.args[3], {owner})
        self.assertIn(owner, {row.mod for row in host._full.binds})
        self.visibility(host, 1)
        self.toggle_item(host.mods, owner)
        restored = [row for row in host.result.binds if row.mod == owner]
        self.assertEqual(len(restored), 5)
        self.assertEqual({row.context for row in restored}, {"Menu Mode", "Gameplay"})
        self.assertEqual(store.data["excluded_mods"], "")

    def test_release_global_pairs(self):
        with TemporaryDirectory() as root:
            path = Path(root, "Magelight.json")
            original = b'{"hotkeys":{"KeybindManager/viewer":68}}'
            path.write_bytes(original)
            host = self.open(viewer_settings=(path, None))
            rows = [
                bind(1, 87, mod="ENB", context="Global", action="Wireframe"),
                bind(2, 87, mod="Compare"),
                bind(3, 87, mod="Debug", context="Debug overlay"),
                bind(4, 87, mod="Pick", context="Lockpicking"),
            ]
            host._scanned(dataclasses.replace(host._full, binds=rows))
            self.visibility(host)
            self.toggle_item(host.context_visibility, "Lockpicking", Qt.Key.Key_H)
            self.assertCountEqual(self.conflict_owners(host, 87), ["ENB", "Compare", "Debug"])
            self.assertEqual(summary(host.result).conflicts, 2)
            self.visibility(host, 1)
            self.toggle_item(host.mods, "Compare")
            self.assertCountEqual(self.conflict_owners(host, 87), ["ENB", "Debug"])
            self.assertEqual(summary(host.result).conflicts, 1)
            self.toggle_item(host.mods, "ENB")
            self.assertEqual(summary(host.result).conflicts, 0)
            host.visibility_dialog.accept()
            host._open_viewer_key()
            picker = host.findChild(ViewerKeyDialog)
            picker.combo.setCurrentIndex(picker.combo.findData(87))
            for label in ("ENB", "Wireframe", "Pick", "Compare", "Debug"):
                self.assertIn(label, picker.details.toPlainText())
            picker.reject()
            self.assertEqual(path.read_bytes(), original)

    def test_native_visibility_keyboard_restore_and_round_trip(self):
        store = MemoryStore({"excluded_mods": "Absent Mod"})
        host = self.open(store)
        dialog = self.visibility(host)
        self.toggle_item(host.context_visibility, "Gameplay", Qt.Key.Key_H)
        self.assertEqual(store.data["hidden_contexts"], "Gameplay")
        self.assertEqual({row.mod for row in host.result.binds}, {"Better Control Map"})
        dialog.tabs.setCurrentIndex(1)
        self.toggle_item(host.mods, "Better Control Map")
        self.assertFalse(host.result.binds)
        self.assertEqual(store.data["excluded_mods"], "Absent Mod\nBetter Control Map")
        dialog.accept()
        host.reject()
        again = self.open(store)
        self.assertFalse(again.result.binds)
        restored = self.visibility(again)
        click(restored.restore_button)
        self.assertEqual(len(again.result.binds), 19)
        self.assertEqual(store.data["hidden_contexts"], "")
        self.assertEqual(store.data["excluded_mods"], "")
        self.assertFalse(restored.restore_button.isEnabled())

    def test_release_mod_labels_clear_checkboxes(self):
        """Qt 6.7 can report a valid item rect yet overlap the actual painted text."""
        self.addCleanup(self.app.setStyleSheet, self.app.styleSheet())
        long_name = "A Long Mod Name With Multiple Words " * 3
        for sheet in ("", "QListView::indicator { left: 10px; }"):
            self.app.setStyleSheet(sheet)
            host = self.open()
            dialog = self.visibility(host, 1)
            mods = host.mods
            mods.set_mods({"ENB", long_name}, {long_name})
            for width in (view.SIDEBAR_MIN, 290):
                mods.setFixedWidth(width)
                self.app.processEvents()
                self.assertEqual(mods.width(), width)
                for row in range(mods.count()):
                    item = mods.item(row)
                    with self.subTest(sheet=sheet, width=width, name=item.text()):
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
                        self.assertGreaterEqual(ink[0] - start, round(theme.SP_XS * scale))
                        if item.text() == long_name:
                            self.assertEqual(mods.textElideMode(), Qt.TextElideMode.ElideRight)
                            self.assertLess(ink[-1], image.width() - theme.SP_XS * scale)
                            self.assertIn(long_name, item.toolTip())
            dialog.accept()
            host.reject()

    def test_native_context_overrides_reapply_round_trip_and_clear(self):
        store = MemoryStore()
        host = self.open(store)
        owner = "True Directional Movement"
        rows = [row for row in host._full.binds if row.mod == owner]
        worker = host._worker
        host.open_contexts()
        window = host.contexts_window
        combo = window.mod_combo(owner)
        index = combo.findText("Menu Mode")
        self.assertGreaterEqual(index, 0)
        combo.setCurrentIndex(index)
        combo.activated.emit(index)
        wait_for(lambda: host._overrides["mods"].get(owner) == "Menu Mode", "mod choice")
        chosen = rows[-1].stable_key
        host.set_bind_override(chosen, "Global")
        contexts = {row.stable_key: row.context for row in host._full.binds if row.mod == owner}
        self.assertEqual(contexts[chosen], "Global")
        self.assertEqual(contexts[rows[0].stable_key], "Menu Mode")
        self.assertIs(host._worker, worker)
        self.assertEqual(json.loads(store.data["context_overrides"])["binds"], {chosen: "Global"})
        host.reject()
        again = self.open(store)
        self.assertEqual(again._overrides["mods"], {owner: "Menu Mode"})
        self.assertEqual(again._overrides["binds"], {chosen: "Global"})
        again.clear_overrides()
        self.assertEqual(summary(again.result).conflict_binds, 9)
        self.assertEqual(again._overrides, {"binds": {}, "mods": {}})

    def test_save_browser_cancel_and_refresh_preserve_result_until_acceptance(self):
        files = {BASE: plugin(), "A.ess": save_bytes(33), "B.ess": save_bytes(24)}
        with TempTree(files) as root:
            a, b = (str(Path(root, name)) for name in ("A.ess", "B.ess"))
            host = self.open(root=root, load_order=("OBody.esp",), saves=lambda: [a, b])
            initial, worker = host.result, host._worker
            browser = self.save_browser(host)
            self.assertTrue(browser.select_path(a))
            browser.search.setText("B.ess")
            self.assertTrue(browser.select_path(b))
            click(browser.refresh_button)
            wait_for(lambda: not browser.loading, "refreshed saves")
            self.assertTrue(browser.select_path(b))
            self.assertIs(host.result, initial)
            self.assertIs(host._worker, worker)
            click(browser.cancel_button)
            self.assertIsNone(host._save_browser)
            self.assertEqual(host.selected_save, "")
            self.assertIs(host.result, initial)
            with patch.object(host, "rescan", wraps=host.rescan) as rescan:
                self.choose_save(host, a)
                rescan.assert_called_once_with()
            browser = self.save_browser(host)
            self.assertEqual(browser.save_list.currentItem().data(0, Qt.ItemDataRole.UserRole), a)
            self.assertTrue(browser.select_path(b))
            click(browser.cancel_button)
            self.assertEqual(host.selected_save, a)

    def test_saved_assignment_and_clear_keep_winning_provenance(self):
        files = {
            BASE: plugin(),
            "assigned.ess": save_bytes(24),
            "cleared.ess": save_bytes(-1),
            "mods/Map/Interface/Controls/PC/controlmap.txt": "Jump\t0x39\t0xff\t0xff\t1\t0\t0\t0x8\n",
        }
        with TempTree(files) as root:
            assigned, cleared = (str(Path(root, name)) for name in ("assigned.ess", "cleared.ess"))
            host = self.open(
                root=root, load_order=("OBody.esp",), saves=lambda: [assigned, cleared]
            )
            for path, status in ((assigned, BindStatus.SET_IN_GAME), (cleared, BindStatus.UNBOUND)):
                self.choose_save(host, path)
                row = next(row for row in host.result.binds if row.mod == "OBody Next Generation")
                self.assertEqual(row.status, status)
                self.assertEqual(row.source.set_in, SetIn.SAVE)
                self.assertTrue(any(layer.set_in is SetIn.PLUGIN_DEFAULT for layer in row.layers))
                data = projection.payload(host._full, "Test profile", 1, save=path)
                projected_row = next(r for r in data["rows"] if r["id"] == row.id)
                self.assertEqual(projected_row["status"], status.value)
                self.assertEqual(projected_row["source"]["setIn"], "Save game")
                self.assertEqual(data["snapshot"]["coverage"]["saved"], 1)
            self.assertIsNone(row.chord)
            self.choose_save(host, "")
            self.assertFalse(any(row.source.set_in is SetIn.SAVE for row in host.result.binds))

    def test_release_assumed_overlap(self):
        files = {
            BASE: plugin(),
            "sample.ess": save_bytes(24),
            "mods/Map/Interface/Controls/PC/controlmap.txt": "Jump\t0x39\t0xff\t0xff\t1\t0\t0\t0x8\n",
            "mods/OAR/SKSE/Plugins/OpenAnimationReplacer.ini": "[UI]\nbEnableUI = true\nuToggleUIKey = 24\nuToggleUIKeyShift = 1\n"
            "uToggleUIKeyCtrl = 0\nuToggleUIKeyAlt = 0\n",
        }
        with TempTree(files) as root:
            path = str(Path(root, "sample.ess"))
            host = self.open(root=root, load_order=("OBody.esp",), saves=lambda: [path])
            owner = "OBody Next Generation"
            baseline = summary(host.result)
            host._assumed_defaults_changed(True)
            self.assertEqual(summary(host.result), baseline)
            self.assertEqual(sum(f.severity is Severity.ASSUMED for f in host.result.findings), 1)
            self.visibility(host, 1)
            self.toggle_item(host.mods, owner)
            self.assertFalse(any(f.severity is Severity.ASSUMED for f in host.result.findings))
            self.toggle_item(host.mods, owner)
            self.assertTrue(any(f.severity is Severity.ASSUMED for f in host.result.findings))
            host.visibility_dialog.accept()
            self.choose_save(host, path)
            row = next(b for b in host.result.binds if b.mod == owner)
            self.assertEqual(row.source.set_in, SetIn.SAVE)
            self.assertEqual([f.severity for f in host.result.by_bind[row.id]], [Severity.OVERLAP])
            self.assertFalse(any(f.severity is Severity.ASSUMED for f in host.result.findings))
            self.choose_save(host, "")
            self.assertEqual(summary(host.result), baseline)
            self.assertEqual(sum(f.severity is Severity.ASSUMED for f in host.result.findings), 1)

    def test_publish_requires_rescan_when_selected_file_changes(self):
        published, changed = Mock(), Mock()
        with TempTree({BASE: plugin(), "Hero.ess": save_bytes(33)}) as root:
            path = str(Path(root, "Hero.ess"))
            paths = [path]
            host = self.open(
                root=root,
                load_order=("OBody.esp",),
                saves=lambda: paths,
                publish_viewer=published,
                viewer_selection_changed=changed,
            )
            self.choose_save(host, path)
            with open(path, "ab") as file:
                file.write(b"changed")
            with patch.object(QMessageBox, "warning") as warning:
                host._publish_viewer_snapshot()
            warning.assert_called_once()
            self.assertIn("Rescan", warning.call_args.args[-1])
            published.assert_not_called()
            changed.assert_called_with(path)
            self.assertIsNone(host._scan_save_revision)
            paths.clear()
            host.rescan()
            wait_for(lambda: not host._scan_active, "missing selected save rescan")
            changed.assert_called_with("")
            self.assertFalse(host.selected_save)

    def test_publish_invalidates_when_file_changes_inside_callback(self):
        with TempTree({BASE: plugin(), "Hero.ess": save_bytes(33)}) as root:
            path = str(Path(root, "Hero.ess"))
            changed = Mock()

            def publish(*args, **kwargs):
                with open(path, "ab") as file:
                    file.write(b"changed")
                raise ValueError("Selected save changed. Rescan first.")

            host = self.open(
                root=root,
                load_order=("OBody.esp",),
                saves=lambda: [path],
                publish_viewer=publish,
                viewer_selection_changed=changed,
            )
            self.choose_save(host, path)
            with patch.object(QMessageBox, "warning") as warning:
                host._publish_viewer_snapshot()
            warning.assert_called_once()
            self.assertEqual(changed.call_count, 2)
            changed.assert_called_with(path)
            self.assertIsNone(host._scan_save_revision)

    def test_assumed_defaults_publication_survives_launch_before_close(self):
        from .test_viewer import Organizer, plugin_tools

        with TemporaryDirectory() as root:
            organizer = Organizer()
            organizer.root = Path(root)
            organizer.profile = "Test profile"
            tool = plugin_tools.KeybindManagerTool()
            tool.init(organizer)
            store = plugin_tools._PersistentStore(organizer, tool.name())

            def publish(*args, **kwargs):
                tool._publish_viewer_snapshot(organizer.profile, *args, **kwargs)

            host = self.open(store, publish_viewer=publish)
            target = organizer.root / "SKSE/Plugins/KeybindManager/projection.json"
            with (
                patch.object(QMessageBox, "information"),
                patch("keybind_manager.vfs.OrganizerVfs", return_value=DirVfs(GOLDEN)),
            ):
                for assumed in (True, False):
                    host._assumed_defaults_changed(assumed)
                    host._publish_viewer_snapshot()
                    published = json.loads(target.read_bytes())
                    self.assertEqual(published["assumeDefaults"], assumed)
                    self.assertTrue(organizer.launch("skse64_loader.exe"))
                    refreshed = json.loads(target.read_bytes())
                    self.assertNotEqual(refreshed["publicationId"], published["publicationId"])
                    self.assertEqual(refreshed["assumeDefaults"], assumed)
                    self.assertEqual(store.get("assume_defaults"), "1" if assumed else "")
                    self.assertFalse(host._closing)

    def test_unavailable_save_directory_still_scans_and_displays_warning(self):
        def denied():
            raise PermissionError("saves unavailable")

        host = self.open(saves=denied)
        self.assertEqual(len(host.result.binds), 19)
        self.assertIn("Unable to list saves for this profile.", host.result.warnings)
        with patch.object(native_host.QMessageBox, "exec") as execute:
            host._show_warnings()
        execute.assert_called_once()
        warning = host.findChild(native_host.QMessageBox)
        self.assertIn("Unable to list saves", warning.detailedText())
        host._show_details()
        self.assertEqual(host.details_box.windowTitle(), "Known limits")
        self.assertTrue(host.details_box.findChild(QPlainTextEdit).isReadOnly())
        host.details_box.reject()
        browser = self.save_browser(host)
        self.assertEqual(browser.save_list.topLevelItemCount(), 0)
        self.assertTrue(browser.status.text())
        self.assertFalse(browser.use_button.isEnabled())
        self.assertTrue(browser.refresh_button.isEnabled())
        click(browser.cancel_button)

    def test_native_viewer_key_checks_hidden_rows_and_requires_explicit_save(self):
        with TemporaryDirectory() as root:
            path = Path(root, "Magelight.json")
            host = self.open(
                MemoryStore({"excluded_mods": "Immersive HUD"}), viewer_settings=(path, None)
            )
            host.set_hidden({"Gameplay"})
            self.assertNotIn("Immersive HUD", {row.mod for row in host.result.binds})
            host._open_viewer_key()
            picker = host.findChild(ViewerKeyDialog)
            self.assertTrue(picker.isVisible())
            picker.combo.setCurrentIndex(picker.combo.findData(0x22))
            self.assertIn("Toggle HUD", picker.details.toPlainText())
            self.assertIn("LShift + G", picker.details.toPlainText())
            self.assertFalse(path.exists())
            picker.combo.setCurrentIndex(picker.combo.findData(0xC9))
            self.assertFalse(picker.save_button.isEnabled())
            picker.combo.setCurrentIndex(picker.combo.findData(0x44))
            click(picker.save_button)
            self.assertEqual(json.loads(path.read_bytes())["hotkeys"]["KeybindManager/viewer"], 68)

    def test_native_viewer_capture_rejects_chords_and_never_saves_implicitly(self):
        with TemporaryDirectory() as root:
            path = Path(root, "Magelight.json")
            host = self.open(viewer_settings=(path, None))
            host._open_viewer_key()
            picker = host.findChild(ViewerKeyDialog)
            capture = picker.findChild(QPushButton, "captureKey")
            self.assertIsNotNone(capture)
            capture.click()
            QTest.keyClick(capture, Qt.Key.Key_G, Qt.KeyboardModifier.ControlModifier)
            self.assertIn("one key", picker.status.text())
            self.assertEqual(picker.combo.currentData(), 0x57)
            self.assertFalse(path.exists())
            QTest.keyClick(capture, Qt.Key.Key_Escape)
            self.assertTrue(picker.isVisible())
            capture.click()
            QTest.keyClick(capture, Qt.Key.Key_G)
            self.assertEqual(picker.combo.currentData(), 34)
            self.assertFalse(path.exists())
            picker.reject()

    def test_native_sources_open_line_fallback_and_binary_protection(self):
        opener = Mock(return_value=Opened(True, "VS Code"))
        host = self.open(open_at=opener, editor_command="ed {path}")
        row = next(row for row in host.result.binds if row.source.line and row.source.real_path)
        with patch.object(native_host.QDesktopServices, "openUrl") as url:
            host._open(row)
            opener.assert_called_once_with(row.source.real_path, row.source.line, "ed {path}")
            url.assert_not_called()
            self.assertIn(f"at line {row.source.line}", host.source_notices[-1])
            opener.return_value = Opened(False, "")
            host._open(row)
            url.assert_called_once()
            self.assertEqual(
                os.path.normpath(url.call_args.args[0].toLocalFile()),
                os.path.normpath(row.source.real_path),
            )
            self.assertIn("Opened in the default app", host.source_notices[-1])
            opener.reset_mock()
            with TempTree({BASE: plugin()}) as root:
                result = scan(DirVfs(root, load_order=("OBody.esp",)))
                (binary,) = [row for row in result.binds if row.mod == "OBody Next Generation"]
                self.assertFalse(binary.source.can_open)
                host._open(binary)
                opener.assert_not_called()

    def test_native_copy_and_show_folder_resolve_real_source(self):
        host = self.open()
        source = next(row.source for row in host.result.binds if row.source.real_path)
        with patch.object(native_host.QGuiApplication, "clipboard") as clipboard:
            host._copy_source_path(source)
            clipboard.return_value.setText.assert_called_once_with(source.real_path)
        with (
            patch.object(native_host, "sys") as system,
            patch.object(native_host.subprocess, "Popen") as launch,
            patch.object(native_host.QDesktopServices, "openUrl") as url,
        ):
            system.platform = "win32"
            host._show_source_folder(source)
            launch.assert_called_once_with(
                ["explorer", "/select,", os.path.normpath(source.real_path)]
            )
            url.assert_not_called()
            system.platform = "linux"
            host._show_source_folder(source)
            folder = url.call_args.args[0].toLocalFile()
            self.assertEqual(
                os.path.normpath(folder), os.path.dirname(os.path.normpath(source.real_path))
            )

    def test_native_worker_close_does_not_block_or_destroy_running_scan(self):
        host = self.open()
        entered, release = Event(), Event()

        def slow_scan(snap, **kwargs):
            entered.set()
            release.wait(5)
            return scan(snap, **kwargs)

        with patch.object(native_host, "scan", slow_scan):
            try:
                host.rescan()
                wait_for(entered.is_set, "worker entry")
                worker = host._worker
                started = time.monotonic()
                host.reject()
                self.assertLess(time.monotonic() - started, 1)
                self.assertIn(worker, native_host._ORPHANS)
            finally:
                release.set()
            self.assertTrue(worker.wait(5000))
            wait_for(lambda: worker not in native_host._ORPHANS, "orphan worker cleanup")

    def test_save_and_rescan_wait_for_worker_exit_after_success_or_failure(self):
        for failed in (False, True):
            with self.subTest(failed=failed):
                host = self.open(saves=lambda: [])
                reported, release = Event(), Event()

                class SlowExitWorker(native_host.ScanWorker):
                    def run(self):
                        if failed:
                            self.failed.emit("scan error")
                        else:
                            super().run()
                        reported.set()
                        release.wait(5)

                with patch.object(native_host, "ScanWorker", SlowExitWorker):
                    try:
                        host.rescan()
                        worker = host._worker
                        wait_for(reported.is_set, "result delivered before worker exit")
                        self.app.processEvents()
                        self.assertTrue(host._scan_active)
                        self.assertEqual("scan error" in host._status, failed)
                        host.rescan()
                        self.assertIs(host._worker, worker)
                        host._open_save_browser()
                        self.assertIsNone(host._save_browser)
                    finally:
                        release.set()
                    self.assertTrue(worker.wait(5000))
                    wait_for(lambda: not host._scan_active, "worker exit")
                browser = self.save_browser(host)
                browser.reject()

    def test_scan_failure_recovers_without_reconstructing_native_controls(self):
        host = self.open()
        initial = host.result
        dialog = host.visibility_dialog
        with patch.object(host, "_vfs_source", side_effect=RuntimeError("organizer gone")):
            host.rescan()
        self.assertIn("organizer gone", host._status)
        self.assertFalse(host._scan_active)
        self.assertIs(host.result, initial)
        host.rescan()
        wait_for(lambda: not host._scan_active, "native retry")
        self.assertEqual(host._status, "")
        self.assertIsNot(host.result, initial)
        self.assertIs(host.visibility_dialog, dialog)

    def test_native_title_geometry_and_settings_restore(self):
        store = MemoryStore({"assume_defaults": "1"})
        with patch.object(native_host, "read_build", return_value="abc1234"):
            host = self.open(store, version="2.0.0")
        self.assertEqual(host.windowTitle(), "Keybind Manager 2.0.0 · abc1234")
        self.assertTrue(host.assumes_defaults)
        host.resize(640, 480)
        host.contexts_window.overridden_only.setChecked(True)
        host.set_hidden({"Gameplay"})
        host.reject()
        self.assertTrue(store.data["geometry"])
        self.assertEqual(store.data["contexts_overridden_only"], "1")
        again = self.open(store)
        self.assertEqual(again.size().width(), 640)
        self.assertEqual(again.size().height(), 480)
        self.assertTrue(again.contexts_window.overridden_only.isChecked())
        self.assertEqual(again._hidden, {"Gameplay"})
        self.assertEqual(self.app.styleSheet(), "")
