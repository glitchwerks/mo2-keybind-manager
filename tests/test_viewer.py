"""Launch-time Magelight export and packaging with an isolated MO2 boundary."""

import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from keybind_manager import viewer
from keybind_manager.scanner import scan
from keybind_manager.snapshot import capture
from keybind_manager.vfs import DirVfs

from .helpers import TempTree
from .test_golden import GOLDEN_DIR
from .test_plugin_defaults import BASE, plugin
from .test_save_keys import save_bytes

# Only the plugin entry point needs MO2 and Qt. Exercise its registered callback
# with the real scanner and an on-disk fixture instead of a live game.
with patch.dict("sys.modules", {"mobase": Mock(IPluginTool=object), "PyQt6.QtGui": Mock()}):
    from keybind_manager import plugin_tools


class Organizer:
    profile = "Testing — 雪"
    enabled = True

    def __init__(self):
        self.values = {}

    def onAboutToRun(self, callback):
        self.launch = callback

    def getFileOrigins(self, path):
        return (
            ["Viewer"] if self.enabled and path == "Magelight/KeybindManager/manifest.json" else []
        )

    def profileName(self):
        return self.profile

    def overwritePath(self):
        return str(self.root)

    def persistent(self, plugin, key, fallback):
        if key == "context_overrides":
            return '{"mods":{"Wheeler":"Global"}}'
        if key == "hidden_contexts":
            return getattr(self, "hidden", fallback)
        return self.values.get(key, fallback)

    def setPersistent(self, plugin, key, value, sync):
        self.values[key] = value


class TestViewer(unittest.TestCase):
    def test_settings_paths_follow_the_active_companion(self):
        org = Mock()
        org.getFileOrigins.return_value = []
        self.assertIsNone(plugin_tools.settings_paths(org))
        org.getFileOrigins.return_value = ["Viewer"]
        docs = self.org.root
        path = docs / "SKSE/Magelight.json"
        org.managedGame().documentsDirectory().absolutePath.return_value = str(docs)
        org.resolvePath.return_value = ""
        self.assertEqual(plugin_tools.settings_paths(org), (path, None))
        org.resolvePath.side_effect = {
            "SKSE/Plugins/Magelight/Magelight.json": str(docs / "fallback.json")
        }.get
        self.assertEqual(plugin_tools.settings_paths(org), (path, docs / "fallback.json"))

    def test_missing_game_paths_do_not_prevent_opening_keybind_manager(self):
        org = Mock()
        org.managedGame.side_effect = RuntimeError("game unavailable")
        with self.assertLogs(plugin_tools.__name__, "WARNING"):
            self.assertIsNone(plugin_tools.settings_paths(org))

    def test_launch_allows_game_even_when_export_module_fails_to_load(self):
        with (
            patch.dict("sys.modules", {"keybind_manager.viewer": None}),
            self.assertLogs(plugin_tools.__name__, "ERROR"),
        ):
            self.assertTrue(self.org.launch("skse64_loader.exe"))
        self.assertFalse(self.file.exists())

    def test_package_includes_fonts_and_separates_demo_data(self):
        import zipfile

        from tools.package_viewer import build

        archive, preview = build(self.org.root)
        with zipfile.ZipFile(archive) as package:
            self.assertIsNone(package.testzip())
            self.assertIn(viewer.MANIFEST, package.namelist())
            version = json.loads(package.read(viewer.MANIFEST))["version"]
            self.assertEqual(archive.name, f"keybind-viewer-magelight-{version}.zip")
            for filename in (
                "unified.js",
                "unified.css",
                "browse-model.js",
                "projection-contract.js",
                "legacy-snapshot.js",
                "magelight-adapter.js",
                "index.html",
                "fonts/Cinzel-Medium.ttf",
                "fonts/OFL-Cinzel.txt",
                "fonts/OFL-BarlowSemiCondensed.txt",
            ):
                self.assertIn("Magelight/KeybindManager/" + filename, package.namelist())
            self.assertFalse(any("preview" in n or "viewer.json" in n for n in package.namelist()))
            self.assertNotIn("Magelight/KeybindManager/viewer.js", package.namelist())
        html = preview.read_text(encoding="utf-8")
        self.assertIn("Toggle casting mode", html)
        self.assertIn("data:font/ttf;base64,", html)
        self.assertIn("Browser preview", html)
        self.assertNotIn('src="viewer.js"', html)
        self.assertNotIn('href="viewer.css"', html)
        self.assertNotIn('src="unified.js"', html)
        self.assertNotIn('href="unified.css"', html)
        self.assertNotIn('id="importSnapshot"', html)

    def test_exporter_package_is_identifiable_in_mo2(self):
        import zipfile

        from tools.package_viewer import build_exporter

        archive = build_exporter(self.org.root)
        version = json.loads((Path(__file__).parents[1] / viewer.MANIFEST).read_bytes())["version"]
        self.assertEqual(archive.name, f"keybind-manager-exporter-{version}.zip")
        with zipfile.ZipFile(archive) as zf:
            self.assertIsNone(zf.testzip())
            self.assertIn("keybind_manager/viewer.py", zf.namelist())
            self.assertIn("keybind_manager/viewer_key.py", zf.namelist())
            self.assertIn("keybind_manager/ui/viewer_key.py", zf.namelist())
            self.assertEqual(
                zf.read("keybind_manager/BUILD").strip(), f"magelight-{version}".encode()
            )
            self.assertTrue(all(n.startswith("keybind_manager/") for n in zf.namelist()))

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.org = Organizer()
        self.org.root = Path(temp.name)
        self.file = self.org.root / "SKSE/Plugins/KeybindManager/viewer.json"
        self.projection_file = self.file.with_name("projection.json")
        self.tool = plugin_tools.KeybindManagerTool()
        self.tool.init(self.org)

    def assert_publication_pair(self):
        legacy = json.loads(self.file.read_bytes())
        current = json.loads(self.projection_file.read_bytes())
        self.assertEqual(legacy["schema"], 2)
        self.assertEqual(current["schema"], 3)
        self.assertEqual(current["publicationId"], legacy["publicationId"])
        self.assertEqual(current["profile"], legacy["profile"])
        self.assertEqual(current["generatedUtc"], legacy["generatedUtc"])
        self.assertEqual(current["snapshot"], legacy["snapshot"])
        self.assertEqual(len(current["rows"]), legacy["snapshot"]["coverage"]["total"])
        return current

    def test_export_includes_only_winning_keys(self):
        data = viewer.export_data(
            DirVfs(GOLDEN_DIR), self.org.profile, '{"mods":{"Wheeler":"Global"}}', ""
        )
        self.assertEqual(data["profile"], "Testing — 雪")
        self.assertEqual(data["schema"], 2)
        self.assertEqual(data["snapshot"]["mode"], "profile")
        self.assertEqual(data["snapshot"]["save"], "")
        self.assertEqual(data["snapshot"]["coverage"]["active"], 17)
        self.assertEqual(data["snapshot"]["coverage"]["total"], 19)
        self.assertEqual(len(data["binds"]), 17)
        for row in data["binds"]:
            self.assertEqual(
                set(row), {"mod", "action", "context", "device", "keys", "source", "setIn"}
            )
        wheel = [row for row in data["binds"] if row["mod"] == "Wheeler"]
        self.assertEqual({r["device"] for r in wheel}, {"Gamepad", "Mouse"})
        self.assertEqual({r["context"] for r in wheel}, {"Global"})
        self.assertIn(["LCtrl", "K"], [r["keys"] for r in data["binds"]])

    def test_selected_save_export_uses_production_scanner_and_safe_caption(self):
        files = {BASE: plugin(), "saves/Hero.ess": save_bytes(33)}
        with TempTree(files) as root:
            path = Path(root, "saves/Hero.ess")
            vfs = DirVfs(root, load_order=("OBody.esp",))
            data = viewer.export_data(vfs, "Test", "", "", save_path=str(path))
            self.assertEqual(data["snapshot"]["mode"], "save")
            self.assertEqual(data["snapshot"]["save"], "Hero.ess")
            self.assertEqual(data["snapshot"]["coverage"]["saved"], 1)
            (row,) = [r for r in data["binds"] if r["setIn"] == "Save game"]
            self.assertEqual(row["keys"], ["F"])
            self.assertEqual(row["source"], "Skyrim save")
            self.assertNotIn(root, json.dumps(data))
            self.assertEqual(path.read_bytes(), files["saves/Hero.ess"])

    def test_export_missing_save_falls_back_to_profile_with_notice(self):
        data = viewer.export_data(
            DirVfs(GOLDEN_DIR), "Test", "", "", save_path=str(self.org.root / "Gone.ess")
        )
        self.assertEqual(data["snapshot"]["mode"], "profile")
        self.assertEqual(data["snapshot"]["save"], "")
        self.assertTrue(data["snapshot"]["notice"])
        self.assertEqual(len(data["binds"]), 17)

    def test_malformed_save_falls_back_but_valid_save_without_recovered_values_does_not(self):
        path = self.org.root / "Hero.ess"
        path.write_bytes(b"TESV_SAVEGAME")
        data = viewer.export_data(DirVfs(GOLDEN_DIR), "Test", "", "", save_path=str(path))
        self.assertEqual(data["snapshot"]["mode"], "profile")
        self.assertTrue(data["snapshot"]["notice"])
        path.write_bytes(save_bytes())
        data = viewer.export_data(DirVfs(GOLDEN_DIR), "Test", "", "", save_path=str(path))
        self.assertEqual(data["snapshot"]["mode"], "save")
        self.assertEqual(data["snapshot"]["coverage"]["saved"], 0)

    def test_malformed_papyrus_block_falls_back_without_recovered_values(self):
        path = self.org.root / "Hero.ess"
        path.write_bytes(save_bytes(kind=99))
        vfs = DirVfs(GOLDEN_DIR)
        data = viewer.export_data(vfs, "Test", "", "", save_path=str(path))
        self.assertEqual(data["snapshot"]["mode"], "profile")
        self.assertEqual(data["snapshot"]["notice"], viewer.SAVE_UNAVAILABLE)
        self.assertEqual(data["binds"], viewer.export_data(vfs, "Test", "", "")["binds"])

        result = scan(vfs, save_path=str(path), profile=self.org.profile)
        with (
            patch("keybind_manager.vfs.profile_saves", return_value=[str(path)]),
            self.assertRaisesRegex(ValueError, "could not be read"),
        ):
            self.tool._publish_viewer_snapshot(
                self.org.profile, result, str(path), (), (), viewer.save_revision(str(path))
            )
        self.assertFalse(self.file.exists())
        self.assertNotIn(viewer.SAVE_CHOICES, self.org.values)

    def test_invalid_papyrus_instance_header_falls_back_to_profile_snapshot(self):
        from .test_generic_saved import complete_ess
        from .test_papyrus_members import example_save, invalid_instance_name

        path = self.org.root / "Hero.ess"
        path.write_bytes(complete_ess(invalid_instance_name(example_save())))
        data = viewer.export_data(DirVfs(GOLDEN_DIR), "Test", "", "", save_path=str(path))
        self.assertEqual(data["snapshot"]["mode"], "profile")
        self.assertEqual(data["snapshot"]["notice"], viewer.SAVE_UNAVAILABLE)

    def test_valid_papyrus_with_an_unresolved_member_is_still_a_save_snapshot(self):
        files = {BASE: plugin(), "saves/Hero.ess": save_bytes(kind=4)}
        with TempTree(files) as root:
            path = Path(root, "saves/Hero.ess")
            vfs = DirVfs(root, load_order=("OBody.esp",))
            data = viewer.export_data(vfs, "Test", "", "", save_path=str(path))
            self.assertEqual(data["snapshot"]["mode"], "save")
            self.assertEqual(data["snapshot"]["notice"], "")
            self.assertEqual(data["snapshot"]["coverage"]["saved"], 0)
            self.assertGreater(data["snapshot"]["coverage"]["warnings"], 0)

    def test_recovered_global_does_not_prove_papyrus_is_structurally_readable(self):
        from .test_generic_saved import complete_ess
        from .test_global_keymaps import _block, _row
        from .test_papyrus_members import FORM, papyrus_save

        saved = papyrus_save(
            [("Example", "", [("Key", "Int")])],
            [(1, "Example", 1)],
            [(1, [(99, 33)])],
            forms=(FORM,),
        )
        config = {
            "modName": "Fixture",
            "content": [
                {
                    "type": "keymap",
                    "id": "global",
                    "text": "Global",
                    "valueOptions": {
                        "sourceType": "GlobalValue",
                        "sourceForm": "OBody.esp|D6A",
                        "defaultValue": 33,
                    },
                }
            ],
        }
        files = {
            "mods/Helper/MCM/Config/Fixture/config.json": json.dumps(config),
            "saves/Hero.ess": complete_ess(saved, _block(_row(1, 38.0))),
        }
        with TempTree(files) as root:
            path = Path(root, "saves/Hero.ess")
            vfs = DirVfs(root, load_order=("OBody.esp",))
            result = scan(vfs, save_path=str(path), profile=self.org.profile)
            (global_bind,) = [b for b in result.binds if b.source.kind == "MCM saved keymap"]
            self.assertEqual(global_bind.source.real_path, str(path))
            self.assertEqual(global_bind.chord.code, 38)
            data = viewer.export_data(vfs, "Test", "", "", save_path=str(path))
            self.assertEqual(data["snapshot"]["mode"], "profile")
            self.assertEqual(data["snapshot"]["notice"], viewer.SAVE_UNAVAILABLE)
            with (
                patch("keybind_manager.vfs.profile_saves", return_value=[str(path)]),
                self.assertRaisesRegex(ValueError, "could not be read"),
            ):
                self.tool._publish_viewer_snapshot(
                    self.org.profile, result, str(path), (), (), viewer.save_revision(str(path))
                )
            self.assertFalse(self.file.exists())

    def test_cosave_bindings_and_revision_follow_production_handler(self):
        from .test_hotkey_handlers import FILES, cosave, keys

        files = {
            **FILES,
            "saves/Hero.ess": save_bytes(),
            "saves/Hero.skse": cosave(keys((1, 0, 57, 8))),
        }
        with TempTree(files) as root:
            path = Path(root, "saves/Hero.ess")
            vfs = DirVfs(root)
            revision = viewer.save_revision(str(path))
            data = viewer.export_data(vfs, "Test", "", "", save_path=str(path))
            self.assertEqual(data["snapshot"]["mode"], "save")
            self.assertGreater(data["snapshot"]["coverage"]["saved"], 0)
            self.assertTrue(
                any(row["setIn"] == "Save game" and row["mod"] == "My EHS" for row in data["binds"])
            )
            path.with_suffix(".skse").write_bytes(cosave())
            data = viewer.export_data(
                vfs, "Test", "", "", save_path=str(path), expected_revision=revision
            )
            self.assertEqual(data["snapshot"]["mode"], "profile")
            self.assertTrue(data["snapshot"]["notice"])

    def test_hidden_mods_and_contexts_match_direct_publication(self):
        from keybind_manager.scanner import scan

        vfs = DirVfs(GOLDEN_DIR)
        data = viewer.export_data(vfs, "Test", "", "Menu Mode", hidden_mods="Wheeler")
        direct = viewer.payload(scan(vfs), "Test", {"Menu Mode"}, hidden_mods={"Wheeler"})
        self.assertEqual(data["binds"], direct["binds"])
        self.assertEqual(data["snapshot"]["coverage"], direct["snapshot"]["coverage"])
        self.assertFalse(
            any(r["mod"] == "Wheeler" or r["context"] == "Menu Mode" for r in data["binds"])
        )

    def test_saved_selection_is_per_profile_and_requires_unique_current_file(self):
        saves = self.org.root / "saves"
        saves.mkdir()
        path = saves / "Hero.ess"
        path.write_bytes(save_bytes())
        raw = viewer.with_save_choice("", "First", str(path))
        self.assertEqual(viewer.save_choice(raw, "First"), "Hero.ess")
        self.assertFalse(viewer.save_choice(raw, "Second"))
        self.assertNotIn(str(saves), raw)
        self.assertEqual(viewer.resolve_save([str(path)], "Hero.ess"), str(path))
        other = self.org.root / "other"
        other.mkdir()
        duplicate = other / "Hero.ess"
        duplicate.write_bytes(save_bytes())
        self.assertFalse(viewer.resolve_save([str(path), str(duplicate)], "Hero.ess"))
        self.assertFalse(viewer.resolve_save([str(path)], "../Hero.ess"))
        self.assertFalse(viewer.save_choice('{"First":"a/b.ess"}', "First"))
        self.assertFalse(viewer.save_choice("malformed", "First"))
        path.unlink()
        self.assertFalse(viewer.resolve_save([str(path)], "Hero.ess"))
        self.assertFalse(viewer.save_choice(viewer.with_save_choice(raw, "First", ""), "First"))

    def test_registered_callback_reads_current_profile_and_settings_on_each_launch(self):
        with patch("keybind_manager.vfs.OrganizerVfs", return_value=DirVfs(GOLDEN_DIR)):
            self.assertTrue(self.org.launch(r"C:\Games\NolvusLauncher.exe"))
            data = json.loads(self.file.read_bytes())
            self.assertEqual(data["profile"], "Testing — 雪")
            self.assertEqual(len(data["binds"]), 17)
            current = self.assert_publication_pair()
            self.org.profile = "Other"
            self.org.hidden = "Global"
            self.assertTrue(self.org.launch("SKSE64_LOADER.EXE"))
            data = json.loads(self.file.read_bytes())
            self.assertEqual(data["profile"], "Other")
            self.assertFalse(any(b["mod"] == "Wheeler" for b in data["binds"]))
            next_projection = self.assert_publication_pair()
            self.assertNotEqual(next_projection["publicationId"], current["publicationId"])
            self.assertGreater(next_projection["generation"], current["generation"])

    def test_explicit_and_launch_publication_preserve_assumed_analysis(self):
        self.org.values["assume_defaults"] = "1"
        result = scan(DirVfs(GOLDEN_DIR))
        self.tool._publish_viewer_snapshot(
            self.org.profile, result, "", (), (), None, assume_defaults=True
        )
        published = self.assert_publication_pair()
        self.assertTrue(published["assumeDefaults"])
        with patch("keybind_manager.vfs.OrganizerVfs", return_value=DirVfs(GOLDEN_DIR)):
            self.assertTrue(self.org.launch("skse64_loader.exe"))
        self.assertTrue(self.assert_publication_pair()["assumeDefaults"])

    def test_published_save_is_rescanned_on_launch_without_borrowing_other_profiles(self):
        files = {BASE: plugin(), "saves/Hero.ess": save_bytes(33)}
        with TempTree(files) as root:
            path = Path(root, "saves/Hero.ess")
            vfs = DirVfs(root, load_order=("OBody.esp",))
            result = scan(
                capture(vfs, include_save_sources=True),
                save_path=str(path),
                profile=self.org.profile,
            )
            with (
                patch("keybind_manager.vfs.OrganizerVfs", return_value=vfs),
                patch("keybind_manager.vfs.profile_saves", return_value=[str(path)]),
            ):
                self.tool._publish_viewer_snapshot(
                    self.org.profile, result, str(path), (), (), viewer.save_revision(str(path))
                )
                data = json.loads(self.file.read_bytes())
                self.assertEqual(data["snapshot"]["mode"], "save")
                self.assertEqual(self.assert_publication_pair()["snapshot"]["mode"], "save")
                self.assertEqual(
                    viewer.save_choice(self.org.values[viewer.SAVE_CHOICES], self.org.profile),
                    "Hero.ess",
                )
                self.assertTrue(self.org.launch("skse64_loader.exe"))
                refreshed = json.loads(self.file.read_bytes())
                self.assertEqual(self.assert_publication_pair()["snapshot"]["mode"], "save")
                (row,) = [b for b in refreshed["binds"] if b["setIn"] == "Save game"]
                self.assertEqual(row["keys"], ["F"])
                original_profile = self.org.profile
                self.org.profile = "Other"
                self.assertTrue(self.org.launch("skse64_loader.exe"))
                other = json.loads(self.file.read_bytes())
                self.assertEqual(other["profile"], "Other")
                self.assertEqual(other["snapshot"]["mode"], "profile")
                self.assertFalse(any(b["setIn"] == "Save game" for b in other["binds"]))
                self.assertEqual(
                    viewer.save_choice(self.org.values[viewer.SAVE_CHOICES], original_profile),
                    "Hero.ess",
                )
                self.org.profile = original_profile
                path.write_bytes(save_bytes(34))
                self.assertTrue(self.org.launch("skse64_loader.exe"))
                changed = json.loads(self.file.read_bytes())
                self.assertEqual(changed["snapshot"]["mode"], "profile")
                self.assertTrue(changed["snapshot"]["notice"])
                self.assertFalse(
                    viewer.save_choice(self.org.values[viewer.SAVE_CHOICES], original_profile)
                )

    def test_unavailable_published_save_falls_back_and_clears_choice_on_launch(self):
        path = self.org.root / "Gone.ess"
        path.write_bytes(save_bytes())
        self.org.values[viewer.SAVE_CHOICES] = viewer.with_save_choice(
            "", self.org.profile, str(path)
        )
        path.unlink()
        with (
            patch("keybind_manager.vfs.OrganizerVfs", return_value=DirVfs(GOLDEN_DIR)),
            patch("keybind_manager.vfs.profile_saves", return_value=[]),
        ):
            self.assertTrue(self.org.launch("skse64_loader.exe"))
            data = json.loads(self.file.read_bytes())
            self.assertEqual(data["snapshot"]["mode"], "profile")
            self.assertTrue(data["snapshot"]["notice"])
            self.assertFalse(
                viewer.save_choice(self.org.values[viewer.SAVE_CHOICES], self.org.profile)
            )

    def test_launch_fallback_is_published_even_if_stale_choice_cannot_be_cleared(self):
        path = self.org.root / "Gone.ess"
        path.write_bytes(save_bytes())
        choices = viewer.with_save_choice("", self.org.profile, str(path))
        self.org.values[viewer.SAVE_CHOICES] = choices
        viewer.publish(self.file, {"old": True})
        path.unlink()
        with (
            patch("keybind_manager.vfs.OrganizerVfs", return_value=DirVfs(GOLDEN_DIR)),
            patch("keybind_manager.vfs.profile_saves", return_value=[]),
            patch.object(self.org, "setPersistent", side_effect=OSError("settings unavailable")),
            self.assertLogs(plugin_tools.__name__, "ERROR"),
        ):
            self.assertTrue(self.org.launch("skse64_loader.exe"))
        self.assertEqual(self.org.values[viewer.SAVE_CHOICES], choices)
        data = json.loads(self.file.read_bytes())
        self.assertEqual(data["snapshot"]["mode"], "profile")
        self.assertEqual(data["snapshot"]["notice"], viewer.SAVE_UNAVAILABLE)

    def test_save_selection_change_invalidates_published_save_and_profile_only_can_publish(self):
        path = self.org.root / "Hero.ess"
        path.write_bytes(save_bytes())
        self.org.values[viewer.SAVE_CHOICES] = viewer.with_save_choice(
            "", self.org.profile, str(path)
        )
        viewer.publish(self.file, {"schema": 2, "old": True})
        self.tool._viewer_selection_changed(self.org.profile, str(path))
        self.assertTrue(json.loads(self.file.read_bytes())["old"])
        self.tool._viewer_selection_changed(self.org.profile, "")
        self.assertFalse(viewer.save_choice(self.org.values[viewer.SAVE_CHOICES], self.org.profile))
        invalid = json.loads(self.file.read_bytes())
        self.assertTrue(invalid["unavailable"])
        self.assertEqual(invalid["reason"], "selection_changed")
        current = json.loads(self.projection_file.read_bytes())
        self.assertTrue(current["unavailable"])
        self.assertEqual(current["reason"], invalid["reason"])
        self.assertEqual(current["publicationId"], invalid["publicationId"])
        result = scan(DirVfs(GOLDEN_DIR))
        self.tool._publish_viewer_snapshot(self.org.profile, result, "", (), (), None)
        self.assertEqual(json.loads(self.file.read_bytes())["snapshot"]["mode"], "profile")

    def test_selection_change_after_profile_switch_clears_only_dialog_profile_choice(self):
        first = self.org.profile
        path = self.org.root / "Hero.ess"
        path.write_bytes(save_bytes())
        other = self.org.root / "Other.ess"
        other.write_bytes(save_bytes())
        choices = viewer.with_save_choice("", first, str(path))
        choices = viewer.with_save_choice(choices, "Other", str(other))
        self.org.values[viewer.SAVE_CHOICES] = choices
        self.org.profile = "Other"
        viewer.publish(self.file, {"profile": "Other"})

        self.tool._viewer_selection_changed(first, "")

        stored = self.org.values[viewer.SAVE_CHOICES]
        self.assertFalse(viewer.save_choice(stored, first))
        self.assertEqual(viewer.save_choice(stored, "Other"), "Other.ess")
        self.assertEqual(json.loads(self.file.read_bytes()), {"profile": "Other"})

    def test_launch_falls_back_when_save_or_cosave_changes_during_export_staging(self):
        from .test_hotkey_handlers import cosave, keys

        files = {BASE: plugin(), "saves/Hero.ess": save_bytes(33)}
        with TempTree(files) as root:
            path = Path(root, "saves/Hero.ess")
            companion = path.with_suffix(".skse")
            vfs = DirVfs(root, load_order=("OBody.esp",))
            original_write = Path.write_text
            original_replace = Path.replace

            for changed, contents in (
                (path, save_bytes(34)),
                (companion, cosave(keys((1, 0, 57, 8)))),
            ):
                with self.subTest(changed=changed.suffix):
                    path.write_bytes(save_bytes(33))
                    companion.write_bytes(cosave())
                    self.org.values[viewer.SAVE_CHOICES] = viewer.with_save_choice(
                        "", self.org.profile, str(path)
                    )
                    published_modes = []

                    def write_and_change_save(file, *args, **kwargs):
                        written = original_write(file, *args, **kwargs)
                        if json.loads(file.read_bytes())["snapshot"]["mode"] == "save":
                            replacement = changed.with_suffix(".replacement")
                            replacement.write_bytes(contents)
                            original_replace(replacement, changed)
                        return written

                    def observe_replace(file, *args, **kwargs):
                        published_modes.append(json.loads(file.read_bytes())["snapshot"]["mode"])
                        return original_replace(file, *args, **kwargs)

                    with (
                        patch("keybind_manager.vfs.OrganizerVfs", return_value=vfs),
                        patch("keybind_manager.vfs.profile_saves", return_value=[str(path)]),
                        patch.object(
                            Path, "write_text", autospec=True, side_effect=write_and_change_save
                        ),
                        patch.object(Path, "replace", autospec=True, side_effect=observe_replace),
                    ):
                        self.assertTrue(self.org.launch("skse64_loader.exe"))

                    data = json.loads(self.file.read_bytes())
                    self.assertEqual(published_modes, ["profile", "profile"])
                    self.assertEqual(data["snapshot"]["mode"], "profile")
                    self.assertEqual(data["snapshot"]["notice"], viewer.SAVE_UNAVAILABLE)
                    self.assertFalse(any(b["setIn"] == "Save game" for b in data["binds"]))
                    self.assertFalse(
                        viewer.save_choice(self.org.values[viewer.SAVE_CHOICES], self.org.profile)
                    )
                    self.assert_publication_pair()
                    self.assertEqual(
                        set(self.file.parent.iterdir()), {self.file, self.projection_file}
                    )

    def test_launch_profile_switch_during_export_staging_preserves_other_profile_output(self):
        viewer.publish(self.file, {"profile": "Other"})
        original_write = Path.write_text

        def write_and_switch_profile(file, *args, **kwargs):
            written = original_write(file, *args, **kwargs)
            self.org.profile = "Other"
            return written

        with (
            patch("keybind_manager.vfs.OrganizerVfs", return_value=DirVfs(GOLDEN_DIR)),
            patch.object(Path, "write_text", autospec=True, side_effect=write_and_switch_profile),
            self.assertLogs(plugin_tools.__name__, "ERROR"),
        ):
            self.assertTrue(self.org.launch("skse64_loader.exe"))
        self.assertEqual(json.loads(self.file.read_bytes()), {"profile": "Other"})
        self.assertEqual(list(self.file.parent.iterdir()), [self.file])

    def test_launch_fallback_staging_revalidates_companion_and_overwrite_target(self):
        path = self.org.root / "Hero.ess"
        path.write_bytes(save_bytes())
        original_root = self.org.root
        original_write = Path.write_text
        for change in ("disable", "overwrite"):
            with self.subTest(change=change):
                self.org.enabled = True
                self.org.root = original_root
                self.org.values[viewer.SAVE_CHOICES] = viewer.with_save_choice(
                    "", self.org.profile, str(path)
                )
                viewer.publish(self.file, {"old": True})

                def change_during_fallback(file, *args, **kwargs):
                    written = original_write(file, *args, **kwargs)
                    if change == "disable":
                        self.org.enabled = False
                    else:
                        self.org.root = original_root / "new-overwrite"
                    return written

                with (
                    patch("keybind_manager.vfs.OrganizerVfs", return_value=DirVfs(GOLDEN_DIR)),
                    patch("keybind_manager.vfs.profile_saves", return_value=[]),
                    patch.object(
                        Path, "write_text", autospec=True, side_effect=change_during_fallback
                    ),
                    self.assertLogs(plugin_tools.__name__, "ERROR"),
                ):
                    self.assertTrue(self.org.launch("skse64_loader.exe"))
                self.assertEqual(json.loads(self.file.read_bytes()), {"old": True})
                self.assertEqual(list(self.file.parent.iterdir()), [self.file])
                self.assertFalse((original_root / "new-overwrite").exists())

    def test_publish_rejects_a_different_profile_or_save_not_in_inventory(self):
        result = scan(DirVfs(GOLDEN_DIR))
        with self.assertRaises(ValueError):
            self.tool._publish_viewer_snapshot("Other", result, "", (), (), None)
        with (
            patch("keybind_manager.vfs.profile_saves", return_value=[]),
            self.assertRaises(ValueError),
        ):
            self.tool._publish_viewer_snapshot(self.org.profile, result, "Hero.ess", (), (), None)
        self.assertFalse(self.file.exists())

    def test_publish_rejects_unreadable_save_and_profile_switch_during_inventory(self):
        path = self.org.root / "Hero.ess"
        path.write_bytes(b"TESV_SAVEGAME")
        result = scan(DirVfs(GOLDEN_DIR))
        with (
            patch("keybind_manager.vfs.profile_saves", return_value=[str(path)]),
            self.assertRaises(ValueError),
        ):
            self.tool._publish_viewer_snapshot(
                self.org.profile, result, str(path), (), (), viewer.save_revision(str(path))
            )
        path.write_bytes(save_bytes())

        def switch_profile(*args):
            self.org.profile = "Other"
            return [str(path)]

        with (
            patch("keybind_manager.vfs.profile_saves", side_effect=switch_profile),
            self.assertRaises(ValueError),
        ):
            self.tool._publish_viewer_snapshot(
                self.org.profile, result, str(path), (), (), viewer.save_revision(str(path))
            )
        self.assertFalse(self.file.exists())
        self.assertNotIn(viewer.SAVE_CHOICES, self.org.values)

    def test_publish_rejects_save_or_cosave_mutated_after_dialog_revision_check(self):
        from .test_hotkey_handlers import cosave, keys

        path = self.org.root / "Hero.ess"
        other = path.with_suffix(".skse")
        result = scan(DirVfs(GOLDEN_DIR))
        for changed_file, changed_data in (
            (path, save_bytes(34)),
            (other, cosave(keys((1, 0, 57, 8)))),
        ):
            with self.subTest(file=changed_file.suffix):
                path.write_bytes(save_bytes(33))
                other.write_bytes(cosave())
                revision = viewer.save_revision(str(path))
                # Replacing a save changes file identity even on Windows filesystems
                # where consecutive same-size writes can share a modification time.
                replacement = changed_file.with_suffix(".replacement")
                replacement.write_bytes(changed_data)
                replacement.replace(changed_file)
                self.assertNotEqual(viewer.save_revision(str(path)), revision)
                with (
                    patch("keybind_manager.vfs.profile_saves", return_value=[str(path)]),
                    self.assertRaises(ValueError),
                ):
                    self.tool._publish_viewer_snapshot(
                        self.org.profile, result, str(path), (), (), revision
                    )
                self.assertFalse(self.file.exists())
                self.assertNotIn(viewer.SAVE_CHOICES, self.org.values)

    def test_publish_revalidates_revision_after_staging_export(self):
        path = self.org.root / "Hero.ess"
        path.write_bytes(save_bytes(33))
        revision = viewer.save_revision(str(path))
        result = scan(DirVfs(GOLDEN_DIR))
        original_write = Path.write_text

        def write_and_change_save(file, *args, **kwargs):
            written = original_write(file, *args, **kwargs)
            replacement = path.with_suffix(".replacement")
            replacement.write_bytes(save_bytes(34))
            replacement.replace(path)
            self.assertNotEqual(viewer.save_revision(str(path)), revision)
            return written

        with (
            patch("keybind_manager.vfs.profile_saves", return_value=[str(path)]),
            patch.object(Path, "write_text", autospec=True, side_effect=write_and_change_save),
            self.assertRaises(ValueError),
        ):
            self.tool._publish_viewer_snapshot(
                self.org.profile, result, str(path), (), (), revision
            )
        self.assertEqual(list(self.file.parent.iterdir()), [])
        self.assertEqual(self.org.values.get(viewer.SAVE_CHOICES, ""), "")

    def test_publish_revalidates_revision_before_legacy_pair_commit(self):
        result = scan(DirVfs(GOLDEN_DIR))
        self.tool._publish_viewer_snapshot(self.org.profile, result, "", (), (), None)
        committed = self.assert_publication_pair()
        old_legacy = self.file.read_bytes()
        old_choice = self.org.values[viewer.SAVE_CHOICES]
        path = self.org.root / "Hero.ess"
        path.write_bytes(save_bytes(33))
        revision = viewer.save_revision(str(path))
        original_write = Path.write_text

        def change_save_during_legacy_staging(file, *args, **kwargs):
            written = original_write(file, *args, **kwargs)
            if json.loads(file.read_bytes())["schema"] == viewer.SCHEMA:
                replacement = path.with_suffix(".replacement")
                replacement.write_bytes(save_bytes(34))
                replacement.replace(path)
                self.assertNotEqual(viewer.save_revision(str(path)), revision)
            return written

        with (
            patch("keybind_manager.vfs.profile_saves", return_value=[str(path)]),
            patch.object(
                Path, "write_text", autospec=True, side_effect=change_save_during_legacy_staging
            ),
            self.assertRaisesRegex(ValueError, "Selected save changed"),
        ):
            self.tool._publish_viewer_snapshot(
                self.org.profile, result, str(path), (), (), revision
            )
        self.assertEqual(self.file.read_bytes(), old_legacy)
        current = json.loads(self.projection_file.read_bytes())
        self.assertNotEqual(current["publicationId"], committed["publicationId"])
        self.assertEqual(self.org.values[viewer.SAVE_CHOICES], old_choice)

    def test_publish_persistence_failure_keeps_existing_export(self):
        viewer.publish(self.file, {"old": True})
        result = scan(DirVfs(GOLDEN_DIR))
        with (
            patch.object(self.org, "setPersistent", side_effect=OSError("settings unavailable")),
            self.assertRaises(OSError),
        ):
            self.tool._publish_viewer_snapshot(self.org.profile, result, "", (), (), None)
        self.assertEqual(json.loads(self.file.read_bytes()), {"old": True})

    def test_publish_write_failure_restores_previous_persisted_choice(self):
        path = self.org.root / "Hero.ess"
        path.write_bytes(save_bytes())
        previous = viewer.with_save_choice("", self.org.profile, str(path))
        self.org.values[viewer.SAVE_CHOICES] = previous
        viewer.publish(self.file, {"old": True})
        result = scan(DirVfs(GOLDEN_DIR))

        def fail_replace(*args):
            self.assertFalse(
                viewer.save_choice(self.org.values[viewer.SAVE_CHOICES], self.org.profile)
            )
            raise PermissionError("overwrite unavailable")

        with (
            patch.object(Path, "replace", side_effect=fail_replace),
            self.assertRaises(PermissionError),
        ):
            self.tool._publish_viewer_snapshot(self.org.profile, result, "", (), (), None)
        self.assertEqual(self.org.values[viewer.SAVE_CHOICES], previous)
        self.assertEqual(json.loads(self.file.read_bytes()), {"old": True})

    def test_interrupted_projection_pair_keeps_committed_legacy_and_restores_choice(self):
        result = scan(DirVfs(GOLDEN_DIR))
        self.tool._publish_viewer_snapshot(self.org.profile, result, "", (), (), None)
        committed = self.assert_publication_pair()
        old_legacy = self.file.read_bytes()
        path = self.org.root / "Hero.ess"
        path.write_bytes(save_bytes())
        self.org.values[viewer.SAVE_CHOICES] = viewer.with_save_choice(
            "", self.org.profile, str(path)
        )
        previous = self.org.values[viewer.SAVE_CHOICES]
        original_replace = Path.replace

        def fail_legacy_replace(source, target):
            if target == self.file:
                raise PermissionError("legacy commit unavailable")
            return original_replace(source, target)

        with (
            patch.object(Path, "replace", autospec=True, side_effect=fail_legacy_replace),
            self.assertRaises(PermissionError),
        ):
            self.tool._publish_viewer_snapshot(self.org.profile, result, "", (), (), None)
        self.assertEqual(self.file.read_bytes(), old_legacy)
        current = json.loads(self.projection_file.read_bytes())
        self.assertNotEqual(current["publicationId"], committed["publicationId"])
        self.assertEqual(self.org.values[viewer.SAVE_CHOICES], previous)

    def test_explicit_publication_revalidates_companion_before_committing_pair(self):
        result = scan(DirVfs(GOLDEN_DIR))
        self.tool._publish_viewer_snapshot(self.org.profile, result, "", (), (), None)
        old_legacy = self.file.read_bytes()
        original_replace = Path.replace

        def disable_after_projection(source, target):
            replaced = original_replace(source, target)
            if target == self.projection_file:
                self.org.enabled = False
            return replaced

        with (
            patch.object(Path, "replace", autospec=True, side_effect=disable_after_projection),
            self.assertRaisesRegex(ValueError, "companion is no longer enabled"),
        ):
            self.tool._publish_viewer_snapshot(self.org.profile, result, "", (), (), None)
        self.assertEqual(self.file.read_bytes(), old_legacy)

    def test_publish_revalidates_after_persisting_choice_and_reports_rollback_failure(self):
        path = self.org.root / "Hero.ess"
        path.write_bytes(save_bytes(33))
        revision = viewer.save_revision(str(path))
        viewer.publish(self.file, {"old": True})
        result = scan(DirVfs(GOLDEN_DIR))
        set_persistent = self.org.setPersistent

        def persist_and_change_profile(*args):
            set_persistent(*args)
            self.org.profile = "Other"

        original_profile = self.org.profile
        with (
            patch("keybind_manager.vfs.profile_saves", return_value=[str(path)]),
            patch.object(self.org, "setPersistent", side_effect=persist_and_change_profile),
            self.assertRaises(ValueError),
        ):
            self.tool._publish_viewer_snapshot(
                original_profile, result, str(path), (), (), revision
            )
        self.assertEqual(self.org.values.get(viewer.SAVE_CHOICES, ""), "")
        self.assertEqual(json.loads(self.file.read_bytes()), {"old": True})
        self.org.profile = original_profile
        with (
            patch.object(self.org, "setPersistent", side_effect=[None, OSError("rollback failed")]),
            patch.object(Path, "replace", side_effect=PermissionError("write failed")),
            self.assertLogs(plugin_tools.__name__, "ERROR"),
            self.assertRaisesRegex(RuntimeError, "previous save choice could not be restored"),
        ):
            self.tool._publish_viewer_snapshot(self.org.profile, result, "", (), (), None)
        self.assertEqual(json.loads(self.file.read_bytes()), {"old": True})

    def test_no_output_for_tools_or_disabled_profile(self):
        self.assertTrue(self.org.launch("SSEEdit.exe"))
        self.org.enabled = False
        self.assertTrue(self.org.launch("skse64_loader.exe"))
        self.assertFalse(self.file.exists())

    def test_hidden_contexts_follow_overrides_and_can_be_shown_again(self):
        overrides = '{"mods":{"Wheeler":"Global"}}'
        binds = viewer.export_data(DirVfs(GOLDEN_DIR), "Test", overrides, "Global\nMenu Mode")[
            "binds"
        ]
        self.assertTrue(binds)
        self.assertFalse(
            any(b["mod"] == "Wheeler" or b["context"] in ("Global", "Menu Mode") for b in binds)
        )
        self.assertEqual(
            len(viewer.export_data(DirVfs(GOLDEN_DIR), "Test", overrides, "")["binds"]), 17
        )

    def test_failed_scan_invalidates_old_profile_and_allows_launch(self):
        viewer.publish(self.file, {"profile": "Old"})
        with (
            patch.object(viewer, "capture", side_effect=RuntimeError("no snapshot")),
            self.assertLogs(plugin_tools.__name__, "ERROR"),
        ):
            self.assertTrue(self.org.launch("skse64_loader.exe"))
        legacy = json.loads(self.file.read_bytes())
        current = json.loads(self.projection_file.read_bytes())
        self.assertTrue(legacy["unavailable"] and current["unavailable"])
        self.assertEqual(legacy["reason"], "scan_failed")
        self.assertEqual(current["reason"], legacy["reason"])
        self.assertEqual(current["publicationId"], legacy["publicationId"])

    def test_write_failure_cleans_temp_and_allows_launch(self):
        with (
            patch("keybind_manager.vfs.OrganizerVfs", return_value=DirVfs(GOLDEN_DIR)),
            patch.object(Path, "replace", side_effect=PermissionError()),
            self.assertLogs(plugin_tools.__name__, "ERROR"),
        ):
            self.assertTrue(self.org.launch("skse64_loader.exe"))
        self.assertEqual(list(self.file.parent.iterdir()), [])

    def test_manifest_grants_only_the_export_folder(self):
        from zipfile import ZipFile

        from tools.package_viewer import build

        manifest = Path(viewer.MANIFEST)
        archive, _ = build(self.org.root)
        with ZipFile(archive) as package:
            spec = json.loads(package.read(manifest.as_posix()))
            self.assertEqual(spec["readFolders"], ["SKSE/Plugins/KeybindManager"])
            self.assertEqual(spec["modId"], manifest.parent.name)
            self.assertEqual(spec["views"]["viewer"]["gamepad"], "keys")
            self.assertTrue(spec["views"]["viewer"]["launcher"])
            self.assertIn(
                (manifest.parent / spec["views"]["viewer"]["path"]).as_posix(),
                package.namelist(),
            )
