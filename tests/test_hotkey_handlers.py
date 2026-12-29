"""End-to-end handler checks using synthetic control maps and SKSE co-saves."""

import unittest
from pathlib import Path
from struct import pack
from unittest.mock import patch

from keybind_manager import handlers, view, viewer, viewer_key
from keybind_manager.model import BindStatus, Severity
from keybind_manager.scanner import reapply, scan
from keybind_manager.snapshot import capture
from keybind_manager.vfs import DirVfs

from .helpers import TempTree

DLL = "mods/My EHS/SKSE/Plugins/ExtendedHotkeySystem.dll"
MAP = "mods/Controller/Interface/Controls/PC/controlmap.txt"
FILES = {
    DLL: b"",
    "mods/My EHS/SKSE/Plugins/ExtendedHotkeySystem.ini": "[GENERAL]\niModifierKey=29",
    MAP: (
        "// Main Gameplay\nHotkey1\t0x02,0x4f\t0xff\t0x0004\n"
        "Hotkey8\t0x09,0x48\t0xff\t0xff\nJump\t0x39\t0xff\t0xff\n"
        "\n// Menu Mode\nHotkey1\t0x10\t0xff\t0xff\n"
    ),
    "saves/Hero.ess": b"unrelated ESS contents",
}


def block(tag, version, data):
    return pack("<4sII", tag, version, len(data)) + data


def keys(*rows):
    return pack("<I", len(rows)) + b"".join(pack("<4I", *r) for r in rows)


def cosave(normal=keys(), vampire=keys(), version=2):
    # On disk the C++ four-character IDs are little endian.
    records = (
        block(b"SREV", 1, pack("<I", version))
        + block(b"KHBK", 1, normal)
        + block(b"PMAV", 1, vampire)
    )
    return (
        pack("<4sIIII", b"SKSE", 1, 0x02000140, 0x01050610, 2)
        + block(b"JUNK", 1, b"SKHE")
        + block(b"SKHE", 3, records)
    )


def slots(result):
    return [
        b
        for b in result.binds
        if b.action.startswith("Hotkey")
        and b.context == "Gameplay"
        and b.chord.device == "Keyboard"
    ]


class TestHotkeyHandlers(unittest.TestCase):
    def check_save(self, data):
        files = dict(FILES)
        if data is not None:
            files["saves/Hero.skse"] = data
        with TempTree(files) as root:
            path = Path(root, "saves/Hero.ess")
            snap = capture(DirVfs(root), include_save_sources=True)
            result = scan(snap, save_path=str(path), profile="NAC")
            self.assertFalse(snap.misses)
            if data is not None:
                self.assertEqual(path.with_suffix(".skse").read_bytes(), data)
            return result

    def test_ini_without_enabled_dll_keeps_vanilla_slots(self):
        with TempTree({k: v for k, v in FILES.items() if k != DLL}) as root:
            result = scan(capture(DirVfs(root)))
            self.assertEqual(len(slots(result)), 4)
            self.assertTrue(all(b.counts for b in slots(result)))
            self.assertTrue(viewer_key.uses(result.binds, 79))

    def test_no_selection_keeps_sources_but_omits_conditional_keys_at_launch(self):
        with TempTree(FILES) as root:
            result = scan(capture(DirVfs(root)))
            row = slots(result)[0]
            self.assertFalse(row.counts)
            self.assertEqual(row.mod, "Controller")
            self.assertEqual(row.source.line, 2)
            self.assertIn("unconfirmed", view.set_in_text(row).lower())
            self.assertIn("Extended Hotkey System", str(view.detail(row, result).grid))
            exported = viewer.export_data(DirVfs(root), "NAC", "", "")["binds"]
            self.assertFalse(any(b["keys"] == ["Num 1"] for b in exported))
            self.assertTrue(any(b["device"] == "Gamepad" for b in exported))

    def test_mouse_slot_is_conditional_and_only_saved_assignment_counts(self):
        files = {**FILES, MAP: "Hotkey1\t0xff\t0x04\t0x0004\nJump\t0xff\t0x05\t0xff\n"}
        with TempTree(files) as root:
            snap = capture(DirVfs(root), include_save_sources=True)
            save = Path(root, "saves/Hero.ess")
            for data, status, owners in (
                (None, BindStatus.UNCONFIRMED, []),
                (cosave(), BindStatus.REPLACED, []),
                (cosave(keys((1, 1, 4, 8))), BindStatus.REPLACED, ["My EHS"]),
            ):
                with self.subTest(status=status, owners=owners):
                    if data is not None:
                        save.with_suffix(".skse").write_bytes(data)
                    result = scan(snap, save_path=str(save) if data is not None else "")
                    (mouse,) = [
                        b for b in result.binds if b.mod == "Controller" and b.chord.code == 260
                    ]
                    self.assertEqual(mouse.status, status)
                    self.assertEqual(
                        [b.mod for b in result.binds if b.counts and b.chord.code == 260], owners
                    )
                    self.assertFalse(result.findings)
                    self.assertTrue(
                        any(b.chord.device == "Gamepad" and b.counts for b in result.binds)
                    )
                    self.assertTrue(viewer_key.uses(result.binds, 261))

    def test_excluded_handler_still_replaces_slots_but_omits_rows_and_notices(self):
        files = {**FILES, "saves/Hero.skse": cosave(keys((1, 0, 57, 8)))}
        with TempTree(files) as root:
            snap = capture(DirVfs(root), include_save_sources=True)
            for path, skipped in (("", 1), (str(Path(root, "saves/Hero.ess")), 2)):
                with self.subTest(path=path):
                    result = scan(snap, save_path=path, frameworks=[("My EHS", ["myehs"])])
                    self.assertFalse(any(b.mod == "My EHS" for b in result.binds))
                    self.assertFalse(result.cant_read)
                    self.assertEqual(result.skipped, {"My EHS": skipped})
                    self.assertEqual(len(slots(result)), 4)
                    self.assertFalse(any(b.counts for b in slots(result)))
                    self.assertFalse(result.findings)

    def test_context_rules_cover_saved_assignments_before_user_overrides(self):
        files = {**FILES, "saves/Hero.skse": cosave(keys((1, 0, 57, 8)))}
        with TempTree(files) as root:
            result = scan(
                capture(DirVfs(root), include_save_sources=True),
                save_path=str(Path(root, "saves/Hero.ess")),
                contexts=[(["myehs"], "Inventory", {"EHS/Normal/item slot 8"})],
            )
            (row,) = [b for b in result.binds if b.source.vfs_path == "Hero.skse"]
            self.assertEqual(row.context, "Inventory")
            self.assertFalse(result.findings)
            changed = reapply(result, {"binds": {row.stable_key: "Gameplay"}, "mods": {}})
            self.assertEqual([f.severity for f in changed.findings], [Severity.CONFLICT])

    def test_empty_assignment_list_is_known_and_keyboard_slots_are_replaced(self):
        result = self.check_save(cosave())
        self.assertFalse(result.warnings)
        self.assertEqual(len(slots(result)), 4)
        for b in slots(result):
            self.assertFalse(b.counts)
            self.assertIn("replaced", view.set_in_text(b).lower())
        self.assertFalse(viewer_key.uses(result.binds, 2))
        self.assertFalse(viewer_key.uses(result.binds, 79))
        self.assertCountEqual(
            [b.action for b in result.binds if b.counts],
            ["Jump", "Hotkey1", "Hotkey1", "Hold to assign a hotkey"],
        )

    def test_saved_keys_replace_only_their_own_device_and_code(self):
        result = self.check_save(
            cosave(keys((1, 0, 2, 7), (2, 0, 63, 0x123), (1, 1, 0, 8)), keys((2, 0, 72, 0x456)))
        )
        self.assertFalse(result.warnings)
        rows = [b for b in result.binds if b.source.vfs_path == "Hero.skse"]
        self.assertCountEqual([b.chord.code for b in rows], [2, 63, 256, 72])
        self.assertTrue(all(b.counts and not b.source.can_open for b in rows))
        self.assertIn("Vampire", next(b for b in rows if b.chord.code == 72).action)
        self.assertIn(("Profile", "NAC"), view.detail(rows[0], result).grid)
        self.assertEqual(len(viewer_key.uses(result.binds, 2)), 1)
        self.assertIn("My EHS", viewer_key.uses(result.binds, 2)[0])
        self.assertFalse(viewer_key.uses(result.binds, 79))
        self.assertEqual(len(viewer_key.uses(result.binds, 63)), 1)

    def test_real_collision_and_user_context_override(self):
        result = self.check_save(cosave(keys((1, 0, 57, 8))))
        self.assertEqual([f.severity for f in result.findings], [Severity.CONFLICT])
        (row,) = [b for b in result.binds if b.source.vfs_path == "Hero.skse"]
        changed = reapply(result, {"binds": {row.stable_key: "Inventory"}, "mods": {}})
        self.assertFalse(changed.findings)
        self.assertFalse(any(b.counts for b in slots(changed)))

    def test_failing_handler_preserves_input_for_later_handlers(self):
        class Broken:
            NAME = "Other mod"
            DLL = "SKSE/Plugins/Other.dll"
            READS_SAVE = False

            @staticmethod
            def apply(binds, owner, save_path, profile):
                raise ValueError("bad mod config")

        files = {**FILES, "mods/Other/SKSE/Plugins/Other.dll": b""}
        with (
            TempTree(files) as root,
            patch.object(handlers, "HANDLERS", (Broken, *handlers.HANDLERS)),
        ):
            result = scan(capture(DirVfs(root)))
            self.assertTrue(any("Other mod" in w for w in result.warnings))
            self.assertFalse(viewer_key.uses(result.binds, 2))
            self.assertTrue(viewer_key.uses(result.binds, 57))

    def test_orphaned_cosave_cannot_restore_stale_assignments(self):
        files = {**FILES, "saves/Hero.skse": cosave(keys((1, 0, 2, 4)))}
        del files["saves/Hero.ess"]
        with TempTree(files) as root:
            result = scan(
                capture(DirVfs(root), include_save_sources=True),
                save_path=str(Path(root, "saves/Hero.ess")),
            )
            self.assertFalse(viewer_key.uses(result.binds, 2))
            self.assertTrue(result.warnings)

    def test_duplicate_key_is_ambiguous_within_one_form(self):
        result = self.check_save(cosave(keys((1, 0, 2, 4), (2, 0, 2, 50))))
        self.assertFalse(viewer_key.uses(result.binds, 2))
        self.assertTrue(result.warnings)

    def test_duplicate_key_in_two_forms_preserves_both_assignments(self):
        result = self.check_save(cosave(keys((1, 0, 2, 4)), keys((2, 0, 2, 50))))
        self.assertFalse(result.warnings)
        self.assertEqual(len(viewer_key.uses(result.binds, 2)), 2)
        self.assertFalse(any(f.severity is Severity.CONFLICT for f in result.findings))

    def test_matching_cosave_and_ess_contribute_independently(self):
        from .test_plugin_defaults import BASE, plugin
        from .test_save_keys import save_bytes

        files = {
            **FILES,
            BASE: plugin(),
            "saves/Hero.ess": save_bytes(63),
            "saves/Other.skse": cosave(keys((1, 0, 79, 4))),
            "saves/Hero.skse": cosave(keys((2, 0, 63, 0x123))),
        }
        with TempTree(files) as root:
            snap = capture(DirVfs(root, load_order=("OBody.esp",)), include_save_sources=True)
            save = Path(root, "saves/Hero.ess")
            result = scan(snap, save_path=str(save), profile="NAC")
            self.assertEqual([f.severity for f in result.findings], [Severity.CONFLICT])
            self.assertFalse(viewer_key.uses(result.binds, 79))
            save.with_suffix(".skse").write_bytes(b"truncated")
            rescanned = scan(snap, save_path=str(save), profile="NAC")
            self.assertFalse(rescanned.findings)
            (remaining,) = viewer_key.uses(rescanned.binds, 63)
            self.assertIn("Presets list key", remaining)

    def test_bad_or_absent_data_is_unknown_and_never_partially_applied(self):
        valid = cosave(keys((1, 0, 2, 4)))
        for data in (
            None,
            b"",
            valid[:-1],
            valid + b"x",
            valid.replace(b"SKHE", b"NONE"),
            cosave(version=99),
            valid.replace(b"PMAV", b"KHBK"),
            valid.replace(b"SKSE", b"FAKE"),
            valid.replace(b"SKHE" + pack("<I", 3), b"SKHE" + pack("<I", 2)),
            cosave(keys((1, 0, 2, 4)), pack("<I", 0xFFFFFFFF)),
            cosave(keys((1, 0, 0, 0))),
            cosave(keys((1, 1, 10, 0))),
            cosave(keys((7, 0, 3, 0))),
            cosave(keys((1, 0, 2, 255))),
        ):
            with self.subTest(data=data):
                result = self.check_save(data)
                self.assertTrue(any("Hero.skse" in w for w in result.warnings))
                self.assertFalse(viewer_key.uses(result.binds, 2))
                self.assertIn("unconfirmed", view.set_in_text(slots(result)[0]).lower())
                self.assertTrue(viewer_key.uses(result.binds, 57))
