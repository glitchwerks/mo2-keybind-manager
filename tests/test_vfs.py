import os
import unittest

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


class TestOrganizerVfsOutsideData(unittest.TestCase):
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
