"""The dialog offscreen over the golden fixture; skipped without PyQt6."""
import os
import time
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
try:
    from PyQt6.QtCore import Qt
    from PyQt6.QtWidgets import QApplication

    from keybind_manager.ui.bind_model import ID_ROLE, KIND_ROLE
    from keybind_manager.ui.dialog import KeybindDialog
except ImportError:          # no PyQt6, or no Qt platform libraries
    if os.environ.get("REQUIRE_QT"):
        raise
    QApplication = None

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

    def open(self, store=None):
        dialog = KeybindDialog(lambda: DirVfs(GOLDEN), "Test profile", store or MemoryStore())
        self.addCleanup(dialog.deleteLater)
        self.addCleanup(dialog.reject)           # waits for a running worker
        deadline = time.monotonic() + 10
        while dialog.result is None and time.monotonic() < deadline:
            self.app.processEvents()             # the first scan starts from the event loop
            if dialog._worker is not None:
                dialog._worker.wait(50)
        self.assertIsNotNone(dialog.result)
        return dialog

    def rows(self, dialog):
        """[(kind, text)] top to bottom, children under their header."""
        out = []
        model = dialog.model
        for r in range(model.rowCount()):
            idx = model.index(r, 0)
            out.append((idx.data(KIND_ROLE), idx.data()))
            for c in range(model.rowCount(idx)):
                child = model.index(c, 2, idx)
                out.append((child.data(KIND_ROLE), child.data()))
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
        self.assertEqual(mods, sorted(mods, key=str.casefold))
        d._sort_clicked(2)
        mods = [t for _, t in self.rows(d)]
        self.assertEqual(mods, sorted(mods, key=str.casefold, reverse=True))
        self.assertEqual(d.model.headerData(2, Qt.Orientation.Horizontal), "Mod ▼")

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

    def test_scan_failure_is_shown_not_raised(self):
        def broken():
            raise RuntimeError("organizer gone")
        d = KeybindDialog(broken, "Test profile", MemoryStore())
        self.addCleanup(d.deleteLater)
        self.app.processEvents()
        self.assertIn("organizer gone", d.message.text())
        self.assertTrue(d.rescan_btn.isEnabled())


if __name__ == "__main__":
    unittest.main()
