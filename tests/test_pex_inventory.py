"""Inventory evidence retains bounded getter metadata and unresolved owners."""

import tempfile
import unittest
from collections import defaultdict
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from keybind_manager.parsers.pex import Instruction, Operand, PexFunction, PexObject, TypedName
from tests.test_pex import sample_file
from tools.probe_pex_calls import (
    _compact_function,
    _index_archives,
    _metadata_bytes,
    scan_loose_candidates,
)


class TestPexInventory(unittest.TestCase):
    def test_only_compact_getter_body_is_retained_and_budgeted(self):
        getter = PexFunction(
            "Key",
            "",
            "Int",
            0,
            (),
            (TypedName("temp", "Int"),),
            (Instruction(1, "RETURN", (Operand("identifier", "temp"),)),),
            "get",
        )
        self.assertEqual(_compact_function(getter), getter)
        self.assertEqual(_compact_function(replace(getter, accessor=None)).instructions, ())
        self.assertEqual(_compact_function(replace(getter, flags=2)).instructions, ())
        branch = Instruction(1, "JMP", (Operand("int", 1),))
        self.assertEqual(
            _compact_function(
                replace(getter, instructions=(branch, *getter.instructions))
            ).instructions,
            (),
        )
        obj = PexObject("Example", "Parent", "", (), (), (), (getter,))
        self.assertGreater(_metadata_bytes(obj), _metadata_bytes(replace(obj, functions=())))

    def test_original_owner_is_distinguished_from_winning_owner(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            mods = root / "mods"
            for provider in ("Original", "Patch"):
                scripts = mods / provider / "Scripts"
                scripts.mkdir(parents=True)
                (scripts / "Sample.pex").write_bytes(sample_file())
            modlist = root / "modlist.txt"
            modlist.write_text("+Patch\n+Original\n", encoding="utf-8")
            report = scan_loose_candidates(modlist, mods, {"Original", "Patch", "None"})
            original, patch = (report["candidate_details"][name] for name in ("Original", "Patch"))
            self.assertEqual(original["overridden_scripts"], 1)
            self.assertEqual(original["associated_raw_input_calls"]["addkeymapoption"], 1)
            self.assertFalse(original["winning_calls_by_kind"])
            self.assertEqual(patch["winning_calls_by_kind"]["keymap"], 1)
            self.assertEqual(report["candidate_details"]["None"]["associated_scripts"], 0)

    def test_archive_discovery_keeps_loose_winners_and_declines_ambiguous_names(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            archives = root / "archives.txt"
            archives.write_text("one.bsa\ntwo.bsa\n", encoding="utf-8")
            winners = {"loose.pex": ("Loose", root / "loose.pex")}
            files = defaultdict(set)
            members = {
                "one.bsa": {"loose.pex": None, "one.pex": None, "duplicate.pex": None},
                "two.bsa": {"duplicate.pex": None},
            }

            def index(path):
                return SimpleNamespace(path=path, members=members[path.name])

            with (
                patch(
                    "tools.probe_pex_calls.mod_providers", return_value={"one.bsa": ["Candidate"]}
                ),
                patch("keybind_manager.parsers.bsa_scripts.index_bsa_scripts", side_effect=index),
            ):
                result = _index_archives(
                    archives,
                    root,
                    root / "modlist.txt",
                    root / "mods",
                    {"Candidate"},
                    winners,
                    files,
                )
            self.assertTrue(result["complete"])
            self.assertEqual(winners["loose.pex"][0], "Loose")
            self.assertEqual(winners["one.pex"][0], "Candidate")
            self.assertNotIn("duplicate.pex", winners)
            self.assertEqual(result["unresolved_archive_candidate_script_names"], 1)
            self.assertEqual(files["loose.pex"], {"Candidate"})
