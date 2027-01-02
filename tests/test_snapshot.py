"""The VFS snapshot the worker thread scans: same result, no gaps."""

import os
import unittest

from keybind_manager.parsers.skse_rules import PARSER as SKSE_PARSER
from keybind_manager.scanner import scan, to_json
from keybind_manager.snapshot import capture
from keybind_manager.vfs import DirVfs

from .helpers import FIXTURES, TempTree


class CountingVfs:
    """Wraps a Vfs and fails the test if it is called after capture."""

    def __init__(self, inner):
        self.inner = inner
        self.calls = 0
        self.closed = False

    def __getattr__(self, name):
        method = getattr(self.inner, name)

        def call(*args):
            if self.closed:
                raise AssertionError(f"{name}{args} after capture")
            self.calls += 1
            return method(*args)

        return call


class TestSnapshot(unittest.TestCase):
    def test_skyrimnet_nested_native_config_captured(self):
        files = {
            "mods/SkyrimNet/SKSE/Plugins/SkyrimNet.dll": "",
            "overwrite/SKSE/Plugins/SkyrimNet/config/Hotkey.yaml": "recordSpeech: 65\n",
        }
        with TempTree(files) as root:
            vfs = CountingVfs(DirVfs(root))
            snap = capture(vfs)
            vfs.closed = True
            result = SKSE_PARSER.parse(snap)
            self.assertEqual(len(result.binds), 1)
            self.assertEqual(result.binds[0].chord.code, 30)
            self.assertEqual(snap.misses, set())

    def test_scan_over_snapshot_matches_live_vfs(self):
        for name in ("golden", "modlist"):
            with self.subTest(name):
                live = DirVfs(os.path.join(FIXTURES, name))
                snap = capture(live)
                self.assertEqual(to_json(scan(snap)), to_json(scan(live)))
                self.assertEqual(snap.misses, set())

    def test_scan_never_calls_the_organizer_after_capture(self):
        vfs = CountingVfs(DirVfs(os.path.join(FIXTURES, "golden")))
        snap = capture(vfs)
        vfs.closed = True  # any later call raises, and scan() turns that
        calls = vfs.calls  # into a "failed" warning
        result = scan(snap)
        self.assertGreater(calls, 0)
        self.assertEqual(vfs.calls, calls)
        self.assertEqual(result.warnings, [])
        self.assertEqual(len(result.binds), 19)
        self.assertFalse(any(isinstance(v, CountingVfs) for v in vars(snap).values()))

    def test_every_copy_kept_winner_first(self):
        files = {
            "mods/A/SKSE/Plugins/x.ini": "a",
            "overwrite/SKSE/Plugins/x.ini": "b",
            "mods/A/MCM/Config/A/config.json": "{}",
        }
        with TempTree(files) as root:
            snap = capture(DirVfs(root))
            self.assertEqual(
                [c.origin for c in snap.origins("skse/plugins/X.ini")], ["Overwrite", "A"]
            )
            self.assertEqual(snap.list_dirs("MCM/Config"), ["A"])
            self.assertEqual(snap.find("MCM/Config/A", "*.json"), ["MCM/Config/A/config.json"])

    def test_uncaptured_folder_is_a_miss_and_a_warning(self):
        with TempTree({"mods/A/Other/x.ini": "a"}) as root:
            snap = capture(DirVfs(root))
            self.assertEqual(snap.origins("Other/x.ini"), [])
            self.assertEqual(snap.misses, {"origins(Other/x.ini)"})

            class Reader:
                name = "Reader"

                def parse(self, vfs):
                    from keybind_manager.model import ParseResult

                    vfs.find("Textures", "*.dds")
                    return ParseResult()

            result = scan(snap, parsers=[Reader()], frameworks=[])
            self.assertEqual(len(result.warnings), 1)
            self.assertIn("find(Textures, *.dds)", result.warnings[0])

    def test_save_source_lookups_never_call_organizer_after_capture(self):
        files = {
            "archives.txt": "A.bsa\n",
            "mods/Mod/A.bsa": "",
            "overwrite/a.BSA": "",
            "mods/Mod/SKSE/Plugins/StorageUtilData/keys.json": "{}",
            "overwrite/skse/plugins/storageutildata/KEYS.JSON": "{}",
        }
        with TempTree(files) as root:
            wrapped = CountingVfs(DirVfs(root))
            snap = capture(wrapped, include_save_sources=True)
            wrapped.closed = True
            calls = wrapped.calls
            self.assertEqual([c.origin for c in snap.archive_files()], ["Overwrite"])
            self.assertEqual(
                [[c.origin for c in group] for group in snap.archive_copies()],
                [["Overwrite", "Mod"]],
            )
            self.assertEqual(
                [c.origin for c in snap.data_file("SKSE/Plugins/StorageUtilData/keys.json")],
                ["Overwrite", "Mod"],
            )
            self.assertEqual(wrapped.calls, calls)
            self.assertFalse(snap.misses)

    def test_uncaptured_save_sources_fail_closed_and_are_misses(self):
        with TempTree({"mods/Mod/keys.json": "{}"}) as root:
            wrapped = CountingVfs(DirVfs(root))
            snap = capture(wrapped)
            wrapped.closed = True
            with self.assertRaisesRegex(ValueError, "not captured"):
                snap.data_file("keys.json")
            with self.assertRaisesRegex(ValueError, "not captured"):
                snap.archive_names()
            with self.assertRaisesRegex(ValueError, "not captured"):
                snap.archive_copies()
            self.assertEqual(snap.misses, {"data_layers()", "archive_names()"})

    def test_missing_archive_does_not_mask_loose_data(self):
        files = {"archives.txt": "Missing.bsa\n", "mods/Mod/keys.json": "{}"}
        with TempTree(files) as root:
            snap = capture(DirVfs(root), include_save_sources=True)
            with self.assertRaisesRegex(ValueError, "missing archives"):
                snap.archive_files()
            with self.assertRaisesRegex(ValueError, "missing archives"):
                snap.archive_copies()
            self.assertEqual(snap.data_file("keys.json")[0].origin, "Mod")
            self.assertFalse(snap.misses)

    def test_invalid_manifest_error_is_retained_without_masking_loose_data(self):
        with TempTree({"archives.txt": "../Invalid.bsa\n", "mods/Mod/keys.json": "{}"}) as root:
            snap = capture(DirVfs(root), include_save_sources=True)
            with self.assertRaisesRegex(ValueError, "Invalid"):
                snap.archive_files()
            with self.assertRaisesRegex(ValueError, "Invalid"):
                snap.archive_copies()
            self.assertEqual(snap.data_file("keys.json")[0].origin, "Mod")
            self.assertFalse(snap.misses)


if __name__ == "__main__":
    unittest.main()
