"""Focused inspector, table and embedded key-filter coverage."""

import os
import unittest
from dataclasses import replace

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
try:
    from PyQt6.QtCore import Qt
    from PyQt6.QtWidgets import QApplication, QScrollArea, QTextEdit, QWidget

    from keybind_manager.ui import theme
    from keybind_manager.ui.bind_model import (
        COL_ACTION,
        COL_KEY,
        COL_MOD,
        COL_SET_IN,
        COL_SEVERITY,
        BindDelegate,
        BindModel,
        row_view,
    )
    from keybind_manager.ui.widgets import DetailPane, KeysPopup
except ImportError:
    if os.environ.get("REQUIRE_QT"):
        raise
    QApplication = None

from keybind_manager import view
from keybind_manager.scanner import scan
from keybind_manager.vfs import DirVfs

from .helpers import FIXTURES


@unittest.skipIf(QApplication is None, "PyQt6 not available")
class TestUnifiedWidgets(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        cls.result = scan(DirVfs(os.path.join(FIXTURES, "golden")))

    def detail(self):
        bind = next(b for b in self.result.binds if b.action == "Sprint")
        return view.detail(bind, self.result)

    def test_inspector_resizes_and_anchors_source_actions(self):
        pane = DetailPane()
        self.addCleanup(pane.deleteLater)
        pane.setStyleSheet(theme.stylesheet())
        pane.show_detail(replace(self.detail(), layers=["One overridden source"] * 60))
        pane.resize(300, 420)
        pane.show()
        self.app.processEvents()
        self.assertEqual(pane.width(), 300)
        scroll = pane.findChild(QScrollArea)
        self.assertGreater(scroll.verticalScrollBar().maximum(), 0)
        origin = pane.open_btn.mapTo(pane, pane.open_btn.rect().topLeft())
        for control in (pane.open_btn, pane.copy_btn, pane.folder_btn):
            self.assertTrue(control.isVisible())
            self.assertTrue(pane.rect().contains(control.mapTo(pane, control.rect().bottomRight())))
        scroll.verticalScrollBar().setValue(scroll.verticalScrollBar().maximum())
        self.assertEqual(pane.open_btn.mapTo(pane, pane.open_btn.rect().topLeft()), origin)
        collapsed = []
        pane.collapse_requested.connect(lambda: collapsed.append(True))
        pane.collapse_button.click()
        self.assertEqual(collapsed, [True])
        self.assertTrue(pane.collapse_button.accessibleName())

    def test_unavailable_source_explained(self):
        pane = DetailPane()
        self.addCleanup(pane.deleteLater)
        pane.show_detail(replace(self.detail(), can_open=False))
        self.assertFalse(pane.open_btn.isEnabled())
        self.assertTrue(pane.open_btn.toolTip())
        pane.show_detail(replace(self.detail(), path="", can_open=False))
        self.assertFalse(pane.folder_btn.isEnabled())
        self.assertFalse(pane.copy_btn.isEnabled())
        self.assertTrue(pane.folder_btn.toolTip())
        self.assertTrue(pane.copy_btn.toolTip())

    def test_binding_status_and_source_precedence_have_distinct_facts(self):
        bind = next(b for b in self.result.binds if b.action == "Sprint")
        pane = DetailPane()
        self.addCleanup(pane.deleteLater)
        pane.show_detail(self.detail())
        self.assertIn(("Status", bind.status.value), self.detail().grid)
        self.assertIn(("Set in", bind.source.set_in.value), self.detail().grid)
        binding_labels = [pane.grid.itemAt(i).widget().text() for i in range(pane.grid.count())]
        source_labels = [
            pane.source_grid.itemAt(i).widget().text()
            for i in range(pane.source_grid.count())
            if hasattr(pane.source_grid.itemAt(i).widget(), "text")
        ]
        self.assertIn(bind.status.value, binding_labels)
        self.assertIn(bind.source.set_in.value, source_labels)

    def test_short_chord_sits_by_names_and_long_chord_gets_its_own_row(self):
        pane = DetailPane()
        self.addCleanup(pane.deleteLater)
        pane.setStyleSheet(theme.stylesheet())
        pane.resize(300, 420)
        pane.show_detail(replace(self.detail(), modifiers=[], key="L"))
        pane.show()
        self.app.processEvents()
        caps = pane.caps.mapTo(pane, pane.caps.rect().topLeft())
        name = pane.action.mapTo(pane, pane.action.rect().topLeft())
        self.assertGreater(name.x(), caps.x())
        pane.show_detail(
            replace(self.detail(), modifiers=["LCtrl", "LShift", "LAlt"], key="Num Enter")
        )
        self.app.processEvents()
        self.app.processEvents()  # the scroll body reflows once more for the wider chord
        caps = pane.caps.mapTo(pane, pane.caps.rect().topLeft())
        name = pane.action.mapTo(pane, pane.action.rect().topLeft())
        self.assertGreaterEqual(name.y(), caps.y() + pane.caps.height())

    def test_long_monospace_fact_wraps_without_altering_the_value(self):
        pane = DetailPane()
        self.addCleanup(pane.deleteLater)
        pane.setStyleSheet(theme.stylesheet())
        raw = "papyrus:scriptname:state:setting_" + "abcdefghijklmnopqrstuvwxyz" * 5
        detail = replace(self.detail(), grid=[("Setting", raw)])
        pane.resize(300, 420)
        pane.show_detail(detail)
        pane.show()
        self.app.processEvents()
        editor = pane.findChild(QTextEdit, "gridMono")
        self.assertIsNotNone(editor)
        self.assertEqual(editor.toPlainText(), raw)
        self.assertGreater(editor.height(), editor.fontMetrics().height() * 2)
        self.assertEqual(editor.horizontalScrollBar().maximum(), 0)

    def test_keys_can_embed_in_resizable_tab(self):
        parent = QWidget()
        self.addCleanup(parent.deleteLater)
        # The same key-filter controls and state are available in either presentation.
        popup = KeysPopup(parent, embedded=True)
        self.assertFalse(popup.isWindow())
        self.assertIs(popup.parent(), parent)
        self.assertGreater(popup.key_tree.maximumWidth(), popup.key_tree.minimumWidth())
        self.assertGreater(popup.key_tree.maximumHeight(), popup.key_tree.minimumHeight())
        popup.set_checked({"A"}, {"ctrl"}, {"Letters"})
        self.assertEqual(popup.checked_keys(), {"A"})
        self.assertEqual(popup.checked_modifiers(), {"ctrl"})
        self.assertEqual(popup.checked_groups(), {"Letters"})
        self.assertTrue(KeysPopup(parent).isWindow())

    def test_group_headers_compact_but_body_rows_keep_their_density(self):
        self.assertIn(BindDelegate.HEAD_H, range(26, 29))
        self.assertEqual(BindDelegate.ROW_H, 36)
        self.assertGreaterEqual(BindDelegate.NOTE_H, 52)
        bind = next(b for b in self.result.binds if b.action == "Sprint")
        self.assertEqual(view.modifier_note(bind, self.result), "Also modifier in 2 combos")
        self.assertIn("SSE Display Tweaks", view.modifier_tip(bind, self.result))

    def test_quiet_cells_keep_full_values_and_accessible_severity(self):
        bind = next(b for b in self.result.binds if b.action == "Sprint")
        items = BindModel._bind_row(bind, row_view(bind, self.result))
        self.assertEqual(items[COL_MOD].toolTip(), bind.mod)
        self.assertEqual(items[COL_ACTION].toolTip(), bind.action)
        self.assertIn(view.set_in_text(bind), items[COL_SET_IN].toolTip())
        self.assertEqual(
            items[COL_SEVERITY].data(Qt.ItemDataRole.AccessibleTextRole), "Modifier warning"
        )

    def test_sort_marker_is_painted_with_accessible_direction(self):
        model = BindModel()
        orientation = Qt.Orientation.Horizontal
        model.set_sort(COL_KEY, False)
        self.assertEqual(model.headerData(COL_KEY, orientation), "Key")
        icon = model.headerData(COL_KEY, orientation, Qt.ItemDataRole.DecorationRole)
        self.assertFalse(icon.isNull())
        self.assertEqual(
            model.headerData(COL_KEY, orientation, Qt.ItemDataRole.AccessibleTextRole),
            "Key, ascending",
        )
        model.set_sort(COL_MOD, True)
        self.assertIsNone(model.headerData(COL_KEY, orientation, Qt.ItemDataRole.DecorationRole))
        self.assertEqual(
            model.headerData(COL_MOD, orientation, Qt.ItemDataRole.AccessibleTextRole),
            "Mod, descending",
        )
