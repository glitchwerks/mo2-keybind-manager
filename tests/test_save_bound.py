import unittest

from keybind_manager.parsers.save_bound import PARSER
from keybind_manager.vfs import DirVfs

from .helpers import TempTree


class TestSaveBound(unittest.TestCase):
    def test_plain_skyui_mcm_listed(self):
        files = {
            "mods/Plain/Scripts/Plain_MCM.pex": b"\xfa\x57\xde\xc0\x00SKI_ConfigBase\x00",
            "mods/Helper Mod/Scripts/Helper_MCM.pex": b"\x00SKI_ConfigBase\x00",
            "mods/Helper Mod/MCM/Config/Helper/config.json": "{}",
            "mods/SkyUI/Scripts/SKI_ConfigBase.pex": b"\x00SKI_ConfigBase\x00",
            "mods/Other/Scripts/Other.pex": b"\x00Quest\x00",
        }
        with TempTree(files) as root:
            r = PARSER.parse(DirVfs(root))
        self.assertEqual([c.mod for c in r.cant_read], ["Plain"])


if __name__ == "__main__":
    unittest.main()
