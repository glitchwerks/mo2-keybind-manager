import os
import unittest
from contextlib import nullcontext
from types import SimpleNamespace
from unittest.mock import patch

from keybind_manager.model import SetIn
from keybind_manager.vfs import (
    GAME,
    GAME_ROOT,
    OVERWRITE,
    DirVfs,
    OrganizerVfs,
    resolve,
    set_in_for,
)

from .helpers import TempTree


class TestDirVfs(unittest.TestCase):
    FILES = {
        "mods/A/MCM/Config/ModA/config.json": "{}",
        "mods/B/mcm/config/moda/CONFIG.json": "{}",
        "mods/B/MCM/Config/ModB/settings.ini": "",
        "overwrite/MCM/Settings/ModA.ini": "",
        "game/Interface/Controls/PC/controlmap.txt": "",
    }

    def test_priority_order_winner_first(self):
        with TempTree(self.FILES) as root:
            vfs = DirVfs(root, priority=["B", "A"])  # A wins
            copies = vfs.origins("MCM/Config/ModA/config.json")
            self.assertEqual([c.origin for c in copies], ["A", "B"])
            vfs = DirVfs(root, priority=["A", "B"])  # B wins
            self.assertEqual(vfs.origins("mcm/CONFIG/moda/config.JSON")[0].origin, "B")

    def test_list_and_find_case_insensitive(self):
        with TempTree(self.FILES) as root:
            vfs = DirVfs(root)
            self.assertEqual([d.casefold() for d in vfs.list_dirs("MCM/Config")], ["moda", "modb"])
            self.assertEqual(len(vfs.find("mcm/config/ModB", "*.INI")), 1)
            self.assertEqual(vfs.find("MCM/Settings", "*.ini"), ["MCM/Settings/ModA.ini"])

    def test_overwrite_and_game(self):
        with TempTree(self.FILES) as root:
            vfs = DirVfs(root)
            self.assertEqual(vfs.origins("MCM/Settings/ModA.ini")[0].origin, OVERWRITE)
            self.assertEqual(vfs.origins("Interface/Controls/PC/controlmap.txt")[0].origin, GAME)
            self.assertEqual(resolve(vfs, "missing.txt"), "")
            self.assertEqual(vfs.custom_controlmap(), "")

    def test_set_in(self):
        with TempTree(self.FILES) as root:
            vfs = DirVfs(root)
            ow = resolve(vfs, "MCM/Settings/ModA.ini")
            self.assertEqual(set_in_for(vfs, "MCM/Settings/ModA.ini", ow), SetIn.OVERWRITE)
            cfg = resolve(vfs, "MCM/Config/ModB/settings.ini")
            self.assertEqual(
                set_in_for(vfs, "MCM/Config/ModB/settings.ini", cfg), SetIn.MOD_DEFAULT
            )
            real = os.path.join(root, "mods", "A", "x.txt")
            self.assertEqual(set_in_for(vfs, "x.txt", real), SetIn.MOD_FILE)

    def test_root_files_priority(self):
        files = {
            "gameroot/enblocal.ini": "",
            "mods/Low/Root/ENBLOCAL.ini": "",
            "mods/High/Root/enblocal.ini": "",
            "overwrite/Root/enblocal.ini": "",
        }
        with TempTree(files) as root:
            copies = DirVfs(root, ["Low", "High"]).root_files("enblocal.ini")
        self.assertEqual([c.origin for c in copies], [OVERWRITE, "High", "Low", GAME_ROOT])

    def test_exact_data_file_priority_and_case(self):
        files = {
            "game/SKSE/Plugins/StorageUtilData/Keys.json": "g",
            "mods/Low/skse/plugins/storageutildata/keys.JSON": "l",
            "mods/High/SKSE/Plugins/StorageUtilData/keys.json": "h",
            "overwrite/SKSE/Plugins/StorageUtilData/Keys.json": "o",
        }
        with TempTree(files) as root:
            vfs = DirVfs(root, ["Low", "High"])
            copies = vfs.data_file("skse/PLUGINS/StorageUtilData/keys.json")
            self.assertEqual([c.origin for c in copies], [OVERWRITE, "High", "Low", GAME])
            self.assertEqual(vfs.data_file("SKSE/Plugins/StorageUtilData/missing.json"), [])

    def test_invalid_data_paths_are_refused(self):
        with TempTree({"mods/A/data.json": ""}) as root:
            vfs = DirVfs(root)
            for path in (
                "../data.json",
                "/data.json",
                "C:/data.json",
                "x//data.json",
                "NUL.json",
                "data.json.",
            ):
                with self.subTest(path=path), self.assertRaises(ValueError):
                    vfs.data_file(path)

    def test_data_lookup_does_not_fall_through_inaccessible_layer(self):
        with TempTree({"mods/A/keys.json": "a", "overwrite/keys.json": "o"}) as root:
            vfs = DirVfs(root)
            real_scandir = os.scandir

            def scan(folder):
                if os.path.basename(folder).casefold() == "overwrite":
                    raise PermissionError("inaccessible winner")
                return real_scandir(folder)

            with patch("keybind_manager.vfs.os.scandir", side_effect=scan):
                with self.assertRaises(PermissionError):
                    vfs.data_file("keys.json")

    def test_data_lookup_rejects_escape_even_with_lower_valid_file(self):
        with TempTree({"mods/A/keys.json": "a", "outside.json": "private"}) as root:
            overwrite = os.path.join(root, "overwrite")
            os.mkdir(overwrite)
            try:
                os.symlink(os.path.join(root, "outside.json"), os.path.join(overwrite, "keys.json"))
            except OSError as exc:
                self.skipTest(f"Symbolic links unavailable: {exc.strerror}")
            with self.assertRaisesRegex(ValueError, "outside its layer"):
                DirVfs(root).data_file("keys.json")

    def test_data_lookup_and_archive_winners_reject_case_ambiguity(self):
        with TempTree({"mods/A/keys.json": "a", "overwrite/keys.json": "o"}) as root:
            vfs = DirVfs(root, archives=("A.bsa",))
            real_scandir = os.scandir

            def scan(folder):
                if os.path.basename(folder).casefold() == "overwrite":
                    return nullcontext(
                        [
                            SimpleNamespace(name=name, path=os.path.join(folder, name))
                            for name in ("keys.json", "KEYS.JSON", "A.bsa", "a.BSA")
                        ]
                    )
                return real_scandir(folder)

            with patch("keybind_manager.vfs.os.scandir", side_effect=scan):
                with self.assertRaisesRegex(ValueError, "Ambiguous case-insensitive"):
                    vfs.data_file("keys.json")
                with self.assertRaisesRegex(ValueError, "Ambiguous active BSA winner"):
                    vfs.archive_files()

    def test_archive_manifest_requires_exact_winners(self):
        files = {
            "archives.txt": "A.bsa\nB.BSA\nG.bsa\n",
            "mods/Low/a.BSA": "l",
            "mods/High/B.bsa": "h",
            "overwrite/A.bsa": "o",
            "game/g.BSA": "g",
            "mods/High/Unused.bsa": "inactive archive",
        }
        with TempTree(files) as root:
            vfs = DirVfs(root, ["Low", "High"])
            self.assertEqual(vfs.archive_names(), ("A.bsa", "B.BSA", "G.bsa"))
            self.assertEqual([c.origin for c in vfs.archive_files()], [OVERWRITE, "High", GAME])
            self.assertEqual(
                [[c.origin for c in group] for group in vfs.archive_copies()],
                [[OVERWRITE, "Low"], ["High"], [GAME]],
            )
            self.assertEqual(DirVfs(root, archives=()).archive_files(), [])
            self.assertEqual(DirVfs(root, archives=()).archive_copies(), [])
            with self.assertRaisesRegex(ValueError, "missing archives"):
                DirVfs(root, archives=("A.bsa", "missing.bsa")).archive_files()
            with self.assertRaisesRegex(ValueError, "missing archives"):
                DirVfs(root, archives=("A.bsa", "missing.bsa")).archive_copies()
            with self.assertRaisesRegex(ValueError, "duplicate"):
                DirVfs(root, archives=("A.bsa", "a.BSA")).archive_files()
            with self.assertRaisesRegex(ValueError, "duplicate"):
                DirVfs(root, archives=("A.bsa", "a.BSA")).archive_copies()
            with self.assertRaises(ValueError):
                DirVfs(root, archives=("../A.bsa",)).archive_files()
            with self.assertRaises(ValueError):
                DirVfs(root, archives=("../A.bsa",)).archive_copies()

    def test_archive_copies_searches_lower_layers_for_ambiguity(self):
        with TempTree({"mods/Low/A.bsa": "", "overwrite/a.BSA": ""}) as root:
            vfs = DirVfs(root, archives=("A.bsa",))
            real_scandir = os.scandir

            def scan(folder):
                if os.path.basename(folder).casefold() == "low":
                    return nullcontext(
                        [
                            SimpleNamespace(name=name, path=os.path.join(folder, name))
                            for name in ("A.bsa", "a.BSA")
                        ]
                    )
                return real_scandir(folder)

            with patch("keybind_manager.vfs.os.scandir", side_effect=scan):
                self.assertEqual([c.origin for c in vfs.archive_files()], [OVERWRITE])
                with self.assertRaisesRegex(ValueError, "Ambiguous active BSA"):
                    vfs.archive_copies()

    def test_archive_copies_rejects_invalid_lower_source_type(self):
        files = {"mods/Low/A.bsa/child": "", "overwrite/a.BSA": ""}
        with TempTree(files) as root:
            vfs = DirVfs(root, archives=("A.bsa",))
            self.assertEqual([c.origin for c in vfs.archive_files()], [OVERWRITE])
            with self.assertRaisesRegex(ValueError, "unexpected file type"):
                vfs.archive_copies()

    def test_archive_copies_rejects_lower_escaping_link(self):
        files = {"mods/Low/other.txt": "", "overwrite/a.BSA": "", "outside.bsa": ""}
        with TempTree(files) as root:
            link = os.path.join(root, "mods", "Low", "A.bsa")
            try:
                os.symlink(os.path.join(root, "outside.bsa"), link)
            except OSError as exc:
                self.skipTest(f"Symbolic links unavailable: {exc.strerror}")
            vfs = DirVfs(root, archives=("A.bsa",))
            self.assertEqual([c.origin for c in vfs.archive_files()], [OVERWRITE])
            with self.assertRaisesRegex(ValueError, "outside its layer"):
                vfs.archive_copies()

    def test_archive_copies_are_bounded_and_lookup_visits_each_root_once(self):
        files = {"mods/Low/A.bsa": "", "mods/High/A.bsa": "", "mods/High/B.bsa": ""}
        with TempTree(files) as root:
            vfs = DirVfs(root, ["Low", "High"], archives=("A.bsa", "B.bsa"))
            with patch("keybind_manager.vfs.os.scandir", wraps=os.scandir) as scan:
                self.assertEqual(
                    [[c.origin for c in group] for group in vfs.archive_copies()],
                    [["High", "Low"], ["High"]],
                )
            self.assertEqual(scan.call_count, 2)
            with patch("keybind_manager.vfs.MAX_ARCHIVE_COPIES", 2):
                with self.assertRaisesRegex(ValueError, "copy count exceeds limit"):
                    vfs.archive_copies()

    def test_archive_presence_without_manifest_does_not_establish_scope(self):
        with TempTree({"game/A.bsa": ""}) as root:
            self.assertEqual(DirVfs(root).archive_files(), [])


class _Dir:
    def __init__(self, path):
        self.path = path

    def absolutePath(self):
        return self.path


class _Game:
    def __init__(self, root):
        self.root = root

    def gameDirectory(self):
        return _Dir(os.path.join(self.root, "game"))

    def documentsDirectory(self):
        return _Dir(os.path.join(self.root, "docs"))

    def dataDirectory(self):
        return _Dir(os.path.join(self.root, "game"))


class _Mod:
    def __init__(self, path):
        self.path = path

    def absolutePath(self):
        return self.path


class _ModList:
    def __init__(self, root, mods):
        self.root, self.mods = root, mods  # name -> active, lowest priority first

    def allModsByProfilePriority(self):
        return list(self.mods)

    def state(self, name):
        return 0x3 if self.mods[name] else 0x1

    def getMod(self, name):
        return _Mod(os.path.join(self.root, "mods", name))

    def displayName(self, name):
        return name


class _Organizer:
    def __init__(self, root, mods):
        self.root, self._mods = root, _ModList(root, mods)

    def managedGame(self):
        return _Game(self.root)

    def modList(self):
        return self._mods

    def overwritePath(self):
        return os.path.join(self.root, "overwrite")

    def modsPath(self):
        return os.path.join(self.root, "mods")

    def profile(self):
        return _Dir(os.path.join(self.root, "profile"))


class TestOrganizerVfsOutsideData(unittest.TestCase):
    def test_save_sources_use_active_roots_and_manifest(self):
        files = {
            "game/Vanilla.bsa": "",
            "game/keys.json": "",
            "mods/Off/Hidden.bsa": "",
            "mods/Off/keys.json": "",
            "mods/Low/Active.bsa": "",
            "mods/Low/keys.json": "",
            "mods/High/active.BSA": "",
            "mods/High/Keys.json": "",
            "overwrite/keys.json": "",
            "profile/archives.txt": "Vanilla.bsa\nActive.bsa\n",
        }
        with TempTree(files) as root:
            vfs = OrganizerVfs(_Organizer(root, {"Off": False, "Low": True, "High": True}))
            self.assertEqual(
                [c.origin for c in vfs.data_file("keys.json")], [OVERWRITE, "High", "Low", GAME]
            )
            self.assertEqual([c.origin for c in vfs.archive_files()], [GAME, "High"])
            self.assertEqual(
                [[c.origin for c in group] for group in vfs.archive_copies()],
                [[GAME], ["High", "Low"]],
            )
            with open(
                os.path.join(root, "profile", "archives.txt"), "a", encoding="utf-8"
            ) as stream:
                stream.write("Hidden.bsa\n")
            with self.assertRaisesRegex(ValueError, "missing archives"):
                vfs.archive_files()

    def test_foreign_mod_is_not_a_second_game_data_root(self):
        with TempTree({"game/Vanilla.bsa": "", "profile/archives.txt": "Vanilla.bsa\n"}) as root:
            org = _Organizer(root, {"Unmanaged: Vanilla": True})

            class Foreign(_Mod):
                def isForeign(self):
                    return True

            foreign = Foreign(os.path.join(root, "game"))
            with patch.object(org._mods, "getMod", return_value=foreign):
                vfs = OrganizerVfs(org)
                self.assertEqual([layer.origin for layer in vfs.data_layers()], [GAME])
                self.assertEqual([copy.origin for copy in vfs.archive_files()], [GAME])

    def test_only_active_profile_or_shared_saves_are_listed(self):
        from keybind_manager.vfs import profile_saves

        with TempTree(
            {"profile/saves/A.ess": "", "profile/saves/A.skse": "", "shared/B.ESS": ""}
        ) as root:

            class Organizer:
                local = True

                def profile(self):
                    return self

                def name(self):
                    return "NAC"

                def localSavesEnabled(self):
                    return self.local

                def absolutePath(self):
                    return os.path.join(root, "profile")

                def managedGame(self):
                    return self

                def savesDirectory(self):
                    return _Dir(os.path.join(root, "shared"))

            org = Organizer()
            self.assertEqual(
                profile_saves(org, "NAC"), [os.path.join(root, "profile", "saves", "A.ess")]
            )
            with patch("keybind_manager.vfs.os.scandir") as scandir:
                survivor = SimpleNamespace(
                    name="A.ess",
                    path="A.ess",
                    is_file=lambda: True,
                    stat=lambda: SimpleNamespace(st_mtime_ns=1),
                )

                def disappeared():
                    raise FileNotFoundError("deleted during enumeration")

                removed = SimpleNamespace(
                    name="B.ess", path="B.ess", is_file=lambda: True, stat=disappeared
                )
                scandir.return_value.__iter__.return_value = iter((removed, survivor))
                self.assertEqual(profile_saves(org, "NAC"), ["A.ess"])
            org.local = False
            self.assertEqual(profile_saves(org, "NAC"), [os.path.join(root, "shared", "B.ESS")])
            with self.assertRaises(ValueError):
                profile_saves(org, "Another")

    def test_custom_controlmap_prefers_documents(self):
        files = {"game/ControlMap_Custom.txt": "", "docs/ControlMap_Custom.txt": ""}
        with TempTree(files) as root:
            vfs = OrganizerVfs(_Organizer(root, {}))
            self.assertEqual(
                vfs.custom_controlmap(), os.path.join(root, "docs", "ControlMap_Custom.txt")
            )
            os.remove(os.path.join(root, "docs", "ControlMap_Custom.txt"))
            self.assertEqual(
                vfs.custom_controlmap(), os.path.join(root, "game", "ControlMap_Custom.txt")
            )

    def test_root_files_active_mods_only(self):
        files = {
            "game/ReShade.ini": "",
            "mods/Off/Root/ReShade.ini": "",
            "mods/On/Root/reshade.ini": "",
        }
        with TempTree(files) as root:
            vfs = OrganizerVfs(_Organizer(root, {"On": True, "Off": False}))
            self.assertEqual([c.origin for c in vfs.root_files("ReShade.ini")], ["On", GAME_ROOT])


if __name__ == "__main__":
    unittest.main()
