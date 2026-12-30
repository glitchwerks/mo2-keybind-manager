"""Exercise winning source and provenance facets through the real dialog."""

import os
import unittest

from keybind_manager.model import BindStatus, SetIn
from tests import test_dialog as ui
from tests.helpers import TempTree
from tests.test_plugin_defaults import BASE, plugin
from tests.test_save_keys import save_bytes
from tests.test_source_filters import SET_IN_OPTIONS, SOURCE_OPTIONS, with_zeros

if ui.QApplication is not None:
    from PyQt6.QtCore import Qt
    from PyQt6.QtTest import QTest


@unittest.skipIf(ui.QApplication is None, "PyQt6 not available")
class TestSourceFilterDialog(unittest.TestCase):
    open = ui.TestDialog.open
    shown = ui.TestDialog.shown
    choose_save = ui.TestDialog.choose_save
    open_save_browser = ui.TestDialog.open_save_browser

    @classmethod
    def setUpClass(cls):
        cls.app = ui.QApplication.instance() or ui.QApplication([])

    def counts(self, facet):
        return {
            facet.tree.topLevelItem(i).data(0, Qt.ItemDataRole.UserRole): int(
                facet.tree.topLevelItem(i).text(1)
            )
            for i in range(facet.tree.topLevelItemCount())
        }

    def choose(self, dialog, tab, labels):
        ui.open_filters(dialog, tab)
        facet = dialog.source_facet if tab == "Source" else dialog.set_in_facet
        for label in labels:
            matches = facet.tree.findItems(label, Qt.MatchFlag.MatchExactly, 0)
            self.assertEqual(len(matches), 1, label)
            (item,) = matches
            facet.tree.scrollToItem(item)
            facet.tree.setCurrentItem(item)
            QTest.keyClick(facet.tree, Qt.Key.Key_Space)
        ui.click(dialog.filter_panel.done_button)

    def remove(self, dialog, facet):
        ui.wait_for(
            lambda: (
                (button := ui.chip(dialog, facet, remove=True)) is not None
                and button.isVisible()
                and not button.size().isEmpty()
            ),
            f"visible {facet} chip removal",
        )
        ui.click(ui.chip(dialog, facet, remove=True))

    def test_source_and_set_in_facets_intersect_and_counts_ignore_own_choices(self):
        d = self.shown(self.open())
        baseline = {key: p.text() for key, p in d.pills.items()}
        self.assertEqual(
            self.counts(d.source_facet),
            with_zeros(
                SOURCE_OPTIONS,
                {"MCM hotkey": 3, "MCM keymap": 5, "SKSE plugin": 6, "controlmap.txt": 5},
            ),
        )
        self.assertEqual(
            self.counts(d.set_in_facet),
            with_zeros(
                SET_IN_OPTIONS, {"Overwrite": 6, "Mod default": 3, "Mod file": 10, "File/Disk": 19}
            ),
        )
        self.choose(d, "Source", ["MCM hotkey", "SKSE plugin"])
        self.assertEqual(d.sources, {"MCM hotkey", "SKSE plugin"})
        self.assertEqual(set(d.model.rows), {1, 2, 3, 14, 15, 16, 17, 18, 19})
        self.assertEqual(self.counts(d.source_facet)["MCM keymap"], 5)
        self.assertEqual(
            self.counts(d.set_in_facet),
            with_zeros(SET_IN_OPTIONS, {"Overwrite": 4, "Mod file": 5, "File/Disk": 9}),
        )
        self.choose(d, "Set in", ["Overwrite"])
        self.assertEqual(d.set_ins, {"Overwrite"})
        self.assertEqual(set(d.model.rows), {1, 2, 3, 15})
        self.assertEqual(
            self.counts(d.source_facet),
            with_zeros(SOURCE_OPTIONS, {"MCM hotkey": 3, "MCM keymap": 2, "SKSE plugin": 1}),
        )
        self.assertEqual(
            self.counts(d.set_in_facet),
            with_zeros(SET_IN_OPTIONS, {"Overwrite": 4, "Mod file": 5, "File/Disk": 9}),
        )
        d.filter_box.setText('source:"MCM hotkey" AND setin:Overwrite NOT action:hud')
        ui.wait_for(lambda: not d._filter_timer.isActive(), "source query")
        self.assertEqual(set(d.model.rows), {1, 3})
        self.assertEqual({key: p.text() for key, p in d.pills.items()}, baseline)
        self.assertIn("SKSE plugin", ui.chip(d, "source").toolTip())
        self.assertIn("Overwrite", ui.chip(d, "setin").toolTip())
        self.remove(d, "source")
        self.assertFalse(d.sources)
        self.assertEqual(d.set_ins, {"Overwrite"})
        self.assertEqual(set(d.model.rows), {1, 3})
        ui.click(d.clear_filters_btn)
        self.assertFalse(d.set_ins)
        self.assertEqual(d.filter_box.text(), "")
        self.assertEqual(len(d.model.rows), 19)

    def test_saved_assignment_and_clear_match_winning_provenance_across_rescan(self):
        files = {
            BASE: plugin(),
            "assigned.ess": save_bytes(24),
            "cleared.ess": save_bytes(-1),
            "mods/Map/Interface/Controls/PC/controlmap.txt": "Jump\t0x39\t0xff\t0xff\t1\t0\t0\t0x8\n",
        }
        with TempTree(files) as root:
            assigned, cleared = [
                os.path.join(root, name) for name in ("assigned.ess", "cleared.ess")
            ]
            d = self.shown(
                self.open(root=root, load_order=("OBody.esp",), saves=lambda: [assigned, cleared])
            )

            def select_save(path):
                previous = d.result
                self.choose_save(d, path)
                ui.wait_for(
                    lambda: d.result is not previous and d.rescan_btn.isEnabled(), "saved scan"
                )

            self.assertEqual(self.counts(d.source_facet).get("Papyrus keymap"), 0)
            self.assertEqual(self.counts(d.source_facet).get("Papyrus JSON keymap"), 0)
            self.assertEqual(self.counts(d.set_in_facet).get("Save game"), 0)
            self.assertEqual(self.counts(d.set_in_facet).get("File/Disk"), len(d.result.binds))
            self.choose(d, "Set in", ["Save game"])
            self.assertFalse(d.model.rows)
            self.remove(d, "setin")
            self.assertEqual(len(d.model.rows), len(d.result.binds))

            select_save(assigned)
            self.assertEqual(self.counts(d.source_facet)["Skyrim save"], 1)
            self.assertEqual(self.counts(d.set_in_facet)["Save game"], 1)
            self.choose(d, "Source", ["Skyrim save"])
            self.choose(d, "Set in", ["Save game"])
            (bind_id,) = d.model.rows
            saved = next(b for b in d.result.binds if b.id == bind_id)
            self.assertEqual(saved.status, BindStatus.SET_IN_GAME)
            self.assertTrue(any(layer.set_in is SetIn.PLUGIN_DEFAULT for layer in saved.layers))
            select_save(cleared)
            (bind_id,) = d.model.rows
            cleared_bind = next(b for b in d.result.binds if b.id == bind_id)
            self.assertEqual(cleared_bind.status, BindStatus.UNBOUND)
            self.assertEqual(cleared_bind.source.set_in, SetIn.SAVE)
            self.assertEqual(self.counts(d.source_facet)["Skyrim save"], 1)
            self.assertEqual(self.counts(d.set_in_facet)["Save game"], 1)
            ui.click(d.pills["unbound"])
            self.assertEqual(set(d.model.rows), {bind_id})
            ui.click(d.pills["unbound"])

            # The saved clear keeps its save provenance even with a disk layer.
            ui.click(d.clear_filters_btn)
            self.assertEqual(self.counts(d.set_in_facet)["File/Disk"], len(d.result.binds) - 1)
            self.choose(d, "Set in", ["File/Disk"])
            self.assertNotIn(bind_id, d.model.rows)
            self.choose(d, "Set in", ["Save game"])
            self.assertEqual(len(d.model.rows), len(d.result.binds))
            self.choose(d, "Set in", ["File/Disk"])
            self.assertEqual(set(d.model.rows), {bind_id})
            self.choose(d, "Source", ["Skyrim save"])
            select_save("")
            self.assertFalse(d.model.rows)
            self.assertEqual(self.counts(d.source_facet), with_zeros(SOURCE_OPTIONS, {}))
            self.assertEqual(self.counts(d.set_in_facet), with_zeros(SET_IN_OPTIONS, {}))
            self.assertEqual(d.sources, {"Skyrim save"})
            self.assertEqual(d.set_ins, {"Save game"})
            ui.click(d.clear_filters_btn)
            self.assertEqual(len(d.model.rows), len(d.result.binds))

    def test_file_disk_group_composes_persists_and_clears_independently(self):
        store = ui.MemoryStore()
        d = self.shown(self.open(store))
        self.choose(d, "Set in", ["File/Disk", "Mod default"])
        self.assertEqual(d.set_ins, {"File/Disk", "Mod default"})
        self.assertEqual(len(d.model.rows), 19)
        self.assertIn("File/Disk", ui.chip(d, "setin").toolTip())

        self.choose(d, "Source", ["MCM keymap"])
        self.assertEqual(set(d.model.rows), {4, 5, 6, 7, 8})
        self.assertEqual(self.counts(d.set_in_facet)["File/Disk"], 5)
        self.assertEqual(self.counts(d.set_in_facet)["Mod default"], 3)
        previous = d.result
        ui.click(d.rescan_btn)
        ui.wait_for(
            lambda: d.result is not previous and d.rescan_btn.isEnabled(), "disk-filtered rescan"
        )
        self.assertEqual(set(d.model.rows), {4, 5, 6, 7, 8})
        d.accept()
        self.assertEqual(store.data["set_in_filters"], ["File/Disk", "Mod default"])
        again = self.shown(self.open(store))
        self.assertEqual(again.set_ins, {"File/Disk", "Mod default"})
        self.assertEqual(again.sources, {"MCM keymap"})
        self.assertEqual(set(again.model.rows), {4, 5, 6, 7, 8})
        self.remove(again, "setin")
        self.assertFalse(again.set_ins)
        self.assertEqual(again.sources, {"MCM keymap"})
        self.assertEqual(set(again.model.rows), {4, 5, 6, 7, 8})
        ui.click(again.clear_filters_btn)
        self.assertEqual(len(again.model.rows), 19)

    def test_choices_persist_and_clear_survives_reopen(self):
        store = ui.MemoryStore()
        d = self.shown(self.open(store))
        self.choose(d, "Source", ["MCM keymap"])
        self.choose(d, "Set in", ["Mod default"])
        previous = d.result
        ui.click(d.rescan_btn)
        ui.wait_for(
            lambda: d.result is not previous and d.rescan_btn.isEnabled(), "filtered rescan"
        )
        self.assertEqual(set(d.model.rows), {6, 7, 8})
        d.accept()
        self.assertEqual(store.data["source_filters"], ["MCM keymap"])
        self.assertEqual(store.data["set_in_filters"], ["Mod default"])
        again = self.shown(self.open(store))
        self.assertEqual(again.sources, {"MCM keymap"})
        self.assertEqual(again.set_ins, {"Mod default"})
        self.assertEqual(set(again.model.rows), {6, 7, 8})
        ui.click(again.clear_filters_btn)
        again.accept()
        last = self.shown(self.open(store))
        self.assertFalse(last.sources)
        self.assertFalse(last.set_ins)
        self.assertEqual(len(last.model.rows), 19)
