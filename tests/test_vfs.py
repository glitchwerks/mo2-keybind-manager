import os
import unittest

from keybind_manager.model import SetIn
from keybind_manager.vfs import GAME, OVERWRITE, DirVfs, resolve, set_in_for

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
            vfs = DirVfs(root, priority=["B", "A"])     # A wins
            copies = vfs.origins("MCM/Config/ModA/config.json")
            self.assertEqual([c.origin for c in copies], ["A", "B"])
            vfs = DirVfs(root, priority=["A", "B"])     # B wins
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
            self.assertEqual(set_in_for(vfs, "MCM/Config/ModB/settings.ini", cfg), SetIn.MOD_DEFAULT)
            real = os.path.join(root, "mods", "A", "x.txt")
            self.assertEqual(set_in_for(vfs, "x.txt", real), SetIn.MOD_FILE)


if __name__ == "__main__":
    unittest.main()
