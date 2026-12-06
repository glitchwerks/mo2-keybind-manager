"""What the dialog shows, checked on the golden scan without Qt."""
import os
import unittest

from keybind_manager import conflicts, view
from keybind_manager.model import GLOBAL, ScanResult, Severity
from keybind_manager.scanner import scan
from keybind_manager.vfs import DirVfs

from .helpers import FIXTURES, bind

RESULT = scan(DirVfs(os.path.join(FIXTURES, "golden")))
BY_ACTION = {(b.mod, b.action): b for b in RESULT.binds}


def find(mod, action):
    return BY_ACTION[(mod, action)]


class TestMarks(unittest.TestCase):
    def test_overlap_marks_the_combo_not_the_bare_key(self):
        combo = find("Open Animation Replacer", "Toggle UI")
        bare = find("Better Control Map", "Quick Map")
        self.assertIs(view.row_severity(combo, RESULT), Severity.OVERLAP)
        self.assertIsNone(view.row_severity(bare, RESULT))

    def test_modifier_warning_marks_the_bare_key(self):
        sprint = find("Better Control Map", "Sprint")
        self.assertIs(view.row_severity(sprint, RESULT), Severity.MODIFIER_WARNING)
        self.assertEqual(view.modifier_note(sprint, RESULT),
                         "Modifier warning: also the modifier in 2 combos")
        combo = find("Immersive Equipment Displays", "Open UI")
        self.assertIs(view.row_severity(combo, RESULT), Severity.CONFLICT)
        self.assertEqual(view.modifier_note(combo, RESULT), "")

    def test_modifier_warning_lists_the_combos(self):
        sprint = find("Better Control Map", "Sprint")
        users = view.modifier_users(sprint, RESULT)
        self.assertEqual({(o.mod, o.action) for o in users},
                         {("SSE Display Tweaks", "Toggle on-screen display"),
                          ("Immersive Equipment Displays", "Open UI")})
        tip = view.modifier_tip(sprint, RESULT)
        self.assertTrue(tip.startswith("Also the modifier in:\n"))
        self.assertIn("LAlt + M · SSE Display Tweaks · Toggle on-screen display · "
                      "Gameplay (assumed)", tip)
        d = view.detail(sprint, RESULT)
        self.assertEqual(sorted(i for i, _ in d.modifier_of), sorted(o.id for o in users))
        self.assertNotIn(Severity.MODIFIER_WARNING, [sev for sev, _ in d.notes])
        combo = find("SSE Display Tweaks", "Toggle on-screen display")
        self.assertEqual(view.modifier_tip(combo, RESULT), "")   # only the bare key gets it

    def test_conflict_outranks_overlap(self):
        self.assertIs(view.row_severity(find("Immersive HUD", "Toggle HUD"), RESULT),
                      Severity.CONFLICT)


class TestFilter(unittest.TestCase):
    def ids(self, flt):
        return {b.id for b in RESULT.binds if flt.accepts(b, RESULT)}

    def test_terms_are_anded_over_key_mod_and_action(self):
        got = self.ids(view.Filter("shift g"))
        self.assertEqual(got, {find("Open Animation Replacer", "Toggle UI").id})
        self.assertEqual(self.ids(view.Filter("wheeler pad")),
                         {find("Wheeler", "Open wheel (pad)").id})

    def test_device(self):
        got = self.ids(view.Filter(device="Mouse"))
        self.assertEqual(len(got), 3)
        self.assertNotIn(find("SmoothCam", "Toggle SmoothCam").id,
                         self.ids(view.Filter(device="Keyboard")))   # unbound: All only

    def test_conflicts_only_keeps_warnings_and_unpaired(self):
        got = self.ids(view.Filter(conflicts_only=True))
        # 9 conflict binds, the LShift + G overlap, Sprint, the unpaired RCtrl
        self.assertEqual(len(got), 12)
        self.assertIn(find("Dual Wield Parrying", "Parry").id, got)
        self.assertNotIn(find("Photo Mode", "Toggle photo mode").id, got)

    def test_header_filter_hides_excluded_cell_texts(self):
        got = self.ids(view.Filter(excluded={"source": frozenset({"controlmap.txt"}),
                                             "mod": frozenset({"Wheeler"})}))
        self.assertEqual(len(got), 19 - 5 - 2)
        self.assertNotIn(find("Wheeler", "Open wheel (pad)").id, got)

    def test_column_values_count_cells_as_shown(self):
        self.assertEqual(view.column_values(RESULT.binds, "source"),
                         [("controlmap.txt", 5), ("MCM hotkey", 3), ("MCM keymap", 5),
                          ("SKSE plugin", 6)])
        contexts = dict(view.column_values(RESULT.binds, "context"))
        self.assertEqual(contexts["Gameplay (assumed)"], 14)
        self.assertEqual(view.cell_text(find("SmoothCam", "Toggle SmoothCam"), "set_in"),
                         "Unbound")


class TestGroups(unittest.TestCase):
    def test_by_key_conflicts_first_then_code_then_unpaired_and_unbound(self):
        groups = view.group(RESULT.binds, RESULT, "Key")
        titles = [g.title for g in groups]
        self.assertEqual(titles[:4], ["F (Keyboard)", "G (Keyboard)", "M (Keyboard)",
                                      "Mouse 4 (Mouse)"])
        self.assertEqual(titles[-2:], [view.UNPAIRED_GROUP, view.UNBOUND_GROUP])
        self.assertEqual(sum(len(g.binds) for g in groups), 19)
        g = groups[1]
        self.assertEqual(g.sub, "3 binds · G ×2 in Gameplay: Immersive HUD, True Directional "
                                "Movement · LShift + G overlaps bare G in Gameplay")
        e = next(g for g in groups if g.title == "E (Keyboard)")
        self.assertEqual(e.sub, "2 binds · different contexts, no conflict")
        self.assertIsNone(e.severity)

    def test_by_mod_and_none(self):
        groups = view.group(RESULT.binds, RESULT, "Mod")
        self.assertEqual(len(groups), 12)
        self.assertIs(groups[0].severity, Severity.CONFLICT)
        flat = view.group(RESULT.binds, RESULT, "None")
        self.assertEqual(len(flat), 1)
        self.assertEqual(flat[0].title, "")

    def test_sort_inside_groups(self):
        flat = view.group(RESULT.binds, RESULT, "None", "mod", descending=True)[0].binds
        mods = [b.mod.casefold() for b in flat]
        self.assertEqual(mods, sorted(mods, reverse=True))
        keyed = view.group(RESULT.binds, RESULT, "None", "key")[0].binds
        self.assertIsNone(keyed[-1].chord)          # no-key rows sort last


class TestContexts(unittest.TestCase):
    @staticmethod
    def result(binds):
        findings = conflicts.find(binds)
        return ScanResult(binds, findings, conflicts.by_bind(findings))

    def test_gameplay_and_global_lead_then_by_name(self):
        r = self.result([bind(1, 30, context="Menu Mode"), bind(2, 31, context=GLOBAL),
                         bind(3, 32), bind(4, 33, context="Creations Menu"), bind(5, 34)])
        self.assertEqual(view.contexts(r), [("Gameplay", 2), (GLOBAL, 1), ("Creations Menu", 1),
                                            ("Menu Mode", 1)])

    def test_hidden_context_leaves_the_binds_and_the_findings(self):
        enb = bind(1, 88, mod="ENB", context=GLOBAL)
        menu = bind(2, 88, mod="Menu Mod", context="Creations Menu")
        play = bind(3, 88, mod="Play Mod")
        r = self.result([enb, menu, play])
        self.assertEqual(sorted(f.bind_ids for f in r.findings), [(1, 2), (1, 3)])
        shown = view.visible(r, {"Creations Menu"})
        self.assertEqual([b.id for b in shown.binds], [1, 3])
        self.assertEqual([f.bind_ids for f in shown.findings], [(1, 3)])
        self.assertEqual(set(shown.by_bind), {1, 3})
        self.assertIs(view.visible(r, set()), r)
        self.assertIs(view.visible(r, {"Not in this scan"}), r)

    def test_a_context_tab_shows_its_binds_and_global_ones(self):
        enb = bind(1, 88, mod="ENB", context=GLOBAL)
        menu = bind(2, 88, mod="Menu Mod", context="Menu Mode")
        play = bind(3, 30, mod="Play Mod")
        play2 = bind(4, 30, mod="Other Mod")
        r = self.result([enb, menu, play, play2])
        self.assertEqual([b.id for b in r.binds if view.in_tab(b, "Menu Mode")], [1, 2])
        self.assertEqual([b.id for b in r.binds if view.in_tab(b, view.ALL_CONTEXTS)],
                         [1, 2, 3, 4])
        self.assertEqual(view.tab_conflicts(r, "Gameplay"), 3)    # 3 + 4, and ENB vs Menu Mode
        self.assertEqual(view.tab_conflicts(r, "Menu Mode"), 2)


class TestFooter(unittest.TestCase):
    def test_one_line_with_the_lists_in_details(self):
        from keybind_manager.model import CantRead
        r = ScanResult([], [], {}, cant_read=[CantRead(f"Mod {i}", "save") for i in range(8)],
                       skipped={"MCM Helper": 20})
        self.assertEqual(view.footer_text(r), "This list may be incomplete: binds stored in "
                         "save games can't be read. 8 mods can't be read. 20 library binds "
                         "skipped.")
        details = view.footer_details(r)
        self.assertIn("Can't read (8), save:\n• Mod 0\n", details)
        self.assertIn("• MCM Helper: 20 binds", details)
        self.assertTrue(details.startswith(view.LIMITS))


class TestDetail(unittest.TestCase):
    def test_conflict_and_overlap_callouts(self):
        d = view.detail(find("SSE Display Tweaks", "Toggle on-screen display"), RESULT)
        self.assertEqual((d.modifiers, d.key), (["LAlt"], "M"))
        self.assertEqual(d.conflicts, ["Immersive Equipment Displays · Open UI"])
        self.assertEqual(d.overlaps, ["M · Better Control Map · Quick Map"])
        self.assertEqual(d.notes, [])
        self.assertIn(("Modifier", "LAlt (56)"), d.grid)

    def test_conflicts_from_one_mod_fold_into_one_line(self):
        from dataclasses import replace
        base = find("Immersive HUD", "Toggle HUD")
        binds = [replace(base, id=i, mod=m, action=a) for i, (m, a) in enumerate(
            [("Skyrim", "Jump"), ("SmoothCam", "Next preset"), ("Skyrim", "Activate"),
             ("Skyrim", "Ready weapon"), ("Skyrim", "Jump")], start=100)]
        binds.append(binds[0])     # the same bind met twice (a Global in two contexts)
        self.assertEqual(view.fold_by_mod(binds),
                         ["Skyrim ×4 · Jump, Activate, Ready weapon, Jump",
                          "SmoothCam · Next preset"])

    def test_layers_and_modifier_text(self):
        d = view.detail(find("Immersive Equipment Displays", "Open UI"), RESULT)
        self.assertEqual(len(d.layers), 1)
        self.assertIn("Immersive Equipment Displays · Mod file", d.layers[0])
        hud = view.detail(find("Immersive HUD", "Toggle HUD"), RESULT)
        self.assertIn(("Modifier", "none (MCM Helper hotkeys can't store one)"), hud.grid)

    def test_unpaired_and_unbound(self):
        parry = find("Dual Wield Parrying", "Parry")
        self.assertEqual(view.key_text(parry), "RCtrl + ?")
        self.assertEqual(view.set_in_text(parry), "Unpaired")
        d = view.detail(parry, RESULT)
        self.assertEqual(d.notes[0][0], Severity.UNPAIRED)
        unbound = find("SmoothCam", "Toggle SmoothCam")
        self.assertEqual(view.key_text(unbound), "—")
        self.assertEqual(view.set_in_text(unbound), "Unbound")


if __name__ == "__main__":
    unittest.main()
