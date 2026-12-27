"""End-to-end scan of the synthetic modlist in tests/fixtures/modlist."""

import copy
import dataclasses
import json
import unittest

from keybind_manager import conflicts, scanner, view
from keybind_manager.keycodes import chord_label
from keybind_manager.model import BindStatus, ScanResult, Severity
from keybind_manager.scanner import (
    apply_contexts,
    framework_of,
    load_contexts,
    load_frameworks,
    scan,
)
from keybind_manager.vfs import DirVfs

from .helpers import MODLIST, bind

PRIORITY = [
    "Better Control Map",
    "Control Map Patch",
    "Dylbills Papyrus Functions",
    "Hotkey Mod",
    "One Click Power Attack",
    "Plain MCM Mod",
    "Save Global Mod",
    "True Directional Movement",
    "Wheeler",
]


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
        self.assertEqual(
            got,
            {
                (Severity.CONFLICT, ("Control Map Patch: Journal", "Hotkey Mod: Open menu")),
                (
                    Severity.OVERLAP,
                    ("Hotkey Mod: Toggle HUD", "One Click Power Attack: Power attack key"),
                ),
                (Severity.MODIFIER_WARNING, ("Control Map Patch: Sprint", "Wheeler: Open wheel")),
                (Severity.UNPAIRED, ("Wheeler: Dodge modifier",)),
                (Severity.SAME_MOD, ("Hotkey Mod: Cycle A", "Hotkey Mod: Cycle B")),
            },
        )

    def test_statuses(self):
        status = {(b.mod, b.action): b.status for b in self.result.binds}
        self.assertEqual(
            status[("One Click Power Attack", "Power attack key")], BindStatus.SET_IN_GAME
        )
        self.assertEqual(status[("True Directional Movement", "Target lock")], BindStatus.DEFAULT)
        self.assertEqual(
            status[("True Directional Movement", "Switch target left")], BindStatus.UNBOUND
        )
        self.assertEqual(status[("Hotkey Mod", "Never set")], BindStatus.NO_KEY)
        self.assertEqual(status[("Hotkey Mod", "Cleared key")], BindStatus.UNBOUND)

    def test_chords(self):
        chords = {
            (b.mod, b.action): chord_label(b.chord.code, b.chord.modifiers)
            for b in self.result.binds
            if b.chord
        }
        self.assertEqual(chords[("One Click Power Attack", "Power attack key")], "LShift + G")
        self.assertEqual(chords[("Wheeler", "Open wheel")], "LAlt + M")
        self.assertEqual(chords[("Control Map Patch", "Quicksave")], "F6")

    def test_hotkey_ownership_follows_the_winning_controlmap(self):
        for priority, winner, codes in [
            (["Better Control Map", "Control Map Patch"], "Control Map Patch", [0x02, 0x4F]),
            (["Control Map Patch", "Better Control Map"], "Better Control Map", [268]),
        ]:
            with self.subTest(winner=winner):
                result = scan(DirVfs(MODLIST, priority))
                hotkeys = [b for b in result.binds if b.action == "Hotkey1"]
                self.assertCountEqual([b.chord.code for b in hotkeys], codes)
                tree = view.build_tree(result, hidden=[])
                self.assertIn(("Gameplay", winner), [row.key for row in tree])
                for b in hotkeys:
                    self.assertEqual(b.source.origin, winner)
                    self.assertEqual(view.cell_text(b, "mod"), winner)
                    self.assertEqual(view.detail(b, result).mod, winner)
                # A second mod using 1 conflicts only when the keyboard bind wins.
                other = bind(10_000, code=0x02, mod="Other Mod")
                self.assertEqual(
                    [f.severity for f in conflicts.find(hotkeys + [other])],
                    [Severity.CONFLICT] if 0x02 in codes else [],
                )

    def test_library_mod_skipped_and_counted(self):
        self.assertNotIn("Dylbills Papyrus Functions", {b.mod for b in self.result.binds})
        self.assertEqual(self.result.skipped, {"Dylbills Papyrus Functions": 1})

    def test_cant_read(self):
        self.assertEqual(
            sorted(c.mod for c in self.result.cant_read), ["Plain MCM Mod", "Save Global Mod"]
        )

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
        self.assertEqual(
            framework_of("Dylbill's Papyrus Functions 7.3", fw), "Dylbills Papyrus Functions"
        )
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


class TestOverrides(unittest.TestCase):
    """Per-bind and per-mod context overrides, applied after the rules."""

    EMPTY = {"binds": {}, "mods": {}}

    @classmethod
    def setUpClass(cls):
        cls.base = scan(DirVfs(MODLIST, PRIORITY))

    def setUp(self):
        self.b = bind(1)
        self.rule = dataclasses.replace(self.b, context="Photo Mode", context_known=True)
        self.per_bind = {"binds": {self.b.stable_key: "Global"}, "mods": {"Mod A": "Menu Mode"}}
        self.per_mod = {"binds": {}, "mods": {"Mod A": "Menu Mode"}}

    def test_precedence(self):
        by_bind = scanner.apply_overrides(self.b, self.per_bind)
        self.assertEqual((by_bind.context, by_bind.override), ("Global", "bind"))
        by_mod = scanner.apply_overrides(self.b, self.per_mod)
        self.assertEqual((by_mod.context, by_mod.override), ("Menu Mode", "mod"))
        self.assertEqual(scanner.apply_overrides(self.rule, self.per_mod).context, "Menu Mode")
        self.assertIs(scanner.apply_overrides(self.b, self.EMPTY), self.b)
        self.assertIs(scanner.apply_overrides(self.rule, self.EMPTY), self.rule)

    def test_override_marks_the_bind(self):
        b = scanner.apply_overrides(self.b, self.per_bind)
        self.assertIs(b.context_known, True)
        self.assertEqual(b.detected_context, "Gameplay")
        self.assertIs(b.detected_known, False)
        r = scanner.apply_overrides(
            self.rule, self.per_bind | {"binds": {self.rule.stable_key: "Global"}}
        )
        self.assertEqual(r.detected_context, "Photo Mode")
        self.assertIs(r.detected_known, True)

    def test_override_is_reversible(self):
        o2 = {"binds": {}, "mods": {"Mod A": "Photo Mode"}}
        for start in (self.b, self.rule):
            applied = scanner.apply_overrides(start, self.per_bind)
            self.assertEqual(scanner.apply_overrides(applied, self.EMPTY), start)
            self.assertEqual(
                scanner.apply_overrides(applied, o2), scanner.apply_overrides(start, o2)
            )

    def test_stale_entries_are_ignored(self):
        o = {"binds": {"Gone|x": "Global"}, "mods": {"Gone": "Global"}}
        before = copy.deepcopy(o)
        self.assertIs(scanner.apply_overrides(self.b, o), self.b)
        self.assertEqual(o, before)

    def test_reapply_uses_the_overridden_context(self):
        other = dataclasses.replace(
            bind(2, 34, mod="Other", context="Menu Mode"), context_known=True
        )
        r = ScanResult([bind(1, 34, mod="Up"), other], [], {})
        self.assertEqual(scanner.reapply(r, self.EMPTY).findings, [])
        for ctx in ("Global", "Menu Mode"):
            o = {"binds": {}, "mods": {"Up": ctx}}
            out = scanner.reapply(r, o)
            self.assertEqual(
                [(f.severity, f.bind_ids) for f in out.findings], [(Severity.CONFLICT, (1, 2))], ctx
            )
            self.assertEqual(out.by_bind[1], out.findings, ctx)
            self.assertEqual(scanner.reapply(out, self.EMPTY).findings, [], ctx)

    def test_reapply_renumbers_identically_and_restores(self):
        o = {"binds": {}, "mods": {"Hotkey Mod": "Menu Mode"}}
        self.assertEqual(scanner.reapply(self.base, self.EMPTY), self.base)
        changed = scanner.reapply(self.base, o)
        self.assertEqual([b.id for b in changed.binds], [b.id for b in self.base.binds])
        self.assertTrue(any(b.override == "mod" for b in changed.binds))
        self.assertEqual(scanner.reapply(changed, self.EMPTY), self.base)

    def test_unbound_and_no_key_binds_stay_out_of_the_engine(self):
        unbound = bind(1, mod="A", status=BindStatus.UNBOUND)
        no_key = bind(2, mod="B", status=BindStatus.NO_KEY)
        both = [dataclasses.replace(b, chord=bind(9, 34).chord) for b in (unbound, no_key)]
        o = {"binds": {b.stable_key: "Global" for b in both}, "mods": {}}
        out = scanner.reapply(ScanResult(both, [], {}), o)
        self.assertEqual(out.findings, [])

    def test_a_mod_override_covers_a_bind_added_later(self):
        o = {"binds": {}, "mods": {"Up": "Global"}}
        first = scanner.reapply(ScanResult([bind(1, mod="Up")], [], {}), o)
        later = scanner.reapply(
            ScanResult([bind(1, mod="Up"), bind(2, 40, mod="Up", action="Added")], [], {}), o
        )
        self.assertEqual([b.context for b in first.binds], ["Global"])
        self.assertEqual([b.context for b in later.binds], ["Global", "Global"])


class TestOverrideStorage(unittest.TestCase):
    """The stored override string: tolerant loading, stable dumping."""

    EMPTY = {"binds": {}, "mods": {}}

    def test_load_valid(self):
        raw = '{"binds": {"A|x": "Global"}, "mods": {"A": "Menu Mode"}}'
        self.assertEqual(
            scanner.load_overrides(raw), {"binds": {"A|x": "Global"}, "mods": {"A": "Menu Mode"}}
        )

    def test_load_bad_input_is_no_overrides(self):
        for raw in (None, "", "not json", "[1]", "3", '{"binds": 3}', '{"mods": ["a"]}', 7):
            with self.subTest(raw=raw):
                self.assertEqual(scanner.load_overrides(raw), self.EMPTY)

    def test_load_drops_bad_entries(self):
        raw = '{"binds": {"a": 1, "b": "Global", "c": ""}, "mods": {"m": null}}'
        self.assertEqual(scanner.load_overrides(raw), {"binds": {"b": "Global"}, "mods": {}})

    def test_dump_round_trip(self):
        o = {"binds": {"A|x": "Global"}, "mods": {"B": "Menu Mode"}}
        self.assertEqual(scanner.load_overrides(scanner.dump_overrides(o)), o)
        self.assertEqual(set(json.loads(scanner.dump_overrides(o))), {"binds", "mods"})

    def test_with_override(self):
        o = {"binds": {"A|x": "Global"}, "mods": {}}
        before = copy.deepcopy(o)
        added = scanner.with_override(o, "mods", "B", "Menu Mode")
        self.assertEqual(added, {"binds": {"A|x": "Global"}, "mods": {"B": "Menu Mode"}})
        self.assertEqual(o, before)
        removed = scanner.with_override(added, "binds", "A|x", None)
        self.assertEqual(removed, {"binds": {}, "mods": {"B": "Menu Mode"}})
        self.assertEqual(scanner.with_override(removed, "binds", "Missing|y", None), removed)


if __name__ == "__main__":
    unittest.main()
