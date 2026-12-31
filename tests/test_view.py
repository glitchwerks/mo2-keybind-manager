"""What the dialog shows, checked on the golden scan without Qt."""

import os
import unittest
from dataclasses import replace

from keybind_manager import conflicts, scanner, view
from keybind_manager.model import GLOBAL, BindStatus, ScanResult, Severity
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
        self.assertEqual(view.modifier_note(sprint, RESULT), "Also modifier in 2 combos")
        combo = find("Immersive Equipment Displays", "Open UI")
        self.assertIs(view.row_severity(combo, RESULT), Severity.CONFLICT)
        self.assertEqual(view.modifier_note(combo, RESULT), "")

    def test_modifier_warning_lists_the_combos(self):
        sprint = find("Better Control Map", "Sprint")
        users = view.modifier_users(sprint, RESULT)
        self.assertEqual(
            {(o.mod, o.action) for o in users},
            {
                ("SSE Display Tweaks", "Toggle on-screen display"),
                ("Immersive Equipment Displays", "Open UI"),
            },
        )
        tip = view.modifier_tip(sprint, RESULT)
        self.assertTrue(tip.startswith("Also the modifier in:\n"))
        self.assertIn(
            "LAlt + M · SSE Display Tweaks · Toggle on-screen display · Gameplay (assumed)", tip
        )
        d = view.detail(sprint, RESULT)
        self.assertEqual(sorted(i for i, _ in d.modifier_of), sorted(o.id for o in users))
        self.assertNotIn(Severity.MODIFIER_WARNING, [sev for sev, _ in d.notes])
        combo = find("SSE Display Tweaks", "Toggle on-screen display")
        self.assertEqual(view.modifier_tip(combo, RESULT), "")  # only the bare key gets it

    def test_conflict_outranks_overlap(self):
        self.assertIs(
            view.row_severity(find("Immersive HUD", "Toggle HUD"), RESULT), Severity.CONFLICT
        )


class TestFilter(unittest.TestCase):
    def ids(self, flt):
        return {b.id for b in RESULT.binds if flt.accepts(b, RESULT)}

    def test_terms_are_anded_over_key_mod_and_action(self):
        got = self.ids(view.Filter("shift g"))
        self.assertEqual(got, {find("Open Animation Replacer", "Toggle UI").id})
        self.assertEqual(
            self.ids(view.Filter("wheeler pad")), {find("Wheeler", "Open wheel (pad)").id}
        )

    def test_device(self):
        got = self.ids(view.Filter(devices=frozenset({"Mouse"})))
        self.assertEqual(len(got), 3)
        self.assertNotIn(
            find("SmoothCam", "Toggle SmoothCam").id,
            self.ids(view.Filter(devices=frozenset({"Keyboard"}))),
        )  # unbound: All only

    def test_multiple_devices_are_alternatives_and_empty_includes_unbound(self):
        want = {"Keyboard", "Mouse"}
        self.assertEqual(
            self.ids(view.Filter(devices=frozenset(want))),
            {b.id for b in RESULT.binds if view.device(b) in want},
        )
        self.assertEqual(
            self.ids(view.Filter(devices=frozenset({"Keyboard", "Mouse", "Gamepad"}))),
            {b.id for b in RESULT.binds if view.device(b) is not None},
        )
        self.assertEqual(self.ids(view.Filter(devices=frozenset())), {b.id for b in RESULT.binds})

    def test_device_counts_ignore_selected_devices_and_keep_empty_choices(self):
        flt = view.Filter("mod:Wheeler", devices=frozenset({"Mouse"}))
        expected = {name: 0 for name in ("Keyboard", "Mouse", "Gamepad")}
        for row in RESULT.binds:
            if view.Filter("mod:Wheeler").accepts(row, RESULT) and view.device(row):
                expected[view.device(row)] += 1
        self.assertEqual(dict(view.device_counts(RESULT.binds, flt, RESULT)), expected)
        self.assertEqual(dict(view.device_counts([], flt, RESULT)), dict.fromkeys(expected, 0))

    def test_conflicts_only_keeps_warnings_and_unpaired(self):
        got = self.ids(view.Filter(conflicts_only=True))
        # 9 conflict binds, the LShift + G overlap, Sprint, the unpaired RCtrl
        self.assertEqual(len(got), 12)
        self.assertIn(find("Dual Wield Parrying", "Parry").id, got)
        self.assertNotIn(find("Photo Mode", "Toggle photo mode").id, got)

    def test_cell_text_names_an_unbound_set_in(self):
        self.assertEqual(view.cell_text(find("SmoothCam", "Toggle SmoothCam"), "set_in"), "Unbound")


class TestGroups(unittest.TestCase):
    def test_by_key_conflicts_first_then_code_then_unpaired_and_unbound(self):
        groups = view.group(RESULT.binds, RESULT, "Key")
        titles = [g.title for g in groups]
        self.assertEqual(titles[:4], ["F", "G", "M", "Mouse 4"])
        self.assertEqual(
            [g.device for g in groups[:4]], ["Keyboard", "Keyboard", "Keyboard", "Mouse"]
        )
        self.assertEqual(titles[-2:], [view.UNPAIRED_GROUP, view.UNBOUND_GROUP])
        self.assertEqual(sum(len(g.binds) for g in groups), 19)
        g = groups[1]
        self.assertEqual(g.sub, "3 binds")
        self.assertIn(
            "3 binds · G ×2 in Gameplay: Immersive HUD, True Directional "
            "Movement · LShift + G overlaps bare G in Gameplay",
            g.tooltip,
        )
        e = next(g for g in groups if g.title == "E")
        self.assertEqual(e.sub, "2 binds")
        self.assertIn("different contexts, no conflict", e.tooltip)
        self.assertIsNone(e.severity)
        self.assertEqual(groups[-2].sub, "1 bind")
        self.assertEqual(groups[-1].sub, "1 bind")

    def test_key_identity_distinguishes_equal_labels_on_different_devices(self):
        from keybind_manager.keycodes import name_to_code

        binds = [bind(1, name_to_code("A")), bind(2, name_to_code("A", "gamepad"))]
        result = ScanResult(binds, [], {})
        first, second = view.group(binds, result, "Key")
        self.assertEqual((first.title, second.title), ("A", "A"))
        self.assertEqual((first.device, second.device), ("Keyboard", "Gamepad"))
        self.assertNotEqual(first.identity, second.identity)
        self.assertIn("Gamepad", second.tooltip)

    def test_by_mod_and_none(self):
        groups = view.group(RESULT.binds, RESULT, "Mod")
        self.assertEqual(len(groups), 12)
        self.assertIs(groups[0].severity, Severity.CONFLICT)
        self.assertTrue(all(g.title == g.binds[0].mod and not g.device for g in groups))
        self.assertTrue(
            all(g.sub == f"{len(g.binds)} bind{'s' if len(g.binds) != 1 else ''}" for g in groups)
        )
        flat = view.group(RESULT.binds, RESULT, "None")
        self.assertEqual(len(flat), 1)
        self.assertEqual(flat[0].title, "")

    def test_sort_inside_groups(self):
        flat = view.group(RESULT.binds, RESULT, "None", "mod", descending=True)[0].binds
        mods = [b.mod.casefold() for b in flat]
        self.assertEqual(mods, sorted(mods, reverse=True))
        keyed = view.group(RESULT.binds, RESULT, "None", "key")[0].binds
        self.assertIsNone(keyed[-1].chord)  # no-key rows sort last


class TestContexts(unittest.TestCase):
    def test_same_mod_note_does_not_hide_an_assumed_conflict(self):
        binds = [
            bind(1, 24, mod="A"),
            bind(2, 24, mod="A"),
            bind(3, 24, mod="B", status=BindStatus.PLUGIN_DEFAULT),
        ]
        result = self.result(binds)
        warnings = view.Filter(conflicts_only=True)
        self.assertIs(view.row_severity(binds[0], result), Severity.SAME_MOD)
        self.assertEqual([b.id for b in binds if warnings.accepts(b, result)], [])

        shown = view.with_assumed_defaults(result)
        self.assertEqual([b.id for b in binds if warnings.accepts(b, shown)], [1, 2, 3])
        self.assertIs(view.row_severity(binds[0], shown), Severity.ASSUMED)

    def test_assumed_exact_match_preserves_the_original_confirmed_group(self):
        default = bind(3, 24, mod="C", status=BindStatus.PLUGIN_DEFAULT)
        result = self.result([bind(1, 24), bind(2, 24, mod="B"), default])
        shown = view.with_assumed_defaults(result)
        self.assertEqual(scanner.summary(shown), scanner.summary(result))
        self.assertEqual(
            [(f.severity, f.bind_ids) for f in shown.findings],
            [(Severity.CONFLICT, (1, 2)), (Severity.ASSUMED, (1, 2, 3))],
        )
        self.assertTrue(view.Filter(conflicts_only=True).accepts(default, shown))
        self.assertNotIn(3, result.by_bind)
        self.assertFalse(view.with_assumed_defaults(view.visible(result, {"Gameplay"})).findings)

    @staticmethod
    def result(binds):
        findings = conflicts.find(binds)
        return ScanResult(binds, findings, conflicts.by_bind(findings))

    def test_hidden_mod_leaves_no_rows_or_confirmed_or_assumed_pair(self):
        binds = [
            bind(1, 24, mod="A"),
            bind(2, 24, mod="B"),
            bind(3, 24, mod="A", status=BindStatus.PLUGIN_DEFAULT),
            bind(4, 24, mod="A", context=GLOBAL),
            bind(5, 24, mod="C", context="Menu"),
        ]
        result = self.result(binds)
        shown = view.visible(result, set(), {"A"}, assume_defaults=True)
        self.assertEqual([b.id for b in shown.binds], [2, 5])
        self.assertEqual([b.id for b in result.binds], [1, 2, 3, 4, 5])
        tree = view.build_tree(result, {"Menu"}, {"A"})
        self.assertEqual(
            [(r.context, r.mod, r.binds) for r in tree],
            [
                ("All", None, 1),
                ("Gameplay", None, 1),
                ("Gameplay", "B", 1),
                ("Menu", None, 1),
                ("Menu", "C", 1),
            ],
        )
        self.assertFalse(shown.findings)
        self.assertFalse(shown.by_bind)
        self.assertTrue(result.findings)
        shown = view.visible(result, {"Menu"}, {"B"}, assume_defaults=True)
        self.assertEqual([b.id for b in shown.binds], [1, 3, 4])
        self.assertEqual(
            [(f.severity, f.bind_ids) for f in shown.findings], [(Severity.SAME_MOD, (1, 4))]
        )

    def test_hidden_unpaired_modifier_leaves_no_row_or_warning(self):
        result = self.result([bind(1, mod="A", unpaired=29), bind(2, mod="B", unpaired=42)])
        shown = view.visible(result, set(), {"A"})
        self.assertEqual(scanner.summary(shown).unpaired, 1)
        self.assertEqual([b.id for b in shown.binds], [2])
        self.assertEqual(set(shown.by_bind), {2})

    def test_hidden_mod_leaves_a_three_way_conflict_between_the_other_two(self):
        result = self.result([bind(1, 24, mod="A"), bind(2, 24, mod="B"), bind(3, 24, mod="C")])
        shown = view.visible(result, set(), {"A"})
        self.assertEqual([f.bind_ids for f in shown.findings], [(2, 3)])
        self.assertEqual(scanner.summary(shown).conflict_binds, 2)
        self.assertEqual(scanner.summary(shown).binds, 2)
        self.assertEqual(scanner.summary(shown).sources, 2)
        self.assertFalse(view.visible(result, set(), {"A", "B"}).findings)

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


class TestFooter(unittest.TestCase):
    def test_one_line_with_the_lists_in_details(self):
        from keybind_manager.model import CantRead

        r = ScanResult(
            [],
            [],
            {},
            cant_read=[CantRead(f"Mod {i}", "save") for i in range(8)],
            skipped={"MCM Helper": 20},
        )
        self.assertEqual(
            view.footer_text(r),
            "Some saved keys may be unavailable. 8 mods can't be read. 20 library binds skipped.",
        )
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
        binds = [
            replace(base, id=i, mod=m, action=a)
            for i, (m, a) in enumerate(
                [
                    ("Skyrim", "Jump"),
                    ("SmoothCam", "Next preset"),
                    ("Skyrim", "Activate"),
                    ("Skyrim", "Ready weapon"),
                    ("Skyrim", "Jump"),
                ],
                start=100,
            )
        ]
        binds.append(binds[0])  # the same bind met twice (a Global in two contexts)
        self.assertEqual(
            view.fold_by_mod(binds),
            ["Skyrim ×4 · Jump, Activate, Ready weapon, Jump", "SmoothCam · Next preset"],
        )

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


class TestOverrideText(unittest.TestCase):
    NONE = {"binds": {}, "mods": {}}

    def overridden(self, b, scope="binds", context="Global"):
        key = b.stable_key if scope == "binds" else b.mod
        o = {"binds": {}, "mods": {}}
        o[scope][key] = context
        return scanner.apply_overrides(b, o)

    def test_context_text_for_an_override(self):
        plain = bind(1)
        self.assertEqual(view.context_text(self.overridden(plain)), "Global (set by you)")
        self.assertEqual(view.context_text(plain), "Gameplay (assumed)")
        known = replace(bind(2), context="Photo Mode", context_known=True)
        self.assertEqual(view.context_text(known), "Photo Mode")

    def test_detected_text_and_tip(self):
        plain = bind(1)
        b = self.overridden(plain)
        self.assertEqual(view.detected_text(b), "Gameplay (assumed)")
        self.assertEqual(view.context_tip(b), "Set by you. Detected: Gameplay (assumed).")
        self.assertEqual(view.detected_text(plain), "")
        self.assertEqual(
            view.context_tip(plain),
            "Mod files don't record where a key works; Gameplay is assumed.",
        )
        known = replace(bind(2), context="Photo Mode", context_known=True)
        self.assertEqual(view.context_tip(known), "")

    def test_detail_carries_the_override(self):
        plain = bind(1)
        b = self.overridden(plain)
        d = view.detail(b, ScanResult([b], [], {}))
        self.assertEqual((d.detected, d.override), ("Gameplay (assumed)", "bind"))
        self.assertIn(("Context", "Global (set by you)"), d.grid)
        p = view.detail(plain, ScanResult([plain], [], {}))
        self.assertEqual((p.detected, p.override), ("", ""))

    def test_detected_label_and_override_label(self):
        plain = bind(1)
        by_bind = self.overridden(plain)
        by_mod = self.overridden(plain, "mods")
        self.assertEqual(view.detected_label(by_bind), "Gameplay (assumed)")
        self.assertEqual(view.override_label(by_bind), "Global")
        self.assertEqual(view.override_label(by_mod), "Global (set by you, mod)")
        self.assertEqual(view.override_label(plain), "")
        self.assertEqual(view.detected_label(plain), "Gameplay (assumed)")
        known = replace(bind(2), context="Photo Mode", context_known=True)
        self.assertEqual(view.detected_label(known), "Photo Mode")
        self.assertEqual(view.detected_label(self.overridden(known)), "Photo Mode")

    def test_context_choices(self):
        photo = replace(bind(3), context="Photo Mode", context_known=True)
        binds = [bind(1), bind(2, context="Menu Mode"), self.overridden(photo)]
        self.assertEqual(
            view.context_choices(binds), ["Global", "Gameplay", "Menu Mode", "Photo Mode"]
        )
        self.assertEqual(view.context_choices([bind(1), bind(2, context="Menu Mode")])[0], "Global")

    def test_context_choices_keep_a_stored_context_no_bind_has(self):
        b = self.overridden(bind(1), context="Gone Mode")
        self.assertIn("Gone Mode", view.context_choices([b]))


class TestModRows(unittest.TestCase):
    NONE = {"binds": {}, "mods": {}}

    def applied(self, binds, overrides=None):
        o = overrides or self.NONE
        return [scanner.apply_overrides(b, o) for b in binds]

    def rows(self, binds, overrides=None, **kw):
        o = overrides or self.NONE
        return view.mod_rows(self.applied(binds, o), o, **kw)

    def mod_a(self):
        return [bind(1, 30, mod="Mod A", action="Toggle"), bind(2, 31, mod="Mod A", action="Aim")]

    def mod_b(self):
        return [
            bind(3, 32, mod="Mod B", action="Open"),
            bind(4, 33, mod="Mod B", action="Close", context="Menu Mode"),
        ]

    def test_a_mod_with_one_detected_context(self):
        (row,) = self.rows(self.mod_a())
        self.assertEqual(row.mod, "Mod A")
        self.assertEqual(row.context, "Gameplay")
        self.assertEqual(row.detected, ("Gameplay",))
        self.assertEqual(row.mod_override, "")
        self.assertEqual(row.own_count, 0)
        self.assertEqual([k.action for k in row.keys], ["Aim", "Toggle"])

    def test_a_mod_with_mixed_detected_contexts(self):
        (row,) = self.rows(self.mod_b())
        self.assertEqual(row.context, "Mixed")
        self.assertEqual(row.context, view.MIXED)
        self.assertEqual(row.detected, ("Gameplay", "Menu Mode"))

    def test_a_mod_override_replaces_mixed(self):
        o = {"binds": {}, "mods": {"Mod B": "Global"}}
        (row,) = self.rows(self.mod_b(), o)
        self.assertEqual(row.context, "Global")
        self.assertEqual(row.mod_override, "Global")
        self.assertEqual(row.detected, ("Gameplay", "Menu Mode"))
        self.assertEqual({k.effective for k in row.keys}, {"Global"})
        self.assertEqual({k.own for k in row.keys}, {""})

    def test_a_per_key_override_does_not_move_the_mod(self):
        binds = self.mod_a()
        o = {"binds": {binds[0].stable_key: "Global"}, "mods": {}}
        (row,) = self.rows(binds, o)
        self.assertEqual(row.context, "Gameplay")
        self.assertEqual(row.own_count, 1)
        (key,) = [k for k in row.keys if k.stable_key == binds[0].stable_key]
        self.assertEqual(key.own, "Global")
        self.assertEqual(key.effective, "Global")
        self.assertEqual(key.detected, "Gameplay (assumed)")
        other = [k for k in row.keys if k is not key][0]
        self.assertEqual(other.own, "")

    def test_key_row_carries_the_key_text(self):
        binds = self.mod_a()
        (row,) = self.rows(binds)
        k = [k for k in row.keys if k.stable_key == binds[0].stable_key][0]
        mods, key = view.key_parts(binds[0])
        self.assertEqual((k.mods, k.key), (tuple(mods), key))

    def groupable(self):
        binds = [
            bind(1, 30, mod="Zed", context="Menu Mode"),
            bind(2, 31, mod="Glob"),
            bind(3, 32, mod="Plain B"),
            bind(4, 33, mod="Plain A"),
            bind(5, 34, mod="Mix", context="Gameplay"),
            bind(6, 35, mod="Mix", context="Menu Mode"),
        ]
        o = {"binds": {}, "mods": {"Glob": "Global"}}
        return self.rows(binds, o)

    def test_group_order(self):
        rows = self.groupable()
        groups = view.group_mods(rows, "Context")
        self.assertEqual([g.name for g in groups], ["Global", "Gameplay", "Menu Mode", "Mixed"])
        gameplay = groups[1]
        self.assertEqual([m.mod for m in gameplay.mods], ["Plain A", "Plain B"])
        none = view.group_mods(rows, "None")
        self.assertEqual(len(none), 1)
        self.assertEqual(none[0].name, "")
        self.assertEqual(
            [m.mod for m in none[0].mods], ["Glob", "Mix", "Plain A", "Plain B", "Zed"]
        )

    def test_empty_groups_are_absent(self):
        groups = view.group_mods(self.rows(self.mod_a()), "Context")
        self.assertEqual([g.name for g in groups], ["Gameplay"])

    def test_group_counts(self):
        binds = [bind(i, 30 + i, mod=f"M{i % 3}") for i in range(1, 10)]
        (group,) = view.group_mods(self.rows(binds), "Context")
        self.assertEqual(group.key_count, 9)
        self.assertEqual(view.group_label(group), "3 mods · 9 keys")
        one = view.group_mods(self.rows([bind(1, 30)]), "Context")[0]
        self.assertEqual(view.group_label(one), "1 mod · 1 key")

    def test_text_filter(self):
        binds = self.mod_a() + self.mod_b()
        by_mod = self.rows(binds, text="mod a")
        self.assertEqual([r.mod for r in by_mod], ["Mod A"])
        self.assertEqual(len(by_mod[0].keys), 2)
        by_action = self.rows(binds, text="TOGGLE")
        self.assertEqual([r.mod for r in by_action], ["Mod A"])
        self.assertEqual([k.action for k in by_action[0].keys], ["Toggle"])
        self.assertEqual([r.mod for r in self.rows(binds, text="")], ["Mod A", "Mod B"])

    def test_overridden_only(self):
        a = self.mod_a()
        binds = a + self.mod_b() + [bind(9, 50, mod="Mod C")]
        o = {"binds": {a[0].stable_key: "Global"}, "mods": {"Mod B": "Global"}}
        rows = self.rows(binds, o, overridden_only=True)
        self.assertEqual([r.mod for r in rows], ["Mod A", "Mod B"])
        self.assertEqual([k.stable_key for k in rows[0].keys], [a[0].stable_key])
        self.assertEqual(len(rows[1].keys), 2)
        self.assertEqual(self.rows(binds, overridden_only=True), [])

    def test_override_counts(self):
        a = self.mod_a()
        binds = a + self.mod_b()
        o = {
            "binds": {a[0].stable_key: "Global", a[1].stable_key: "Menu Mode", "Gone|x": "Global"},
            "mods": {"Mod B": "Global", "Gone Mod": "Global"},
        }
        self.assertEqual(view.override_counts(self.applied(binds, o), o), (1, 2))
        self.assertEqual(view.override_counts(self.applied(binds), self.NONE), (0, 0))


if __name__ == "__main__":
    unittest.main()
