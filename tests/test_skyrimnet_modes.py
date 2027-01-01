"""End-to-end mode selection with synthetic SkyrimNet scripts and save state."""

import unittest
from pathlib import Path

from keybind_manager.model import BindStatus, KeyChord
from keybind_manager.scanner import scan
from keybind_manager.snapshot import capture
from keybind_manager.vfs import DirVfs

from .helpers import TempTree
from .test_generic_saved import complete_ess
from .test_papyrus_members import papyrus_save
from .test_pex import PexFixture
from .test_pex_keymaps import KeymapFixture

OWNER = "Fixture SkyrimNet"
DLL = f"mods/{OWNER}/SKSE/Plugins/SkyrimNet.dll"
YAML = "overwrite/SKSE/Plugins/SkyrimNet/config/Hotkey.yaml"
MODE = "::inGameHotkeysEnabled_var"
KEY = "::hotkeyRecordSpeech_var"


def scripts():
    f = PexFixture()
    library = f.file(
        [
            f.object(
                [],
                name="skynet_Library",
                parent="Quest",
                fields=[f.field(KEY, "Int", f.integer(-1))],
                properties=[f.property("hotkeyRecordSpeech", "Int", KEY)],
            )
        ]
    )
    f = KeymapFixture()
    get = b"\x1c" + f.ident("hotkeyRecordSpeech") + f.ident("library") + f.ident("temp")
    fn = f.function(
        "OnPageReset",
        [get, f.keymap(f.ident("temp"), label="Voice Recording")],
        locals_=[("temp", "Int")],
    )
    mcm = f.file(
        [
            f.object(
                [("", [fn])],
                name="skynet_McmScript",
                fields=[f.field("library", "skynet_Library", b"\x00")],
            )
        ]
    )
    return {
        f"mods/{OWNER}/Scripts/skynet_Library.pex": library,
        f"mods/{OWNER}/Scripts/skynet_McmScript.pex": mcm,
    }


def save_bytes(mode, key=33, *, duplicate=False):
    fields = [(KEY, "Int")]
    values = [(3, key)]
    if mode is not None:
        fields.append((MODE, "Bool"))
        values.append((5, mode))
    definitions = [
        ("skynet_McmScript", "", [("library", "skynet_Library")]),
        ("skynet_Library", "", fields),
    ]
    instances = [(1, "skynet_McmScript", 1), (2, "skynet_Library", 2)]
    data = [(1, [(1, ("skynet_Library", 2))]), (2, values)]
    if duplicate:
        instances.append((3, "skynet_Library", 3))
        data.append((3, values))
    return complete_ess(
        papyrus_save(
            definitions,
            instances,
            data,
            forms=(0x01001001, 0x01001002, 0x01001003),
        )
    )


class TestSkyrimNetModes(unittest.TestCase):
    def read(self, mode, *, selected=True, yaml=True, key=33, duplicate=False, dll=True):
        files = {**scripts(), "saves/Hero.ess": save_bytes(mode, key, duplicate=duplicate)}
        if dll:
            files[DLL] = b""
        if yaml:
            files[YAML] = "recordSpeech: 65\nwheelMenu: 66\nopenLabelPanel: 67\n"
        with TempTree(files) as root:
            path = str(Path(root, "saves/Hero.ess")) if selected else ""
            vfs = capture(DirVfs(root), include_save_sources=selected)
            result = scan(vfs, save_path=path, profile="Fixture")
            self.assertFalse(vfs.misses)
            return result, [b for b in result.binds if b.mod == OWNER]

    def test_native_mode_selects_vk_values_and_native_only_action(self):
        result, rows = self.read(0)
        self.assertEqual(
            {b.action: b.chord for b in rows if b.counts},
            {"Voice Recording": KeyChord(30), "Wheel Menu": KeyChord(48)},
        )
        self.assertFalse(any(b.source.kind == "Papyrus keymap" for b in rows))
        self.assertTrue(any(c.mod == OWNER and c.partial for c in result.cant_read))
        conditional = next(b for b in rows if b.source.setting == "openLabelPanel")
        self.assertEqual(conditional.status, BindStatus.UNCONFIRMED)

    def test_papyrus_mode_selects_saved_key_over_identical_yaml_action(self):
        _, rows = self.read(1)
        self.assertEqual([(b.action, b.chord) for b in rows], [("Voice Recording", KeyChord(33))])
        self.assertTrue(rows[0].counts)
        self.assertEqual(rows[0].source.kind, "Papyrus keymap")

    def test_papyrus_clear_wins_in_active_mode(self):
        _, rows = self.read(1, key=-1)
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0].status, BindStatus.UNBOUND)

    def test_unknown_mode_retains_evidence_without_confirmed_conflicts(self):
        for mode, selected, duplicate in (
            (None, False, False),
            (None, True, False),
            (0, True, True),
        ):
            with self.subTest(mode=mode, selected=selected, duplicate=duplicate):
                result, rows = self.read(mode, selected=selected, duplicate=duplicate)
                self.assertTrue(rows)
                self.assertTrue(all(not b.counts for b in rows))
                self.assertTrue(any(b.chord == KeyChord(30) for b in rows))
                self.assertTrue(any(c.mod == OWNER and c.partial for c in result.cant_read))

    def test_native_mode_without_configuration_does_not_use_dormant_papyrus(self):
        result, rows = self.read(0, yaml=False)
        self.assertFalse(rows)
        self.assertTrue(any(c.mod == OWNER for c in result.cant_read))

    def test_no_winning_dll_preserves_generic_papyrus_discovery(self):
        _, rows = self.read(0, dll=False)
        self.assertEqual(
            [(b.source.kind, b.chord) for b in rows], [("Papyrus keymap", KeyChord(33))]
        )
        self.assertTrue(rows[0].counts)
