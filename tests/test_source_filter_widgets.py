"""Exercise source and provenance checklists with their marginal counts."""

import os
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
try:
    from PyQt6.QtCore import Qt
    from PyQt6.QtTest import QTest
    from PyQt6.QtWidgets import QApplication, QStyle, QStyleOptionViewItem
except ImportError:
    if os.environ.get("REQUIRE_QT"):
        raise
    QApplication = None


@unittest.skipIf(QApplication is None, "PyQt6 not available")
class TestSourceFacet(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def facet(self, label="Source"):
        from keybind_manager.ui import theme
        from keybind_manager.ui.source_filters import SourceFacet

        facet = SourceFacet(label)
        facet.setStyleSheet(theme.stylesheet())
        self.addCleanup(facet.deleteLater)
        facet.resize(300, 350)
        facet.show()
        self.app.processEvents()
        return facet

    def items(self, facet):
        return {
            item.data(0, Qt.ItemDataRole.UserRole): item
            for item in (facet.tree.topLevelItem(i) for i in range(facet.tree.topLevelItemCount()))
        }

    def test_choices_show_counts_separately_and_keep_exact_values(self):
        facet = self.facet("Set in")
        facet.set_counts([("Custom (in-game)", 17), ("Save game", 2)])
        items = self.items(facet)
        self.assertEqual(items["Custom (in-game)"].text(0), "Custom (in-game)")
        self.assertEqual(items["Custom (in-game)"].text(1), "17")
        self.assertEqual(items["Save game"].text(1), "2")
        self.assertIn("Set in", facet.tree.accessibleName())
        self.assertIn("Set in", facet.clear_button.accessibleName())

    def test_programmatic_state_and_missing_selections_are_silent(self):
        facet = self.facet()
        signals = []
        facet.changed.connect(lambda: signals.append(facet.checked()))
        facet.set_checked({"MCM hotkey", "Missing parser"})
        items = self.items(facet)
        self.assertEqual(items["Missing parser"].text(1), "0")
        facet.set_counts([("MCM hotkey", 4), ("SKSE config", 2)])
        items = self.items(facet)
        self.assertEqual(items["Missing parser"].checkState(0), Qt.CheckState.Checked)
        self.assertEqual(items["Missing parser"].text(1), "0")
        self.assertEqual(items["MCM hotkey"].checkState(0), Qt.CheckState.Checked)
        self.assertEqual(items["SKSE config"].checkState(0), Qt.CheckState.Unchecked)
        self.assertEqual(facet.checked(), frozenset({"MCM hotkey", "Missing parser"}))
        self.assertEqual(signals, [])
        facet.set_checked(set())
        self.assertNotIn("Missing parser", self.items(facet))
        self.assertFalse(facet.clear_button.isEnabled())
        self.assertEqual(signals, [])

    def test_mouse_and_space_apply_multiple_choices_and_clear(self):
        facet = self.facet()
        facet.set_counts([("MCM hotkey", 5), ("SKSE config", 2)])
        signals = []
        facet.changed.connect(lambda: signals.append(facet.checked()))
        first = self.items(facet)["MCM hotkey"]
        option = QStyleOptionViewItem()
        option.initFrom(facet.tree)
        option.rect = facet.tree.visualItemRect(first)
        option.features |= QStyleOptionViewItem.ViewItemFeature.HasCheckIndicator
        indicator = facet.tree.style().subElementRect(
            QStyle.SubElement.SE_ItemViewItemCheckIndicator, option, facet.tree
        )
        self.assertTrue(indicator.isValid())
        QTest.mouseClick(
            facet.tree.viewport(),
            Qt.MouseButton.LeftButton,
            pos=indicator.center(),
        )
        self.assertEqual(facet.checked(), frozenset({"MCM hotkey"}))
        facet.tree.setCurrentItem(self.items(facet)["SKSE config"])
        QTest.keyClick(facet.tree, Qt.Key.Key_Space)
        self.assertEqual(facet.checked(), frozenset({"MCM hotkey", "SKSE config"}))
        self.assertTrue(facet.clear_button.isEnabled())
        QTest.mouseClick(facet.clear_button, Qt.MouseButton.LeftButton)
        self.assertEqual(facet.checked(), frozenset())
        self.assertEqual(
            signals,
            [frozenset({"MCM hotkey"}), frozenset({"MCM hotkey", "SKSE config"}), frozenset()],
        )

    def test_live_counts_preserve_current_row_and_selection(self):
        facet = self.facet()
        facet.set_counts([("MCM hotkey", 8), ("SKSE config", 3)])
        facet.tree.setCurrentItem(self.items(facet)["MCM hotkey"])
        item = facet.tree.currentItem()
        signals = []

        def update():
            signals.append(facet.checked())
            facet.set_counts([("MCM hotkey", 0), ("SKSE config", 1)])

        facet.changed.connect(update)
        QTest.keyClick(facet.tree, Qt.Key.Key_Space)
        self.assertIs(facet.tree.currentItem(), item)
        self.assertEqual(item.text(1), "0")
        self.assertEqual(item.checkState(0), Qt.CheckState.Checked)
        QTest.keyClick(facet.tree, Qt.Key.Key_Space)
        self.assertEqual(signals, [frozenset({"MCM hotkey"}), frozenset()])

    def test_unchecking_an_absent_choice_removes_its_row_on_refresh(self):
        facet = self.facet("Set in")
        facet.set_checked({"Save game"})
        facet.set_counts([("Mod file", 3)])
        facet.tree.setCurrentItem(self.items(facet)["Save game"])
        facet.changed.connect(lambda: facet.set_counts([("Mod file", 3)]))
        QTest.keyClick(facet.tree, Qt.Key.Key_Space)
        self.assertEqual(facet.checked(), frozenset())
        self.assertNotIn("Save game", self.items(facet))
        self.assertEqual(facet.tree.currentItem().text(0), "Mod file")
