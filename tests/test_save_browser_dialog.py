"""Exercise the save browser against small synthetic Skyrim save headers."""

import importlib.util
import os
import tempfile
import time
import unittest
from datetime import UTC, datetime
from pathlib import Path
from struct import pack
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
try:
    from PyQt6.QtCore import QPoint, QRect, Qt
    from PyQt6.QtTest import QTest
    from PyQt6.QtWidgets import QApplication, QDialog
except ImportError:
    if os.environ.get("REQUIRE_QT"):
        raise
    QApplication = None

from .test_plugin_defaults import string


def click(widget):
    if not widget.isEnabled() or not widget.isVisible():
        raise AssertionError(f"Cannot click hidden or disabled control: {widget!r}")
    QTest.mouseClick(widget, Qt.MouseButton.LeftButton)


def wait_for(condition, description):
    deadline = time.monotonic() + 3
    while not condition():
        if time.monotonic() >= deadline:
            raise AssertionError(f"Timed out waiting for {description}")
        QTest.qWait(10)


def save_header(character, location, level, day):
    """Include a 2 x 1 RGBA screenshot and a valid SE header, without a save body."""
    timestamp = datetime(2026, 4, day, 12, tzinfo=UTC)
    filetime = int(timestamp.timestamp()) * 10_000_000 + 116_444_736_000_000_000
    header = (
        pack("<II", 12, day)
        + string(character.encode())
        + pack("<I", level)
        + string(location.encode())
        + string(b"02.02.03")
        + string(b"NordRace")
        + pack("<HffQIIH", 0, 0, 0, filetime, 2, 1, 0)
    )
    return b"TESV_SAVEGAME" + pack("<I", len(header)) + header + b"\xff\x00\x00\x00" * 2


@unittest.skipIf(QApplication is None, "PyQt6 not available")
class TestSaveBrowserDialog(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.old = self.make_save("Save1.ess", "Hero", "Riverwood", 3, 1)
        self.new = self.make_save("Save2.ess", "Hero", "Whiterun", 7, 2)
        self.quick = self.make_save("Quicksave.ess", "Other", "Riften", 9, 3)
        Path(self.new).with_suffix(".skse").write_bytes(b"SKSE")
        self.paths = [self.old, self.quick, self.new]  # deliberately unsorted
        self.listings = 0

    def make_save(self, filename, character, location, level, day):
        path = self.root / filename
        path.write_bytes(save_header(character, location, level, day))
        return str(path)

    def list_saves(self):
        self.listings += 1
        return list(self.paths)

    def open(self, selected="", saves=None):
        # The feature is required when Qt is available, including the first TDD run.
        self.assertIsNotNone(importlib.util.find_spec("keybind_manager.ui.save_browser"))
        from keybind_manager.ui.save_browser import SaveBrowserDialog

        dialog = SaveBrowserDialog(None, saves or self.list_saves, selected, "NAC")
        self.addCleanup(dialog.deleteLater)
        self.addCleanup(dialog.reject)
        dialog.open()
        wait_for(lambda: not dialog.loading, "save catalog")
        return dialog

    def items(self, dialog):
        return [
            dialog.save_list.topLevelItem(i) for i in range(dialog.save_list.topLevelItemCount())
        ]

    def visible_paths(self, dialog):
        return [item.data(0, Qt.ItemDataRole.UserRole) for item in self.items(dialog)]

    def choose(self, dialog, path):
        item = next(i for i in self.items(dialog) if i.data(0, Qt.ItemDataRole.UserRole) == path)
        dialog.save_list.scrollToItem(item)
        QTest.mouseClick(
            dialog.save_list.viewport(),
            Qt.MouseButton.LeftButton,
            pos=dialog.save_list.visualItemRect(item).center(),
        )

    def test_catalog_reads_metadata_newest_first_and_preserves_path(self):
        dialog = self.open(self.new)
        self.assertTrue(dialog.isModal())
        self.assertEqual(self.visible_paths(dialog), [self.quick, self.new, self.old])
        self.assertEqual(dialog.save_list.currentItem().data(0, Qt.ItemDataRole.UserRole), self.new)
        self.assertIn("Whiterun", dialog.details.text())
        self.assertIn("Level 7", dialog.details.text())
        self.assertIn("Co-save present", dialog.details.text())
        self.assertFalse(dialog.preview.pixmap().isNull())
        self.assertEqual(self.listings, 1)

    def test_catalog_shows_save_type_in_every_row(self):
        dialog = self.open()
        self.assertEqual(dialog.save_list.headerItem().text(3), "Type")
        self.assertEqual(
            [item.text(3) for item in self.items(dialog)], ["Quick", "Manual", "Manual"]
        )

    def test_search_combines_header_fields_and_filters(self):
        dialog = self.open()
        QTest.keyClicks(dialog.search, "whiterun")
        self.assertEqual(self.visible_paths(dialog), [self.new])
        dialog.search.clear()
        local_date = datetime(2026, 4, 1, 12, tzinfo=UTC).astimezone().strftime("%Y-%m-%d")
        QTest.keyClicks(dialog.search, local_date)
        self.assertEqual(self.visible_paths(dialog), [self.old])
        dialog.search.clear()
        dialog.character_filter.setCurrentText("Hero")
        self.assertEqual(self.visible_paths(dialog), [self.new, self.old])
        dialog.type_filter.setCurrentText("Quick")
        self.assertEqual(self.visible_paths(dialog), [])
        self.assertFalse(dialog.use_button.isEnabled())
        dialog.character_filter.setCurrentIndex(0)
        self.assertEqual(self.visible_paths(dialog), [self.quick])
        self.assertEqual(self.listings, 1)

    def test_preview_is_loaded_only_when_a_save_is_highlighted(self):
        from keybind_manager.save_browser import read_thumbnail

        with patch("keybind_manager.ui.save_browser.read_thumbnail", wraps=read_thumbnail) as read:
            dialog = self.open()
            self.assertEqual(read.call_count, 0)
            self.choose(dialog, self.new)
            self.assertEqual(read.call_count, 1)
            self.assertFalse(dialog.preview.pixmap().isNull())
            self.assertEqual(dialog.preview.pixmap().toImage().pixelColor(0, 0).red(), 255)
            self.choose(dialog, self.old)
            self.assertEqual(read.call_count, 2)
            self.assertIn("Co-save missing", dialog.details.text())
            self.assertEqual(dialog.selected_path, "")
            self.assertEqual(self.listings, 1)

    def test_use_save_commits_highlighted_exact_path(self):
        dialog = self.open(self.old)
        self.choose(dialog, self.new)
        self.assertEqual(dialog.selected_path, self.old)
        click(dialog.use_button)
        self.assertEqual(dialog.result(), QDialog.DialogCode.Accepted)
        self.assertEqual(dialog.selected_path, self.new)

    def test_cancel_leaves_original_selection(self):
        dialog = self.open(self.old)
        self.choose(dialog, self.new)
        click(dialog.cancel_button)
        self.assertEqual(dialog.result(), QDialog.DialogCode.Rejected)
        self.assertEqual(dialog.selected_path, self.old)

    def test_clear_selection_accepts_empty_path(self):
        dialog = self.open(self.old)
        click(dialog.clear_button)
        self.assertEqual(dialog.result(), QDialog.DialogCode.Accepted)
        self.assertEqual(dialog.selected_path, "")

    def test_refresh_preserves_visible_highlight_and_filters(self):
        dialog = self.open(self.old)
        dialog.character_filter.setCurrentText("Hero")
        self.choose(dialog, self.new)
        self.paths.append(self.make_save("Save5.ess", "Hero", "Solitude", 15, 5))
        click(dialog.refresh_button)
        wait_for(lambda: not dialog.loading, "refreshed catalog")
        self.assertEqual(dialog.character_filter.currentText(), "Hero")
        self.assertEqual(self.visible_paths(dialog), [self.paths[-1], self.new, self.old])
        self.assertEqual(dialog.save_list.currentItem().data(0, Qt.ItemDataRole.UserRole), self.new)
        self.assertEqual(self.listings, 2)

    def test_deleted_save_cannot_be_used_or_silently_substituted(self):
        dialog = self.open(self.old)
        self.paths.remove(self.old)
        Path(self.old).unlink()
        click(dialog.use_button)
        self.assertTrue(dialog.isVisible())
        self.assertIn("no longer available", dialog.status.text())
        self.assertFalse(dialog.use_button.isEnabled())
        click(dialog.refresh_button)
        wait_for(lambda: not dialog.loading, "refreshed catalog")
        self.assertIsNone(dialog.save_list.currentItem())
        self.assertFalse(dialog.use_button.isEnabled())
        self.assertEqual(dialog.selected_path, self.old)

    def test_listing_error_leaves_clear_and_cancel_available(self):
        def unavailable():
            raise ValueError("Profile changed. Reopen Keybind Manager.")

        dialog = self.open(self.old, saves=unavailable)
        self.assertIn("Profile changed", dialog.status.text())
        self.assertEqual(self.visible_paths(dialog), [])
        self.assertFalse(dialog.use_button.isEnabled())
        self.assertTrue(dialog.clear_button.isEnabled())
        self.assertTrue(dialog.cancel_button.isEnabled())
        QTest.keyClicks(dialog.search, "hero")
        self.assertIn("Profile changed", dialog.status.text())

    def test_host_callback_failure_during_listing_or_accept_does_not_escape(self):
        available = False

        def list_saves():
            if not available:
                raise RuntimeError("Organizer no longer available")
            return self.paths

        dialog = self.open(saves=list_saves)
        self.assertIn("Organizer no longer available", dialog.status.text())
        self.assertFalse(dialog.use_button.isEnabled())
        available = True
        click(dialog.refresh_button)
        wait_for(lambda: not dialog.loading, "refreshed catalog")
        self.choose(dialog, self.new)
        available = False
        click(dialog.use_button)
        self.assertIn("Organizer no longer available", dialog.status.text())
        self.assertTrue(dialog.isVisible())
        self.assertFalse(dialog.use_button.isEnabled())
        self.assertEqual(dialog.selected_path, "")

    def test_narrow_window_keeps_preview_and_actions_accessible(self):
        dialog = self.open(self.new)
        dialog.resize(650, 440)
        QTest.qWait(20)
        self.assertEqual(dialog.width(), 650)
        for widget in (
            dialog.search,
            dialog.save_list,
            dialog.preview,
            dialog.clear_button,
            dialog.refresh_button,
            dialog.cancel_button,
            dialog.use_button,
        ):
            self.assertTrue(widget.isVisible())
            bounds = QRect(widget.mapTo(dialog, QPoint(0, 0)), widget.size())
            self.assertTrue(dialog.rect().contains(bounds), widget.accessibleName())
        self.assertGreater(dialog.save_list.horizontalScrollBar().maximum(), 0)
        self.assertLessEqual(dialog.preview.pixmap().width(), dialog.preview.width())

    def test_date_display_falls_back_when_local_conversion_overflows(self):
        from dataclasses import replace

        from keybind_manager.save_browser import read_entry
        from keybind_manager.ui.save_browser import _date_text

        class ExtremeTime(datetime):
            def astimezone(self, tz=None):
                raise OverflowError("date outside local timezone")

        entry = replace(read_entry(self.old), saved_at=ExtremeTime(9999, 12, 31, tzinfo=UTC))
        self.assertIn("9999-12-31", _date_text(entry))

    def test_malformed_metadata_has_filename_fallback_and_missing_preview(self):
        broken = self.root / "broken.ess"
        broken.write_bytes(b"not a valid save")
        self.paths.append(str(broken))
        dialog = self.open()
        self.choose(dialog, str(broken))
        self.assertIn("broken", dialog.details.text())
        self.assertIn("Co-save missing", dialog.details.text())
        self.assertTrue(dialog.preview.pixmap().isNull())
        self.assertTrue(dialog.use_button.isEnabled())

    def test_enter_on_list_uses_selected_save_and_escape_cancels(self):
        dialog = self.open(self.old)
        self.choose(dialog, self.new)
        QTest.keyClick(dialog.save_list, Qt.Key.Key_Return)
        self.assertEqual(dialog.result(), QDialog.DialogCode.Accepted)
        self.assertEqual(dialog.selected_path, self.new)
        other = self.open(self.old)
        self.choose(other, self.new)
        QTest.keyClick(other, Qt.Key.Key_Escape)
        self.assertEqual(other.result(), QDialog.DialogCode.Rejected)
        self.assertEqual(other.selected_path, self.old)
