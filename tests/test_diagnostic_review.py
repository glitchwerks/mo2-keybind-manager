"""Regression tests for the read-only discovery diagnostics."""

import json
import os
import unittest
from collections import defaultdict
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
from pathlib import Path
from unittest.mock import patch

from keybind_manager.parsers.bsa_scripts import index_bsa_scripts
from tests.helpers import TempTree
from tests.test_bsa_scripts import archive
from tests.test_global_keymaps import _block, _row, _with_globals
from tests.test_pex import PexFixture, sample_file
from tests.test_save_keys import save_bytes
from tests.test_skse_cosave import block, header
from tests.test_skse_registration import CONTROL_START, END, KEY, KEY_START, TABLE
from tools import (
    probe_global_keymaps,
    probe_jsonutil_keymaps,
    probe_key_registrations,
    probe_pex_calls,
    probe_pex_saved_values,
)


def _registration_fixture() -> dict:
    records = (TABLE, KEY_START, KEY, END, CONTROL_START, END)
    return {
        "Hero.skse": header(1) + block(bytes(4), len(records), b"".join(records)),
        "modlist.txt": "+Original",
        "mods/Original/Full.esp": b"",
        "inventory.json": json.dumps({"plain_skyui_mcm_candidate_mods": ["Original"]}),
    }


def _registration_cli(root: Path, output: Path, request: Path) -> None:
    argv = [
        "probe_key_registrations",
        str(root / "Hero.skse"),
        "--modlist",
        str(root / "modlist.txt"),
        "--mods",
        str(root / "mods"),
        "--inventory",
        str(root / "inventory.json"),
        "--output",
        str(output),
        "--request",
        str(request),
    ]
    with patch("sys.argv", argv), redirect_stdout(StringIO()):
        probe_key_registrations.main()


class TestRegistrationDestinations(unittest.TestCase):
    def test_either_destination_cannot_overwrite_the_cosave(self):
        for argument in ("output", "request"):
            with self.subTest(argument=argument), TempTree(_registration_fixture()) as tmp:
                root = Path(tmp)
                cosave = root / "Hero.skse"
                original = cosave.read_bytes()
                unused = root / "new.txt"
                output, request = (cosave, unused) if argument == "output" else (unused, cosave)
                with self.assertRaises(ValueError):
                    _registration_cli(root, output, request)
                self.assertEqual(cosave.read_bytes(), original)
                self.assertFalse(unused.exists())

    def test_either_destination_rejects_existing_input_aliases(self):
        for alias_kind in ("hardlink", "symlink"):
            for argument in ("output", "request"):
                with (
                    self.subTest(alias_kind=alias_kind, argument=argument),
                    TempTree(_registration_fixture()) as tmp,
                ):
                    root = Path(tmp)
                    cosave = root / "Hero.skse"
                    original = cosave.read_bytes()
                    alias = root / "alias.txt"
                    try:
                        if alias_kind == "hardlink":
                            os.link(cosave, alias)
                        else:
                            alias.symlink_to(cosave)
                    except OSError:
                        self.skipTest(f"Filesystem does not support {alias_kind}")
                    unused = root / "new.txt"
                    output, request = (alias, unused) if argument == "output" else (unused, alias)
                    with self.assertRaises(ValueError):
                        _registration_cli(root, output, request)
                    self.assertEqual(cosave.read_bytes(), original)
                    self.assertFalse(unused.exists())

    def test_distinct_new_destinations_are_required(self):
        with TempTree(_registration_fixture()) as tmp:
            root = Path(tmp)
            shared = root / "shared.txt"
            with self.assertRaises(ValueError):
                _registration_cli(root, shared, shared)
            self.assertFalse(shared.exists())

    def test_new_destinations_still_receive_report_and_request(self):
        with TempTree(_registration_fixture()) as tmp:
            root = Path(tmp)
            output, request = root / "report.json", root / "request.txt"
            _registration_cli(root, output, request)
            self.assertEqual(json.loads(output.read_text())["registration_count"], 2)
            self.assertTrue(request.read_text().startswith("KBM1\n"))

    def test_missing_request_parent_does_not_block_corrected_retry(self):
        with TempTree(_registration_fixture()) as tmp:
            root = Path(tmp)
            output = root / "report.json"
            request = root / "missing" / "request.txt"
            with self.assertRaises(FileNotFoundError):
                _registration_cli(root, output, request)
            self.assertFalse(output.exists())
            self.assertFalse(request.exists())
            request.parent.mkdir()
            _registration_cli(root, output, request)
            self.assertEqual(json.loads(output.read_text())["registration_count"], 2)
            self.assertTrue(request.read_text().startswith("KBM1\n"))

    def test_race_inserting_request_after_validation_preserves_it(self):
        with TempTree(_registration_fixture()) as tmp:
            root = Path(tmp)
            output, request = root / "report.json", root / "request.txt"
            original_open = Path.open

            def insert_request(path, mode="r", *args, **kwargs):
                if path == request.resolve() and mode == "x":
                    with original_open(path, "x", encoding="utf-8") as stream:
                        stream.write("created by someone else")
                return original_open(path, mode, *args, **kwargs)

            with patch.object(Path, "open", insert_request), self.assertRaises(FileExistsError):
                _registration_cli(root, output, request)
            self.assertFalse(output.exists())
            self.assertEqual(request.read_text(), "created by someone else")

    def test_failed_creation_preserves_a_replacement_of_reserved_output(self):
        with TempTree(_registration_fixture()) as tmp:
            root = Path(tmp)
            output = (root / "report.json").resolve()
            request = (root / "missing" / "request.txt").resolve()
            reserved = root / "original-reservation"
            original_open, original_stat = Path.open, Path.stat
            request_failed = False

            def fail_request(path, mode="r", *args, **kwargs):
                nonlocal request_failed
                if path == request and mode == "x":
                    request_failed = True
                return original_open(path, mode, *args, **kwargs)

            def replace_reservation(path, *args, **kwargs):
                if path == output and request_failed and not reserved.exists():
                    output.rename(reserved)
                    output.write_text("replacement file")
                return original_stat(path, *args, **kwargs)

            with (
                patch.object(Path, "open", fail_request),
                patch.object(Path, "stat", replace_reservation),
                self.assertRaises(FileNotFoundError),
            ):
                _registration_cli(root, output, request)
            self.assertEqual(output.read_text(), "replacement file")
            self.assertTrue(reserved.exists())

    def test_destination_created_during_analysis_is_not_overwritten(self):
        with TempTree(_registration_fixture()) as tmp:
            root = Path(tmp)
            output, request = root / "report.json", root / "request.txt"
            measure = probe_key_registrations.measure

            def create_output(*args):
                result = measure(*args)
                output.write_text("created while reading")
                return result

            with (
                patch.object(probe_key_registrations, "measure", side_effect=create_output),
                self.assertRaises((ValueError, FileExistsError)),
            ):
                _registration_cli(root, output, request)
            self.assertEqual(output.read_text(), "created while reading")
            self.assertFalse(request.exists())


class TestDiagnosticPathSafety(unittest.TestCase):
    def test_exact_json_filename_does_not_hide_casefold_collision(self):
        with TempTree({"mod/Sample.json": b"{}", "mod/sample.json": b"{}"}) as tmp:
            folder = Path(tmp, "mod")
            # On Windows the two spellings can resolve to one physical file.
            # Simulate the directory listing of a case-sensitive copied tree.
            paths = [folder / "Sample.json", folder / "sample.json"]
            with (
                patch.object(Path, "iterdir", return_value=iter(paths)),
                self.assertRaisesRegex(ValueError, "Ambiguous case-insensitive"),
            ):
                probe_jsonutil_keymaps._winner([("Mod", folder)], "Sample.json")

    def test_single_casefold_match_is_valid(self):
        with TempTree({"mod/Settings/Sample.json": b"{}"}) as tmp:
            folder = Path(tmp, "mod")
            expected = folder / "Settings" / "Sample.json"
            self.assertEqual(
                probe_jsonutil_keymaps._winner([("Mod", folder)], "settings/sample.json"),
                ("Mod", expected.resolve()),
            )

    def test_archive_paths_keep_manifest_spelling(self):
        data = archive([(b"Scripts", [(b"Sample.pex", sample_file(), 0)])])
        with TempTree(
            {
                "modlist.txt": "+Candidate\n",
                "archives.txt": "Example.BSA\n",
                "mods/Candidate/Example.BSA": data,
            }
        ) as tmp:
            root = Path(tmp)
            with patch(
                "keybind_manager.parsers.bsa_scripts.index_bsa_scripts", wraps=index_bsa_scripts
            ) as index:
                result = probe_pex_calls._index_archives(
                    root / "archives.txt",
                    root,
                    root / "modlist.txt",
                    root / "mods",
                    {"Candidate"},
                    {},
                    defaultdict(set),
                )
            self.assertEqual(index.call_args.args[0].name, "Example.BSA")
            self.assertTrue(result["complete"])

    def test_oversized_report_never_creates_output(self):
        with TempTree(
            {
                "modlist.txt": "+Original\n",
                "inventory.json": json.dumps({"plain_skyui_mcm_candidate_mods": ["Original"]}),
                "mods/Original/Scripts/Sample.pex": sample_file(),
            }
        ) as tmp:
            root = Path(tmp)
            output = root / "out.json"
            args = [
                "--modlist",
                str(root / "modlist.txt"),
                "--mods",
                str(root / "mods"),
                "--inventory",
                str(root / "inventory.json"),
                "--output",
                str(output),
            ]
            with (
                patch.object(probe_pex_calls, "MAX_REPORT_BYTES", 64, create=True),
                redirect_stderr(StringIO()),
                redirect_stdout(StringIO()),
                self.assertRaises(SystemExit),
            ):
                probe_pex_calls.main(args)
            self.assertFalse(output.exists())


class TestDuplicateSaveFingerprints(unittest.TestCase):
    def test_every_probe_rejects_distinct_paths_with_identical_ess_bytes(self):
        data = _with_globals(save_bytes(33), _block(_row(2, 28.0)))
        api = PexFixture()
        func = api.function(
            "GetIntValue",
            [],
            flags=3,
            return_type="Int",
            params=[("file", "String"), ("key", "String"), ("missing", "Int")],
        )
        jsonutil = api.file([api.object([("", [func])], name="JsonUtil")])
        for kind in ("saved", "global", "jsonutil"):
            with (
                self.subTest(kind=kind),
                TempTree(
                    {
                        "saves/Hero.ess": data,
                        "saves/Copy.ess": data,
                        "sites.json": json.dumps({"schema": 1, "sites": []}),
                        "profile/modlist.txt": "+API\n",
                        "mods/API/Scripts/JsonUtil.pex": jsonutil,
                        "profile/inventory.json": json.dumps(
                            {"plain_skyui_mcm_candidate_mods": []}
                        ),
                    }
                ) as tmp,
            ):
                root = Path(tmp)
                output = root / "out.json"
                args = [
                    "--output",
                    str(output),
                    str(root / "saves/Hero.ess"),
                    str(root / "saves/Copy.ess"),
                ]
                with redirect_stdout(StringIO()), redirect_stderr(StringIO()):
                    if kind == "saved":
                        with self.assertRaises(SystemExit):
                            probe_pex_saved_values.main(
                                [*args, "--pex-report", str(root / "sites.json")]
                            )
                    elif kind == "global":
                        with self.assertRaisesRegex(ValueError, "Duplicate selected ESS"):
                            probe_global_keymaps.main(
                                [*args, "--pex-report", str(root / "sites.json")]
                            )
                    else:
                        with self.assertRaisesRegex(ValueError, "Duplicate selected ESS"):
                            probe_jsonutil_keymaps.main(
                                [
                                    *args,
                                    "--mods",
                                    str(root / "mods"),
                                    "--overwrite",
                                    str(root / "overwrite"),
                                    "--game",
                                    str(root / "game"),
                                    "--modlist",
                                    str(root / "profile/modlist.txt"),
                                    "--inventory",
                                    str(root / "profile/inventory.json"),
                                ]
                            )
                self.assertFalse(output.exists())
                self.assertEqual((root / "saves/Hero.ess").read_bytes(), data)
                self.assertEqual((root / "saves/Copy.ess").read_bytes(), data)
