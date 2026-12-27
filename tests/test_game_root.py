"""ENB (enblocal.ini) and ReShade (ReShade.ini) readers, from the game folder
or a Root Builder Root/ folder."""

import unittest

from keybind_manager.keycodes import chord_label
from keybind_manager.model import GLOBAL, BindStatus, SetIn
from keybind_manager.parsers.enb import EnbParser
from keybind_manager.parsers.game_root import action_name
from keybind_manager.parsers.reshade import ReShadeParser
from keybind_manager.vfs import DirVfs

from .helpers import TempTree

ENB = (
    "[PROXY]\nEnableProxyLibrary=false\n\n[INPUT]\n//shift\nKeyCombination=16\n"
    "//f12\nKeyUseEffect=123\n//home\nKeyFPSLimit=36\n//num *\nKeyShowFPS=106\n"
    "//print screen\nKeyScreenshot=44\n//enter\nKeyEditor=13\nKeyFreeVRAM=0\n"
)
RESHADE = (
    "[GENERAL]\nEffectSearchPaths=.\\reshade-shaders\\Shaders\n\n[INPUT]\n"
    "ForceShortcutModifiers=1\nKeyEffects=114,0,1,0\nKeyNextPreset=0,0,0,0\n"
    "KeyOverlay=36,0,0,0\nKeyScreenshot=44,1,0,1\n"
)


def keys(result):
    return {
        b.action: chord_label(b.chord.code, b.chord.modifiers) if b.chord else b.status
        for b in result.binds
    }


class TestEnb(unittest.TestCase):
    def test_combination_applies_to_documented_keys_only(self):
        with TempTree({"gameroot/enblocal.ini": ENB}) as root:
            r = EnbParser().parse(DirVfs(root))
        self.assertEqual(r.warnings, [])
        self.assertEqual(
            keys(r),
            {
                "Use Effect": "LShift + F12",
                "FPS Limit": "LShift + Home",
                "Show FPS": "Num *",
                "Screenshot": "Print Screen",
                "Editor": "LShift + Enter",
                "Free VRAM": BindStatus.UNBOUND,
            },
        )
        b = r.binds[0]
        self.assertEqual((b.mod, b.context, b.context_known), ("ENB", GLOBAL, True))
        self.assertEqual((b.source.set_in, b.source.line), (SetIn.GAME_ROOT, 8))

    def test_root_builder_copy_wins(self):
        files = {
            "gameroot/enblocal.ini": ENB,
            "mods/My ENB/Root/enblocal.ini": ENB.replace("KeyShowFPS=106", "KeyShowFPS=0"),
        }
        with TempTree(files) as root:
            r = EnbParser().parse(DirVfs(root))
        show = next(b for b in r.binds if b.action == "Show FPS")
        self.assertEqual(show.status, BindStatus.UNBOUND)
        self.assertEqual((show.source.origin, show.source.set_in), ("My ENB", SetIn.MOD_FILE))
        self.assertEqual([layer.origin for layer in show.layers], ["Game root"])

    def test_combination_default_zero_and_bad(self):
        def parse(text):
            with TempTree({"gameroot/enblocal.ini": "[INPUT]\n" + text}) as root:
                return EnbParser().parse(DirVfs(root))

        self.assertEqual(keys(parse("KeyEditor=13\n")), {"Editor": "LShift + Enter"})
        self.assertEqual(keys(parse("KeyCombination=0\nKeyEditor=13\n")), {"Editor": "Enter"})
        r = parse("KeyCombination=banana\nKeyEditor=13\nKeyShowFPS=106\n")
        self.assertEqual(keys(r), {"Show FPS": "Num *"})
        self.assertIn("KeyCombination", r.warnings[0])

    def test_owner_is_the_mod_that_ships_the_file(self):
        files = {
            "mods/Low/Root/enblocal.ini": ENB,
            "mods/Patch/Root/enblocal.ini": ENB.replace("KeyShowFPS=106", "KeyShowFPS=0"),
        }
        with TempTree(files) as root:
            r = EnbParser().parse(DirVfs(root, ["Low", "Patch"]))
        show = next(b for b in r.binds if b.action == "Show FPS")
        self.assertEqual((show.mod, show.source.origin), ("Low", "Patch"))

    def test_absent_file_is_silent(self):
        with TempTree({"mods/A/x.txt": ""}) as root:
            r = EnbParser().parse(DirVfs(root))
        self.assertEqual((r.binds, r.warnings), ([], []))

    def test_unknown_code_warns(self):
        with TempTree({"gameroot/enblocal.ini": "[INPUT]\nKeyEditor=255\n"}) as root:
            r = EnbParser().parse(DirVfs(root))
        self.assertEqual(r.binds, [])
        self.assertIn("KeyEditor", r.warnings[0])


class TestReShade(unittest.TestCase):
    def test_tuples(self):
        with TempTree({"gameroot/ReShade.ini": RESHADE}) as root:
            r = ReShadeParser().parse(DirVfs(root))
        self.assertEqual(r.warnings, [])
        self.assertEqual(
            keys(r),
            {
                "Effects": "LShift + F3",
                "Next Preset": BindStatus.UNBOUND,
                "Overlay": "Home",
                "Screenshot": "LCtrl + LAlt + Print Screen",
            },
        )
        self.assertTrue(all(b.context == GLOBAL for b in r.binds))

    def test_file_name_case_and_overwrite_root(self):
        files = {
            "gameroot/reshade.ini": RESHADE,
            "overwrite/Root/RESHADE.INI": "[INPUT]\nKeyOverlay=113,0,0,0\n",
        }
        with TempTree(files) as root:
            r = ReShadeParser().parse(DirVfs(root))
        self.assertEqual(keys(r), {"Overlay": "F2"})
        self.assertEqual(r.binds[0].source.set_in, SetIn.OVERWRITE)

    def test_bad_value_warns(self):
        with TempTree({"gameroot/ReShade.ini": "[INPUT]\nKeyOverlay=home\n"}) as root:
            r = ReShadeParser().parse(DirVfs(root))
        self.assertIn("KeyOverlay", r.warnings[0])


class TestActionName(unittest.TestCase):
    def test_names(self):
        self.assertEqual(action_name("KeyShowFPS"), "Show FPS")
        self.assertEqual(action_name("KeyFPSLimit"), "FPS Limit")
        self.assertEqual(action_name("KeyNextPreset"), "Next Preset")


if __name__ == "__main__":
    unittest.main()
