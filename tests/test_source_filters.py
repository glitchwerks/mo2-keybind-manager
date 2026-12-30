"""Effective winning-source filters, independently of displayed binding status."""

import unittest
from dataclasses import replace

from keybind_manager import view
from keybind_manager.model import BindStatus, ScanResult, SetIn

from .helpers import bind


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
                device="Keyboard",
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
            dict(view.source_counts(self.rows, flt, self.result)), {"Gone": 0, "Papyrus keymap": 2}
        )
        self.assertEqual(
            dict(view.set_in_counts(self.rows, flt, self.result)), {"Overwrite": 0, "Save game": 2}
        )


if __name__ == "__main__":
    unittest.main()
