"""Effective winning-source filters, independently of displayed binding status."""

import unittest
from dataclasses import replace

from keybind_manager import view
from keybind_manager.model import BindStatus, ScanResult, SetIn

from .helpers import bind

SOURCE_OPTIONS = {
    "ENB",
    "ReShade",
    "controlmap.txt",
    "MCM hotkey",
    "MCM keymap",
    "MCM saved keymap",
    "SKSE plugin",
    "Quest script",
    "Skyrim save",
    "SKSE co-save",
    "Papyrus keymap",
    "Papyrus JSON keymap",
}
SET_IN_OPTIONS = {
    "Mod default",
    "Plugin default",
    "Save game",
    "Mod file",
    "Overwrite",
    "Game default",
    "Game root",
    "Custom (in-game)",
    "File/Disk",
}


def with_zeros(options, observed):
    return dict.fromkeys(options, 0) | observed


class TestSourceFilters(unittest.TestCase):
    def setUp(self):
        original = bind(1, 32, mod="Saved owner")
        saved = replace(original.source, kind="Papyrus keymap", set_in=SetIn.SAVE)
        default = replace(original.source, kind="MCM keymap", set_in=SetIn.MOD_DEFAULT)
        self.rows = [
            replace(original, source=saved, layers=(default,)),
            replace(original, id=2, chord=None, status=BindStatus.UNBOUND, source=saved),
            replace(original, id=3, mod="Default owner", source=default),
            replace(
                original,
                id=4,
                mod="Native owner",
                source=replace(original.source, kind="SKSE plugin", set_in=SetIn.MOD_FILE),
            ),
        ]
        self.result = ScanResult(self.rows, [], {})

    def ids(self, **kwargs):
        flt = view.Filter(**kwargs)
        self.assertIsNone(flt.error)
        return {b.id for b in self.rows if flt.accepts(b, self.result)}

    def test_source_and_provenance_are_distinct_and_effective(self):
        self.assertEqual(self.ids(sources=frozenset({"Papyrus keymap"})), {1, 2})
        self.assertEqual(self.ids(sources=frozenset({"MCM keymap"})), {3})
        self.assertEqual(self.ids(set_ins=frozenset({"Save game"})), {1, 2})
        self.assertEqual(view.set_in_text(self.rows[1]), "Unbound")

    def test_within_facet_or_across_facets_and_existing_filters(self):
        self.assertEqual(
            self.ids(
                sources=frozenset({"Papyrus keymap", "SKSE plugin"}),
                set_ins=frozenset({"Save game", "Mod file"}),
                devices=frozenset({"Keyboard"}),
                text="owner",
            ),
            {1, 4},
        )
        self.assertEqual(
            self.ids(sources=frozenset({"MCM keymap"}), set_ins=frozenset({"Save game"})), set()
        )

    def test_boolean_query_and_winning_provenance(self):
        self.assertEqual(self.ids(text='SOURCE:"papyrus keymap" AND setin:"SAVE GAME"'), {1, 2})
        self.assertEqual(
            self.ids(text='(source:"SKSE plugin" OR source:"MCM keymap") NOT setin:"Mod file"'), {3}
        )
        self.assertEqual(self.ids(text='source:"MCM keymap" OR setin:"Save game"'), {1, 2, 3})

    def test_counts_ignore_own_facet_and_retain_unavailable_selections(self):
        flt = view.Filter(
            sources=frozenset({"Papyrus keymap", "Gone"}),
            set_ins=frozenset({"Save game", "Overwrite"}),
        )
        self.assertEqual(
            dict(view.source_counts(self.rows, flt, self.result)),
            with_zeros(SOURCE_OPTIONS, {"Gone": 0, "Papyrus keymap": 2}),
        )
        self.assertEqual(
            dict(view.set_in_counts(self.rows, flt, self.result)),
            with_zeros(SET_IN_OPTIONS, {"Save game": 2}),
        )

    def test_supported_choices_visible_even_without_any_scan_rows(self):
        result = ScanResult([], [], {})
        self.assertEqual(
            dict(view.source_counts([], view.Filter(), result)), with_zeros(SOURCE_OPTIONS, {})
        )
        self.assertEqual(
            dict(view.set_in_counts([], view.Filter(), result)), with_zeros(SET_IN_OPTIONS, {})
        )

    def test_observed_unknown_choices_remain_visible_outside_scope(self):
        other = replace(
            self.rows[0],
            id=5,
            source=replace(
                self.rows[0].source, kind="Other source", set_in=SetIn.SCRIPT_DECLARATION
            ),
        )
        result = ScanResult(self.rows + [other], [], {})
        self.assertEqual(
            dict(view.source_counts(self.rows, view.Filter(), result)).get("Other source"), 0
        )
        self.assertEqual(
            dict(view.set_in_counts(self.rows, view.Filter(), result)).get("Script declaration"), 0
        )

    def test_file_disk_includes_each_disk_provenance_not_save_or_layers(self):
        json = replace(
            self.rows[1],
            id=5,
            source=replace(self.rows[1].source, kind="Papyrus JSON keymap", set_in=SetIn.OVERWRITE),
            layers=(self.rows[0].source,),
        )
        original = self.rows[2]
        disk_rows = [
            replace(original, id=id, source=replace(original.source, set_in=provenance))
            for id, provenance in (
                (6, SetIn.PLUGIN_DEFAULT),
                (7, SetIn.GAME_DEFAULT),
                (8, SetIn.GAME_ROOT),
                (9, SetIn.CUSTOM_INGAME),
                (10, SetIn.SCRIPT_DECLARATION),
            )
        ]
        self.rows += [json, *disk_rows]
        self.result = ScanResult(self.rows, [], {})
        self.assertEqual(self.ids(set_ins=frozenset({"File/Disk"})), set(range(3, 11)))
        self.assertEqual(self.ids(set_ins=frozenset({"Save game"})), {1, 2})
        self.assertEqual(self.ids(set_ins=frozenset({"File/Disk", "Overwrite"})), set(range(3, 11)))
        self.assertEqual(self.ids(set_ins=frozenset({"File/Disk", "Save game"})), set(range(1, 11)))
        self.assertEqual(
            self.ids(
                sources=frozenset({"Papyrus keymap", "Papyrus JSON keymap"}),
                set_ins=frozenset({"File/Disk"}),
            ),
            {5},
        )
        self.assertEqual(self.ids(set_ins=frozenset({"File/Disk"}), text='setin:"Mod file"'), {4})
        self.assertEqual(self.ids(text='setin:"File/Disk"'), set())
        self.assertEqual(self.ids(text='source:"Papyrus JSON keymap" AND setin:Overwrite'), {5})

    def test_file_disk_counts_ignore_own_choice_and_respect_other_facets(self):
        self.rows.append(
            replace(
                self.rows[0],
                id=5,
                source=replace(
                    self.rows[0].source, kind="Papyrus JSON keymap", set_in=SetIn.MOD_FILE
                ),
            )
        )
        self.result = ScanResult(self.rows, [], {})
        flt = view.Filter(
            sources=frozenset({"Papyrus keymap", "Papyrus JSON keymap"}),
            set_ins=frozenset({"File/Disk"}),
        )
        self.assertEqual(
            dict(view.set_in_counts(self.rows, flt, self.result)),
            with_zeros(SET_IN_OPTIONS, {"Save game": 2, "Mod file": 1, "File/Disk": 1}),
        )
        self.assertEqual(
            dict(view.source_counts(self.rows, flt, self.result)),
            with_zeros(
                SOURCE_OPTIONS, {"MCM keymap": 1, "SKSE plugin": 1, "Papyrus JSON keymap": 1}
            ),
        )


if __name__ == "__main__":
    unittest.main()
