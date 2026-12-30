"""Test scope selection, reusable filter controls and visibility settings."""

import os
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
try:
    from PyQt6.QtCore import Qt
    from PyQt6.QtTest import QTest
    from PyQt6.QtWidgets import QApplication, QVBoxLayout, QWidget
except ImportError:
    if os.environ.get("REQUIRE_QT"):
        raise
    QApplication = None

from keybind_manager import view


@unittest.skipIf(QApplication is None, "PyQt6 not available")
class TestScopeAndFilters(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.rows = [
            view.TreeRow("all", "All", None, 4, 0),
            view.TreeRow("context", "Gameplay", None, 3, 0),
            view.TreeRow("mod", "Gameplay", "Alpha", 1, 0),
            view.TreeRow("mod", "Gameplay", "Beta", 1, 0),
            view.TreeRow("mod", "Gameplay", "Alpine", 1, 0),
            view.TreeRow("context", "Menu", None, 1, 0),
            view.TreeRow("mod", "Menu", "Hidden", 1, 0),
        ]

    def scope(self):
        from keybind_manager.ui.filter_panel import ScopePane
        from keybind_manager.ui.sidebar import ContextSidebar

        sidebar = ContextSidebar(allow_visibility=False)
        pane = ScopePane(sidebar)
        self.addCleanup(pane.deleteLater)
        sidebar.set_rows(self.rows)
        return pane, sidebar

    def index(self, sidebar, key):
        from keybind_manager.ui.sidebar import ROW_ROLE

        return next(index for index in sidebar._indexes() if index.data(ROW_ROLE).key == key)

    def picker_keys(self, sidebar):
        from keybind_manager.ui.sidebar import ROW_ROLE

        return [
            index.data(ROW_ROLE).key
            for index in sidebar._indexes()
            if not sidebar.isRowHidden(index.row(), index.parent())
        ]

    def test_scope_disables_hiding_and_omits_hidden_rows(self):
        from keybind_manager.ui.sidebar import ContextSidebar

        sidebar = ContextSidebar(allow_visibility=False)
        self.addCleanup(sidebar.deleteLater)
        rows = [
            view.TreeRow("all", "All", None, 0, 0),
            view.TreeRow("context", "Menu", None, 1, 0, hidden=True),
            view.TreeRow("mod", "Menu", "Hidden", 1, 0, hidden=True),
        ]
        sidebar.set_rows(rows)
        self.assertEqual(self.picker_keys(sidebar), [view.ALL_KEY])
        sidebar.set_rows(self.rows)
        sidebar.set_current_key(("Gameplay", None))
        requests = []
        sidebar.hide_requested.connect(requests.append)
        QTest.keyClick(sidebar, Qt.Key.Key_H)
        self.assertEqual(requests, [])

    def test_picker_search_preserves_selection_and_folds(self):
        pane, sidebar = self.scope()
        sidebar.select(("Gameplay", "Beta"))
        selection = sidebar.selection
        parent = self.index(sidebar, ("Gameplay", None))
        sidebar.setExpanded(parent, False)
        pane.search.setText("alpha")
        self.assertTrue(sidebar.isExpanded(parent))
        self.assertEqual(
            self.picker_keys(sidebar), [view.ALL_KEY, ("Gameplay", None), ("Gameplay", "Alpha")]
        )
        self.assertEqual(sidebar.selection, selection)
        pane.search.setText("Menu")
        self.assertIn(("Menu", "Hidden"), self.picker_keys(sidebar))
        pane.search.clear()
        self.assertFalse(sidebar.isExpanded(parent))
        self.assertEqual(sidebar.selection, selection)

    def test_scope_range_only_includes_search_matches(self):
        pane, sidebar = self.scope()
        pane.search.setText("al")
        sidebar.select(("Gameplay", "Alpha"))
        sidebar.select(("Gameplay", "Alpine"), shift=True)
        self.assertEqual(
            sidebar.selection.mods,
            frozenset({("Gameplay", "Alpha"), ("Gameplay", "Alpine")}),
        )
        pane.search.setText("alpha")
        sidebar.select(("Gameplay", None), shift=True)
        self.assertEqual(sidebar.selection.mods, frozenset({("Gameplay", "Alpha")}))
        sidebar.select(("Gameplay", None))
        sidebar.select(("Gameplay", "Alpha"), ctrl=True)
        self.assertEqual(
            sidebar.selection.mods, frozenset({("Gameplay", "Beta"), ("Gameplay", "Alpine")})
        )

    def test_scope_restores_a_hidden_context_with_its_previous_fold(self):
        from dataclasses import replace

        pane, sidebar = self.scope()
        sidebar.setExpanded(self.index(sidebar, ("Menu", None)), False)
        sidebar.set_rows(
            [replace(row, hidden=True) if row.context == "Menu" else row for row in self.rows]
        )
        self.assertNotIn(("Menu", None), self.picker_keys(sidebar))
        self.assertIn("Menu", sidebar.folded)
        pane.search.setText("Menu")
        sidebar.set_rows(self.rows)
        self.assertTrue(sidebar.isExpanded(self.index(sidebar, ("Menu", None))))
        pane.search.clear()
        self.assertFalse(sidebar.isExpanded(self.index(sidebar, ("Menu", None))))
        self.assertIn("Menu", sidebar.folded)

    def test_pinning_moves_the_same_scope_and_preserves_selection(self):
        from keybind_manager.ui.filter_panel import FilterPanel

        pane, sidebar = self.scope()
        sidebar.select(("Gameplay", "Alpha"))
        parent = QWidget()
        layout = QVBoxLayout(parent)
        panel = FilterPanel(parent, pane, QWidget(), QWidget(), QWidget(), QWidget())
        self.addCleanup(parent.deleteLater)
        panel.open_tab("Keys")
        self.assertEqual(panel.tabs.tabText(panel.tabs.currentIndex()), "Keys")
        panel.open_tab("Scope")
        requests = []
        panel.pin_requested.connect(lambda: requests.append(True))
        panel.pin_button.click()
        self.assertEqual(requests, [True])
        panel.set_scope_pinned(layout)
        self.assertEqual(layout.indexOf(pane), 0)
        self.assertIn("Unpin", panel.pin_button.text())
        panel.set_scope_pinned(None)
        self.assertEqual(layout.indexOf(pane), -1)
        self.assertIn("Pin", panel.pin_button.text())
        self.assertEqual(sidebar.selection.mods, frozenset({("Gameplay", "Alpha")}))

    def test_finding_selection_uses_one_category(self):
        from keybind_manager.ui.filter_panel import FilterPanel

        pane, _ = self.scope()
        panel = FilterPanel(None, pane, QWidget(), QWidget(), QWidget(), QWidget())
        self.addCleanup(panel.deleteLater)
        chosen = []
        panel.finding_chosen.connect(chosen.append)
        panel.set_findings({"": "All", "conflict": "Conflicts (0)"}, "conflict")
        self.assertEqual(chosen, [])
        self.assertEqual(panel.findings.currentItem().text(), "Conflicts (0)")
        panel.findings.setCurrentRow(0)
        self.assertEqual(chosen, [""])
        self.assertEqual(len(panel.findings.selectedItems()), 1)

    def test_live_finding_update_keeps_the_active_list_row(self):
        from keybind_manager.ui.filter_panel import FilterPanel

        pane, _ = self.scope()
        panel = FilterPanel(None, pane, QWidget(), QWidget(), QWidget(), QWidget())
        self.addCleanup(panel.deleteLater)
        labels = {"": "All", "conflict": "Conflicts (2)", "overlap": "Overlaps (1)"}
        panel.set_findings(labels, "")
        panel.open_tab("Findings")
        self.app.processEvents()
        panel.findings.setFocus()
        panel.finding_chosen.connect(lambda category: panel.set_findings(labels, category))
        QTest.keyClick(panel.findings, Qt.Key.Key_Down)
        self.assertEqual(panel.findings.currentItem().text(), "Conflicts (2)")
        self.assertEqual(panel.findings.selectedItems(), [panel.findings.currentItem()])
        QTest.keyClick(panel.findings, Qt.Key.Key_Down)
        self.assertEqual(panel.findings.currentItem().text(), "Overlaps (1)")
        self.assertEqual(panel.findings.selectedItems(), [panel.findings.currentItem()])

    def test_visibility_reveals_all_hidden_items_and_preserves_search(self):
        from keybind_manager.ui.filter_panel import VisibilityDialog
        from keybind_manager.ui.sidebar import ModList

        mods = ModList()
        dialog = VisibilityDialog(None, mods)
        self.addCleanup(dialog.deleteLater)
        changed = []
        dialog.contexts.itemChanged.connect(lambda item: changed.append(item.text()))
        dialog.set_visibility({"Menu", "Gameplay"}, {"Menu", "Gameplay"}, {"Alpha"}, {"Alpha"})
        self.assertEqual(changed, [])
        self.assertTrue(dialog.restore_button.isEnabled())
        self.assertEqual(dialog.contexts.count(), 2)
        self.assertEqual(mods.item(0).checkState(), Qt.CheckState.Unchecked)
        dialog.search.setText("Menu")
        self.assertTrue(dialog.contexts.item(0).isHidden())
        self.assertFalse(dialog.contexts.item(1).isHidden())
        dialog.set_visibility({"Menu", "Gameplay"}, {"Menu"}, {"Alpha"}, set())
        self.assertTrue(dialog.contexts.item(0).isHidden())
        dialog.contexts.setCurrentRow(1)
        QTest.keyClick(dialog.contexts, Qt.Key.Key_H)
        self.assertEqual(changed, ["Menu"])
        self.assertEqual(dialog.contexts.item(1).checkState(), Qt.CheckState.Checked)
        restored = []
        dialog.restore_requested.connect(lambda: restored.append(True))
        dialog.restore_button.click()
        self.assertEqual(restored, [True])

    def test_context_visibility_eye_and_space_toggle_only_the_contexts(self):
        from keybind_manager.ui.filter_panel import VisibilityDialog
        from keybind_manager.ui.sidebar import ModList, eye_rect

        dialog = VisibilityDialog(None, ModList())
        self.addCleanup(dialog.deleteLater)
        dialog.set_visibility({"Menu"}, set(), {"Alpha"}, set())
        dialog.open()
        self.app.processEvents()
        items = dialog.contexts
        item = items.item(0)
        QTest.mouseClick(
            items.viewport(),
            Qt.MouseButton.LeftButton,
            pos=eye_rect(items.visualItemRect(item)).center(),
        )
        self.assertEqual(item.checkState(), Qt.CheckState.Unchecked)
        self.assertEqual(dialog.mods.item(0).checkState(), Qt.CheckState.Checked)
        QTest.keyClick(items, Qt.Key.Key_Space)
        self.assertEqual(item.checkState(), Qt.CheckState.Checked)

    def test_search_enter_does_not_pin_or_close_the_filter_panel(self):
        from keybind_manager.ui.filter_panel import FilterPanel

        pane, _ = self.scope()
        panel = FilterPanel(None, pane, QWidget(), QWidget(), QWidget(), QWidget())
        self.addCleanup(panel.deleteLater)
        requests = []
        panel.pin_requested.connect(lambda: requests.append(True))
        panel.open_tab("Scope")
        self.app.processEvents()
        pane.search.setFocus()
        QTest.keyClicks(pane.search, "Alpha")
        QTest.keyClick(pane.search, Qt.Key.Key_Return)
        self.assertEqual(requests, [])
        self.assertTrue(panel.isVisible())

    def test_visibility_keyboard_focus_follows_search_results(self):
        from keybind_manager.ui.filter_panel import VisibilityDialog
        from keybind_manager.ui.sidebar import ModList

        dialog = VisibilityDialog(None, ModList())
        self.addCleanup(dialog.deleteLater)
        dialog.set_visibility({"Gameplay", "Menu"}, set(), {"Alpha", "Beta"}, set())
        dialog.open()
        self.app.processEvents()
        dialog.contexts.setCurrentRow(0)
        dialog.search.setText("Menu")
        QTest.keyClick(dialog.contexts, Qt.Key.Key_H)
        self.assertEqual(dialog.contexts.item(0).checkState(), Qt.CheckState.Checked)
        self.assertEqual(dialog.contexts.item(1).checkState(), Qt.CheckState.Unchecked)
        dialog.search.setText("No results")
        QTest.keyClick(dialog.contexts, Qt.Key.Key_H)
        self.assertEqual(dialog.contexts.item(1).checkState(), Qt.CheckState.Unchecked)
