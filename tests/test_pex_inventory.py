"""Inventory evidence retains bounded getter metadata and unresolved owners."""

import tempfile
import unittest
from collections import defaultdict
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from keybind_manager.parsers.pex import Instruction, Operand, PexFunction, PexObject, TypedName
from keybind_manager.parsers.pex_inventory import build_vfs_inventory, scan_vfs_candidates
from keybind_manager.vfs import FileCopy
from tests.test_bsa_scripts import archive
from tests.test_pex import PexFixture, sample_file
from tests.test_pex_keymaps import KeymapFixture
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


class _CapturedVfs:
    """Captured physical Data layers, deliberately without organizer calls."""

    def __init__(self, layers, archives=(), missing_archives=False):
        self.layers = layers
        self.archives = archives
        self.missing_archives = missing_archives

    def data_layers(self):
        return self.layers

    def archive_files(self):
        if self.missing_archives:
            raise ValueError("Incomplete archive list")
        return list(self.archives)

    def archive_copies(self):
        return [[copy] for copy in self.archive_files()]


class TestVfsPexInventory(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)

    def loose(self, provider, name, payload):
        scripts = self.root / provider / "Scripts"
        scripts.mkdir(parents=True, exist_ok=True)
        (scripts / name).write_bytes(payload)
        return FileCopy(str(scripts.parent), provider)

    def archived(self, provider, name, scripts):
        path = self.root / provider / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(archive([(b"Scripts", [(key, value, 0) for key, value in scripts])]))
        return FileCopy(str(path), provider)

    def test_unique_original_owner_kept_with_exact_loose_winner(self):
        base = self.loose("Original", "Sample.pex", sample_file())
        patch = self.loose("Patch", "Sample.pex", sample_file())
        vfs = _CapturedVfs([patch, base])
        (site,) = scan_vfs_candidates(vfs, {"Original"})["sites"]
        self.assertEqual(site["owner"], "Original")
        self.assertEqual(site["winning_provider"], "Patch")
        (site,) = scan_vfs_candidates(vfs, {"Patch", "Original"})["sites"]
        self.assertIsNone(site["owner"])
        self.assertEqual(site["original_candidates"], ["Original", "Patch"])
        # A malformed winner never exposes the valid script below it.
        Path(patch.real_path, "Scripts", "Sample.pex").write_bytes(b"invalid")
        report = scan_vfs_candidates(vfs, {"Original"})
        self.assertFalse(report["sites"])
        self.assertEqual(report["summary"]["parse_failures"], 1)

    def test_archive_only_names_require_complete_unique_inventory(self):
        first = self.archived("Archive", "only.bsa", [(b"Sample.pex", sample_file())])
        report = scan_vfs_candidates(_CapturedVfs([], [first]), {"Archive"})
        (site,) = report["sites"]
        self.assertEqual(
            (site["owner"], site["winning_provider"], site["archive_file"]),
            ("Archive", "Archive", "only.bsa"),
        )
        second = self.archived("Other", "other.bsa", [(b"Sample.pex", sample_file())])
        report = scan_vfs_candidates(_CapturedVfs([], [first, second]), {"Archive"})
        self.assertFalse(report["sites"])
        self.assertEqual(report["summary"]["archive_scope"]["ambiguous_archive_script_names"], 1)
        loose = self.loose("Patch", "Sample.pex", sample_file())
        (site,) = scan_vfs_candidates(_CapturedVfs([loose], [first, second]), {"Archive"})["sites"]
        self.assertEqual(
            (site["owner"], site["winning_provider"], site["archive_file"]),
            ("Archive", "Patch", None),
        )

    def test_shared_catalog_exposes_only_exact_winning_class_declaration(self):
        first = self.archived("Archive", "only.bsa", [(b"Sample.pex", sample_file())])
        inventory = build_vfs_inventory(_CapturedVfs([], [first]), set())
        obj = inventory.find_object("sAmPlE")
        self.assertEqual(obj.properties[0].auto_member, "::SomeKey_var")
        self.assertFalse(inventory.scan()["sites"])
        self.assertIsNone(inventory.find_object("absent"))
        patch = self.loose("Patch", "Sample.pex", b"invalid")
        inventory = build_vfs_inventory(_CapturedVfs([patch], [first]), set())
        self.assertIsNone(inventory.find_object("Sample"))

    def test_missing_archive_scope_preserves_loose_results(self):
        layer = self.loose("Loose", "Sample.pex", sample_file())
        report = scan_vfs_candidates(_CapturedVfs([layer], missing_archives=True), {"Loose"})
        self.assertEqual(report["sites"][0]["owner"], "Loose")
        self.assertFalse(report["summary"]["archive_scope"]["complete"])
        self.assertTrue(
            any("archive inventory incomplete" in warning for warning in report["warnings"])
        )

    def test_incomplete_archive_inventory_preserves_known_ambiguous_loose_owners(self):
        loose = self.loose("Loose", "Sample.pex", sample_file())
        known = self.archived(
            "Archive", "known.bsa", [(b"Sample.pex", sample_file()), (b"Only.pex", sample_file())]
        )
        failed_path = self.root / "bad.bsa"
        failed_path.write_bytes(b"invalid")
        failed = FileCopy(str(failed_path), "Other")
        report = scan_vfs_candidates(_CapturedVfs([loose], [known, failed]), {"Loose", "Archive"})
        self.assertFalse(report["summary"]["archive_scope"]["complete"])
        (site,) = report["sites"]
        self.assertIsNone(site["owner"])
        self.assertEqual(site["original_candidates"], ["Archive", "Loose"])
        self.assertEqual(site["winning_provider"], "Loose")
        self.assertIsNone(site["archive_file"])

    def test_incomplete_loose_layer_cannot_attest_ownership(self):
        valid = self.loose("Original", "Sample.pex", sample_file())
        missing = FileCopy(str(self.root / "missing"), "Missing Mod")
        report = scan_vfs_candidates(_CapturedVfs([missing, valid]), {"Original"})
        self.assertIsNone(report["sites"][0]["owner"])
        self.assertEqual(report["summary"]["loose_directory_read_failures"], 1)

    def test_jsonutil_evidence_reuses_exact_winning_catalog_and_callsite(self):
        f = KeymapFixture()
        lookup = f.call(
            25,
            [f.ident("JsonUtil"), f.ident("GetIntValue"), f.ident("temp")],
            [f.text("Settings"), f.text("key"), f.integer(-1)],
        )
        fn = f.function(
            "OnPageReset", [lookup, f.keymap(f.ident("temp"))], locals_=[("temp", "Int")]
        )
        layer = self.loose("Menu", "Sample.pex", f.file([f.object([("", [fn])])]))
        api = PexFixture()
        func = api.function(
            "GetIntValue",
            [],
            flags=3,
            return_type="Int",
            params=[("file", "String"), ("key", "String"), ("missing", "Int")],
        )
        provider = self.loose(
            "API", "JsonUtil.pex", api.file([api.object([("", [func])], name="JsonUtil")])
        )
        report = scan_vfs_candidates(_CapturedVfs([provider, layer]), {"Menu"})
        (typed,) = report["sites"]
        (json_site,) = report["jsonutil_sites"]
        self.assertEqual(typed["instruction_offset"], json_site["offset"])
        self.assertEqual(json_site["owner"], "Menu")
        self.assertEqual(json_site["script_filename"], "sample.pex")
        self.assertEqual(json_site["filename"], "Settings")
        self.assertEqual(json_site["jsonutil_provider"], "API")
        Path(provider.real_path, "Scripts", "JsonUtil.pex").write_bytes(b"invalid")
        report = scan_vfs_candidates(_CapturedVfs([provider, layer]), {"Menu"})
        self.assertEqual(report["sites"][0]["owner"], "Menu")
        self.assertFalse(report["jsonutil_sites"])

    def test_inventory_follows_reachable_external_helpers(self):
        for variant in (
            "static",
            "method",
            "inherited",
            "transitive",
            "stable",
            "unreachable",
            "invalid",
        ):
            with self.subTest(variant=variant):
                f = KeymapFixture()
                lookup = f.call(
                    25,
                    [f.ident("JsonUtil"), f.ident("GetIntValue"), f.ident("temp")],
                    [f.text("Settings"), f.text("key"), f.integer(-1)],
                )
                call = f.call(
                    23 if variant in {"method", "inherited"} else 25,
                    [f.ident("Change"), f.ident("external"), f.ident("dst")]
                    if variant in {"method", "inherited"}
                    else [f.ident("External"), f.ident("Change"), f.ident("dst")],
                    [],
                )
                code = [lookup, f.keymap(f.ident("temp"))]
                if variant == "unreachable":
                    code.append(f.jump(2))
                code.append(call)
                fn = f.function("OnPageReset", code, locals_=[("temp", "Int")])
                menu = self.loose(
                    "Menu",
                    "Sample.pex",
                    f.file(
                        [f.object([("", [fn])], fields=[f.field("external", "External", b"\x00")])]
                    ),
                )
                api = PexFixture()
                getter = api.function(
                    "GetIntValue",
                    [],
                    flags=3,
                    return_type="Int",
                    params=[("file", "String"), ("key", "String"), ("missing", "Int")],
                )
                provider = self.loose(
                    "API", "JsonUtil.pex", api.file([api.object([("", [getter])], name="JsonUtil")])
                )
                g = KeymapFixture()
                mutation = g.call(
                    25,
                    [g.ident("JsonUtil"), g.ident("SetIntValue"), g.ident("dst")],
                    [
                        g.text("Settings"),
                        g.text("other" if variant == "stable" else "key"),
                        g.integer(44),
                    ],
                )
                helper_code = [mutation, b"\x1a\x00"]
                if variant == "transitive":
                    helper_code = [
                        g.call(25, [g.ident("Inner"), g.ident("Change"), g.ident("dst")], []),
                        b"\x1a\x00",
                    ]
                change = g.function(
                    "Change", helper_code, flags=0 if variant in {"method", "inherited"} else 1
                )
                if variant == "inherited":
                    external = g.object([], name="External", parent="Base")
                    base = g.object([("", [change])], name="Base", parent="Quest")
                    self.loose("Helper", "Base.pex", g.file([base]))
                else:
                    external = g.object([("", [change])], name="External", parent="Quest")
                if variant == "transitive":
                    inner = g.object(
                        [("", [g.function("Change", [mutation, b"\x1a\x00"], flags=1)])],
                        name="Inner",
                        parent="Quest",
                    )
                    self.loose("Helper", "Inner.pex", g.file([inner]))
                helpers = self.loose(
                    "Helper",
                    "External.pex",
                    b"invalid" if variant in {"invalid", "unreachable"} else g.file([external]),
                )
                report = scan_vfs_candidates(_CapturedVfs([provider, helpers, menu]), {"Menu"})
                self.assertEqual(
                    len(report["jsonutil_sites"]), int(variant in {"stable", "unreachable"})
                )
                if variant == "invalid":
                    self.assertTrue(report["summary"]["ancestor_errors"])
                if variant == "unreachable":
                    self.assertFalse(report["summary"]["ancestor_errors"])

    def test_inventory_retains_receiver_for_inherited_helper_dispatch(self):
        f = KeymapFixture()
        read = f.call(23, [f.ident("GetValueInt"), f.ident("source"), f.ident("temp")], [])
        run = f.call(23, [f.ident("Run"), f.ident("self"), f.ident("dst")], [])
        page = f.function(
            "OnPageReset", [read, run, f.keymap(f.ident("temp"))], locals_=[("temp", "Int")]
        )
        update = f.call(
            25, [f.ident("External"), f.ident("Update"), f.ident("dst")], [f.ident("source")]
        )
        change = f.function("Change", [update, b"\x1a\x00"])
        menu = self.loose(
            "Menu", "Sample.pex", f.file([f.object([("", [page, change])], parent="Base")])
        )
        g = KeymapFixture()
        call = g.call(23, [g.ident("Change"), g.ident("self"), g.ident("dst")], [])
        base = self.loose(
            "Base",
            "Base.pex",
            g.file(
                [
                    g.object(
                        [
                            (
                                "",
                                [
                                    g.function("Run", [call, b"\x1a\x00"]),
                                    g.function("Change", [b"\x1a\x00"]),
                                ],
                            )
                        ],
                        name="Base",
                        fields=[g.field("source", "GlobalVariable", b"\x00")],
                    )
                ]
            ),
        )
        for mutates in (True, False):
            with self.subTest(mutates=mutates):
                e = KeymapFixture()
                setter = e.call(
                    23, [e.ident("SetValueInt"), e.ident("value"), e.ident("dst")], [e.integer(44)]
                )
                helper = e.function(
                    "Update",
                    [setter, b"\x1a\x00"] if mutates else [b"\x1a\x00"],
                    params=[("value", "GlobalVariable")],
                    flags=1,
                )
                external = self.loose(
                    "External",
                    "External.pex",
                    e.file([e.object([("", [helper])], name="External")]),
                )
                report = scan_vfs_candidates(_CapturedVfs([external, base, menu]), {"Menu"})
                (site,) = report["sites"]
                self.assertEqual(
                    site["key_expression"]["kind"], "unknown" if mutates else "global_member"
                )
