"""Native visibility controls and keyboard behavior."""

import os
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
try:
    from PyQt6.QtCore import Qt
    from PyQt6.QtTest import QTest
    from PyQt6.QtWidgets import QApplication
except ImportError:
    if os.environ.get("REQUIRE_QT"):
        raise
    QApplication = None


@unittest.skipIf(QApplication is None, "PyQt6 not available")
class TestVisibilityDialog(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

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
