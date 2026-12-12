"""The dialog offscreen over the golden fixture; skipped without PyQt6."""
import os
import time
import unittest
import unittest.mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
try:
    from PyQt6.QtCore import QModelIndex, QPoint, Qt
    from PyQt6.QtTest import QTest
    from PyQt6.QtWidgets import QApplication, QPlainTextEdit

    from keybind_manager.ui.bind_model import ID_ROLE, KIND_ROLE
    from keybind_manager.ui.dialog import KeybindDialog, show_once
    from keybind_manager.ui.widgets import JumpRow
except ImportError:          # no PyQt6, or no Qt platform libraries
    if os.environ.get("REQUIRE_QT"):
        raise
    QApplication = None

from keybind_manager.scanner import scan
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


@unittest.skipIf(QApplication is None, "PyQt6 not available")
class TestDialog(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def open(self, store=None, **kwargs):
        dialog = KeybindDialog(lambda: DirVfs(GOLDEN), "Test profile", store or MemoryStore(),
                               **kwargs)
        self.addCleanup(dialog.deleteLater)
        self.addCleanup(dialog.reject)
        deadline = time.monotonic() + 10
        while dialog.result is None and time.monotonic() < deadline:
            self.app.processEvents()             # the first scan starts from the event loop
            if dialog._worker is not None:
                dialog._worker.wait(50)
        self.assertIsNotNone(dialog.result)
        return dialog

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

    def test_pills_match_the_mockup(self):
        d = self.open()
        texts = [p.text() for p in d.pills.values()]
        self.assertEqual(texts, ["19 binds", "4 conflicts · 9 binds", "1 overlap warnings",
                                 "12 sources", "1 modifier warnings", "1 unbound · 1 unpaired"])

    def test_grouped_by_key_conflicts_first(self):
        d = self.open()
        rows = self.rows(d)
        headers = [t for k, t in rows if k == "group"]
        self.assertEqual(headers[0], "F (Keyboard)")
        self.assertEqual(sum(k == "bind" for k, _ in rows), 19)
        self.assertTrue(d.tree.isFirstColumnSpanned(0, d.tree.rootIndex()))
        self.assertEqual(d.tree.currentIndex().data(KIND_ROLE), "bind")   # first bind selected

    def test_filter_keeps_only_headers_with_matches(self):
        d = self.open()
        d.filter_box.setText("shift g")
        d._refresh()
        self.assertEqual(self.rows(d), [("group", "G (Keyboard)"),
                                        ("bind", "Open Animation Replacer")])
        d.filter_box.setText("no such key")
        d._refresh()
        self.assertIs(d.stack.currentWidget(), d.message)
        self.assertEqual(d.message.text(), "No binds match this filter.")

    def test_conflicts_only_and_group_none(self):
        d = self.open()
        d.conflicts_only.setChecked(True)
        d.grouping.buttons["None"].click()
        rows = self.rows(d)
        self.assertTrue(all(k == "bind" for k, _ in rows))
        self.assertEqual(len(rows), 12)
        self.assertEqual(d.pills["binds"].text(), "19 binds")    # pills count the whole scan

    def test_hiding_a_context_drops_its_rows_pills_and_conflicts(self):
        store = MemoryStore()
        d = self.open(store)
        self.assertEqual(list(d.context_boxes), ["Gameplay", "Menu Mode"])
        self.assertEqual(d.context_btn.text(), "Contexts: all")
        d.context_boxes["Gameplay"].setChecked(False)
        self.assertEqual(d.context_btn.text(), "Contexts: 1 hidden")
        self.assertEqual([t for k, t in self.rows(d) if k == "bind"], ["Better Control Map"])
        self.assertEqual(d.pills["binds"].text(), "1 binds")
        self.assertEqual(d.pills["conflicts"].text(), "0 conflicts · 0 binds")
        d.accept()
        self.assertEqual(store.data["hidden_contexts"], "Gameplay")
        again = self.open(store)
        self.assertFalse(again.context_boxes["Gameplay"].isChecked())
        self.assertEqual(again.pills["binds"].text(), "1 binds")
        again.context_menu.actions()[0].trigger()          # Show all contexts
        self.assertTrue(again.context_boxes["Gameplay"].isChecked())
        self.assertEqual(again.pills["binds"].text(), "19 binds")

    def test_context_tabs_filter_to_one_context(self):
        store = MemoryStore()
        d = self.open(store)
        tabs = [d.tabs.tabText(i) for i in range(d.tabs.count())]
        self.assertEqual(tabs, ["All  19", "Gameplay  18", "Menu Mode  1"])
        self.assertFalse(d.tabs.tabIcon(0).isNull())        # All has conflicts
        self.assertTrue(d.tabs.tabIcon(2).isNull())         # Menu Mode has none
        d.select_tab("Menu Mode")
        self.assertEqual([t for k, t in self.rows(d) if k == "bind"], ["Better Control Map"])
        self.assertEqual(d.pills["binds"].text(), "19 binds")   # pills count every context
        d.accept()
        self.assertEqual(store.data["context_tab"], "Menu Mode")
        again = self.open(store)
        self.assertEqual(again.current_tab(), "Menu Mode")
        again.context_boxes["Menu Mode"].setChecked(False)     # hiding it drops its tab
        self.assertEqual(again.current_tab(), "All")
        self.assertEqual(again.tabs.count(), 2)

    def test_footer_is_one_line_with_details_in_a_window(self):
        d = self.open()
        self.assertFalse(d.footer_text.wordWrap())
        d.details_btn.click()
        self.assertTrue(d.details_box.isVisible())
        self.assertIn("save games", d.details_box.findChild(QPlainTextEdit).toPlainText())
        d.details_box.accept()

    def test_show_once_is_modeless_and_reuses_the_open_dialog(self):
        made = []

        def make():
            made.append(KeybindDialog(lambda: DirVfs(GOLDEN), "P", MemoryStore()))
            return made[-1]

        first = show_once("P", make)
        self.assertTrue(first.isVisible())
        self.assertFalse(first.isModal())
        self.assertIs(show_once("P", make), first)            # reopened: same window
        other = show_once("Q", make)                           # another profile: a new one
        self.assertIsNot(other, first)
        self.assertFalse(first.isVisible())
        other.reject()
        self.assertIsNot(show_once("Q", make), other)          # closed: made again
        self.assertEqual(len(made), 3)
        made[-1].reject()

    def test_modifier_warning_tooltip_and_jump(self):
        d = self.open()
        sprint = next(b for b in d.result.binds if b.action == "Sprint")
        row = d._find_row(sprint.id)
        tip = row.siblingAtColumn(1).data(Qt.ItemDataRole.ToolTipRole)
        self.assertIn("Also the modifier in:", tip)
        d.tree.setCurrentIndex(row)
        rows = d.detail.findChildren(JumpRow)
        self.assertEqual(len(rows), 2)
        d.filter_box.setText("sprint")                 # the combo is filtered out...
        d._refresh()
        rows = d.detail.findChildren(JumpRow)
        rows[0].clicked.emit()                                # ...so the jump clears the filter
        self.assertEqual(d.filter_box.text(), "")
        self.assertIn(d._current().action, ("Toggle on-screen display", "Open UI"))

    def test_selection_fills_the_detail_pane(self):
        d = self.open()
        target = next(b for b in d.result.binds if b.action == "Open UI")
        d.tree.setCurrentIndex(d._find_row(target.id))
        self.assertEqual(d.detail.action.text(), "Open UI")
        self.assertEqual(d.detail.path.text(), target.source.real_path)
        self.assertTrue(d.detail.open_btn.isEnabled())
        d._copy_path()
        self.assertEqual(QApplication.clipboard().text(), target.source.real_path)

    def test_one_gesture_opens_once(self):
        d = self.open()
        opened = []
        d._open = opened.append
        idx = d.tree.currentIndex()
        open_cell = idx.siblingAtColumn(7)
        d.tree.clicked.emit(open_cell)           # a double-click on the open icon:
        d.tree.activated.emit(open_cell)         # click, then activated
        d.tree.activated.emit(idx.siblingAtColumn(2))   # double-click or Enter elsewhere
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

    def test_open_uses_the_editor_at_the_line(self):
        from keybind_manager.opener import Opened
        d, target, calls = self._open_target(Opened(True, "VS Code"))
        with unittest.mock.patch("keybind_manager.ui.dialog.QDesktopServices.openUrl") as url:
            d._open(target)
        url.assert_not_called()
        self.assertEqual(calls, [(target.source.real_path, target.source.line, "ed {path}")])
        self.assertEqual(d.detail.notice.text(),
                         f"Opened in VS Code at line {target.source.line}.")

    def test_open_falls_back_to_the_default_app(self):
        from keybind_manager.opener import Opened
        d, target, _ = self._open_target(Opened(False, ""))
        with unittest.mock.patch("keybind_manager.ui.dialog.QDesktopServices.openUrl") as url:
            d._open(target)
        url.assert_called_once()
        self.assertEqual(d.detail.notice.text(),
                         f"VS Code not found. Opened in the default app; look for "
                         f"{target.source.setting} on line {target.source.line}.")

    def test_selection_survives_a_refilter(self):
        d = self.open()
        target = next(b for b in d.result.binds if b.action == "Sprint")
        d.tree.setCurrentIndex(d._find_row(target.id))
        d.grouping.buttons["Mod"].click()
        self.assertEqual(d.tree.currentIndex().data(ID_ROLE), target.id)

    def test_header_click_sorts_and_toggles(self):
        d = self.open()
        d.grouping.buttons["None"].click()
        d._sort_clicked(2)
        mods = [t for _, t in self.rows(d)]
        self.assertGreater(len(set(mods)), 1)
        self.assertEqual(mods, sorted(mods, key=str.casefold))
        d._sort_clicked(2)
        mods = [t for _, t in self.rows(d)]
        self.assertEqual(mods, sorted(mods, key=str.casefold, reverse=True))
        self.assertEqual(d.model.headerData(2, Qt.Orientation.Horizontal), "Mod ▼")

    def test_header_filter_hides_values_and_marks_the_column(self):
        d = self.open()
        d.grouping.buttons["None"].click()
        menu = d.column_filter_menu(5)                  # Source
        self.assertEqual([i.data(Qt.ItemDataRole.UserRole) for i in menu.items()],
                         ["controlmap.txt", "MCM hotkey", "MCM keymap", "SKSE plugin"])
        menu.items()[0].setCheckState(Qt.CheckState.Unchecked)
        self.assertEqual(len(self.rows(d)), 14)
        self.assertEqual(d.tree.header().active, {5})
        # The Mod list now offers only mods left by the Source filter.
        mods = [i.data(Qt.ItemDataRole.UserRole) for i in d.column_filter_menu(2).items()]
        self.assertNotIn("Better Control Map", mods)
        # Search narrows the list; Select all then acts on the matches only.
        menu.search.setText("mcm")
        menu.all_box.click()                            # uncheck both MCM sources
        self.assertEqual(d._excluded["source"],
                         frozenset({"controlmap.txt", "MCM hotkey", "MCM keymap"}))
        self.assertEqual(len(self.rows(d)), 6)
        menu.clear()
        self.assertEqual(d._excluded, {})
        self.assertEqual(d.tree.header().active, set())
        self.assertEqual(len(self.rows(d)), 19)

    def test_clear_filter_drops_values_missing_from_the_list(self):
        d = self.open()
        d.set_column_filter("source", frozenset({"controlmap.txt"}))
        d.filter_box.setText("wheeler")
        d._refresh()
        menu = d.column_filter_menu(5)
        self.assertNotIn("controlmap.txt",
                         [i.data(Qt.ItemDataRole.UserRole) for i in menu.items()])
        menu.clear()
        self.assertEqual(d._excluded, {})

    def test_excluding_everything_keeps_the_header_to_undo_it(self):
        d = self.open()
        menu = d.column_filter_menu(6)                  # Set in
        menu.all_box.click()
        self.assertIs(d.stack.currentWidget(), d.tree)
        self.assertEqual(self.rows(d), [])

    def test_funnel_click_opens_the_filter_not_the_sort(self):
        d = self.open()
        header = d.tree.header()
        d.resize(1400, 800)
        d.show()
        self.app.processEvents()
        opened = []
        header.filter_clicked.disconnect()
        header.filter_clicked.connect(opened.append)
        QTest.mouseClick(header.viewport(), Qt.MouseButton.LeftButton,
                         pos=header.funnel_rect(2).center())
        self.assertEqual(opened, [2])
        self.assertEqual(d._sort_col, "key")
        QTest.mouseClick(header.viewport(), Qt.MouseButton.LeftButton,
                         pos=header.funnel_rect(2).center() - QPoint(60, 0))
        self.assertEqual(d._sort_col, "mod")

    def test_jump_clears_header_filters(self):
        d = self.open()
        target = next(b for b in d.result.binds if b.mod == "Wheeler")
        d.set_column_filter("mod", frozenset({"Wheeler"}))
        d.jump_to(target.id)
        self.assertEqual(d._excluded, {})
        self.assertEqual(d.tree.currentIndex().data(ID_ROLE), target.id)

    def test_choices_persist_and_theme_stays_in_the_dialog(self):
        store = MemoryStore()
        d = self.open(store)
        d.grouping.buttons["Mod"].click()
        d.accept()
        self.assertEqual(store.data["group_by"], "Mod")
        self.assertTrue(store.data["geometry"])
        self.assertEqual(self.app.styleSheet(), "")
        again = self.open(store)
        self.assertEqual(again.grouping.value(), "Mod")

    def test_closing_mid_scan_does_not_block(self):
        from threading import Event

        from keybind_manager.ui import dialog as dialog_module
        release = Event()

        class SlowParser:
            name = "Slow"

            def parse(self, vfs):
                from keybind_manager.model import ParseResult
                release.wait(5)
                return ParseResult()

        d = self.open()
        def slow_scan(snap):
            return scan(snap, parsers=[SlowParser()])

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

    def test_scan_failure_is_shown_not_raised(self):
        def broken():
            raise RuntimeError("organizer gone")
        d = KeybindDialog(broken, "Test profile", MemoryStore())
        self.addCleanup(d.deleteLater)
        self.app.processEvents()
        self.assertIn("organizer gone", d.message.text())
        self.assertTrue(d.rescan_btn.isEnabled())


@unittest.skipIf(QApplication is None, "PyQt6 not available")
class TestDialogTitle(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def title(self, build, **kwargs):
        # Patch the source and any name the dialog module may have imported.
        with unittest.mock.patch("keybind_manager.build_info.read_build",
                                 return_value=build), \
                unittest.mock.patch("keybind_manager.ui.dialog.read_build",
                                    return_value=build, create=True):
            d = KeybindDialog(lambda: DirVfs(GOLDEN), "Test profile",
                              MemoryStore(), **kwargs)
        self.addCleanup(d.deleteLater)
        self.addCleanup(d.reject)
        return d.windowTitle()

    def test_title_without_build_or_version(self):
        self.assertEqual(self.title(None), "Keybind Manager")

    def test_title_with_build(self):
        self.assertEqual(self.title("abc1234"),
                         "Keybind Manager · abc1234")

    def test_title_with_version(self):
        self.assertEqual(self.title(None, version="1.0.0"),
                         "Keybind Manager 1.0.0")

    def test_title_with_version_and_build(self):
        self.assertEqual(self.title("abc1234", version="1.0.0"),
                         "Keybind Manager 1.0.0 · abc1234")


if __name__ == "__main__":
    unittest.main()
