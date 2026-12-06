"""End-to-end scan of the synthetic modlist in tests/fixtures/modlist."""
import dataclasses
import unittest

from keybind_manager.keycodes import chord_label
from keybind_manager.model import BindStatus, Severity
from keybind_manager.scanner import (apply_contexts, framework_of, load_contexts,
                                     load_frameworks, scan)
from keybind_manager.vfs import DirVfs

from .helpers import MODLIST, bind

PRIORITY = ["Better Control Map", "Control Map Patch", "Dylbills Papyrus Functions",
            "Hotkey Mod", "One Click Power Attack", "Plain MCM Mod", "Save Global Mod",
            "True Directional Movement", "Wheeler"]


class TestScan(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.result = scan(DirVfs(MODLIST, PRIORITY))
        cls.ids = {b.id: b for b in cls.result.binds}

    def describe(self, finding):
        return sorted(f"{self.ids[i].mod}: {self.ids[i].action}" for i in finding.bind_ids)

    def test_ids_are_unique_and_sequential(self):
        self.assertEqual(sorted(self.ids), list(range(1, len(self.result.binds) + 1)))

    def test_findings(self):
        got = {(f.severity, tuple(self.describe(f))) for f in self.result.findings}
        self.assertEqual(got, {
            (Severity.CONFLICT, ("Better Control Map: Journal", "Hotkey Mod: Open menu")),
            (Severity.OVERLAP, ("Hotkey Mod: Toggle HUD", "One Click Power Attack: Power attack key")),
            (Severity.MODIFIER_WARNING, ("Better Control Map: Sprint", "Wheeler: Open wheel")),
            (Severity.UNPAIRED, ("Wheeler: Dodge modifier",)),
            (Severity.SAME_MOD, ("Hotkey Mod: Cycle A", "Hotkey Mod: Cycle B")),
        })

    def test_statuses(self):
        status = {(b.mod, b.action): b.status for b in self.result.binds}
        self.assertEqual(status[("One Click Power Attack", "Power attack key")], BindStatus.SET_IN_GAME)
        self.assertEqual(status[("True Directional Movement", "Target lock")], BindStatus.DEFAULT)
        self.assertEqual(status[("True Directional Movement", "Switch target left")], BindStatus.UNBOUND)
        self.assertEqual(status[("Hotkey Mod", "Never set")], BindStatus.NO_KEY)
        self.assertEqual(status[("Hotkey Mod", "Cleared key")], BindStatus.UNBOUND)

    def test_chords(self):
        chords = {(b.mod, b.action): chord_label(b.chord.code, b.chord.modifiers)
                  for b in self.result.binds if b.chord}
        self.assertEqual(chords[("One Click Power Attack", "Power attack key")], "LShift + G")
        self.assertEqual(chords[("Wheeler", "Open wheel")], "LAlt + M")
        self.assertEqual(chords[("Better Control Map", "Quicksave")], "F6")   # patch wins

    def test_library_mod_skipped_and_counted(self):
        self.assertNotIn("Dylbills Papyrus Functions", {b.mod for b in self.result.binds})
        self.assertEqual(self.result.skipped, {"Dylbills Papyrus Functions": 1})

    def test_cant_read(self):
        self.assertEqual(sorted(c.mod for c in self.result.cant_read),
                         ["Plain MCM Mod", "Save Global Mod"])

    def test_orphan_user_entry_warns(self):
        self.assertEqual(len(self.result.warnings), 1)
        self.assertIn("Removed Mod", self.result.warnings[0])

    def test_failing_parser_does_not_sink_scan(self):
        class Boom:
            name = "boom"

            def parse(self, vfs):
                raise RuntimeError("x")

        r = scan(DirVfs(MODLIST), parsers=[Boom()], frameworks=[])
        self.assertEqual(r.binds, [])
        self.assertIn("boom: failed", r.warnings[0])


class TestFrameworks(unittest.TestCase):
    def test_matching_is_prefix_and_punctuation_blind(self):
        fw = load_frameworks()
        self.assertEqual(framework_of("Dylbill's Papyrus Functions 7.3", fw), "Dylbills Papyrus Functions")
        self.assertEqual(framework_of("MCM Helper SE", fw), "MCM Helper")
        self.assertIsNone(framework_of("Hotkey Mod", fw))
        self.assertIsNone(framework_of("Patch for MCM Helper", fw))


class TestContextRules(unittest.TestCase):
    """Every entry in rules/contexts.json has a case here."""

    def setUp(self):
        self.rules = load_contexts()

    def bind(self, mod, setting):
        b = bind(1, 18, mod=mod)
        return dataclasses.replace(b, source=dataclasses.replace(b.source, setting=setting))

    def test_photo_mode_controls_work_only_in_photo_mode(self):
        b = apply_contexts(self.bind("Photo Mode", "iNextTabKey:Controls"), self.rules)
        self.assertEqual((b.context, b.context_known), ("Photo Mode", True))
        pad = apply_contexts(self.bind("Photo Mode", "iResetGamePad:Controls"), self.rules)
        self.assertEqual(pad.context, "Photo Mode")

    def test_photo_mode_open_key_stays_gameplay(self):
        b = apply_contexts(self.bind("Photo Mode", "iOpenPhotoModeKey:Controls"), self.rules)
        self.assertEqual((b.context, b.context_known), ("Gameplay", False))

    def test_other_mods_are_untouched(self):
        b = self.bind("Some Other Mod", "iNextTabKey:Controls")
        self.assertIs(apply_contexts(b, self.rules), b)


if __name__ == "__main__":
    unittest.main()
