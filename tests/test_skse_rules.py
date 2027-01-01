"""SKSE plugin rules: one fixture per rule, shaped like the real config file."""

import json
import os
import unittest

from keybind_manager.keycodes import chord_label
from keybind_manager.model import GAMEPLAY, GLOBAL, BindStatus, SetIn
from keybind_manager.parsers.skse_rules import RULES, SkseRulesParser
from keybind_manager.vfs import DirVfs

from .helpers import TempTree

P = "SKSE/Plugins"

UPSCALER_INI = (
    "[Frame Generation]\nmEnable = true\n\n"
    "[Hotkeys]\nmScreenshot = CTRL+F12\nmFGStageCapture = CTRL+SHIFT+F11\n\n\n"
    "#Toggle FrameWarp.\nmTogglePDFrameWarp = NumpadAdd\n\n"
    "#Toggle frame generation.\nmToggleFrameGen = NumpadMultiply\n\n"
    "#Toggle DLSS NR.\nmToggleDLSSNR = NumpadSubtract\n\n"
    "# Key names, not key codes. Example: CTRL+F1, ALT+Numpad0, CTRL+SHIFT+End.\n"
    "# Empty value or None disables a shortcut.\n"
    "mToggleMenu = End\n\n"
    "[Menu]\nmFontSize = 24\n"
)
UPSCALER = f"mods/Skyrim Upscaler/{P}/SkyrimUpscaler.ini"
SKYRIMNET_DLL = f"{P}/SkyrimNet.dll"
SKYRIMNET_CONFIG = f"{P}/SkyrimNet/config/Hotkey.yaml"

# (mod folder, file, content, {action: expected key label or status})
CASES = [
    (
        "SSE Display Tweaks",
        "SSEDisplayTweaks.ini",
        "[Miscellaneous]\nX = 1\n\n[OSD]\nEnable = true\n#  ComboKey=1 and ToggleKey=0xD2 is Left Shift + Insert\n"
        "ComboKey = 1\nToggleKey = 0xD2\n",
        {"Toggle on-screen display": "LShift + Insert"},
    ),
    (
        "Immersive Equipment Displays",
        "ImmersiveEquipmentDisplays.ini",
        "[General]\nLogLevel=debug\nTogglePlayerDisplayKeys=\n\n[GUI]\nEnabled=true\nToggleKeys=0x2A+0x2F\n",
        {"Open UI": "LShift + V", "Toggle player displays": BindStatus.UNBOUND},
    ),
    (
        "Simple Dual Sheath",
        "SimpleDualSheath.ini",
        "[General]\nA=1\n\n[ShieldOnBack]\n# For example, Left Shift+V would be: ToggleKeys=0x2A+0x2F\nToggleKeys=0x2F\n",
        {"Toggle shield on back": "V"},
    ),
    (
        "TK Dodge RE",
        "TK Dodge RE.ini",
        "[Main]\n;EnableDebugLog = false\n\nDodgeHotkey = 16\n;Map the Hotkey that perform dodge\n",
        {"Dodge": "Q"},
    ),
    (
        "Dual Wield Parrying",
        "DualWieldParryingSKSE.ini",
        "[DualWieldParrying]\nParryKey = 48\nParryKey2 = 1000000\nModifier = 1000000\nModifier2 = 1000000\n",
        {"Parry": "B", "Parry (second key)": BindStatus.UNBOUND},
    ),
    (
        "Console Plus Plus",
        "po3_ConsolePlusPlus.ini",
        "[Settings]\nbCopyPaste = true\n\n[CopyPaste]\n;Default: Left Ctrl\niPrimaryKey = 29\n"
        ";Default: V\niSecondaryKey = 47\niPasteType = 0\n",
        {"Paste into console": "LCtrl + V"},
    ),
    (
        "Open Animation Replacer",
        "OpenAnimationReplacer.ini",
        "[UI]\nbEnableUI = true\nuToggleUIKey = 24\nuToggleUIKeyCtrl = 0\nuToggleUIKeyShift = 1\n"
        "uToggleUIKeyAlt = 0\n",
        {"Toggle UI": "LShift + O"},
    ),
    (
        "SKSE Menu Framework",
        "SKSEMenuFramework.ini",
        "[General]\n\n; Menu toggle key for keyboard\nToggleKey = F10\n\nToggleMode = SINGLEPRESS\n"
        "ToggleKeyGamePad = A\n",
        {"Toggle menu": "F10", "Toggle menu (gamepad)": "A"},
    ),
    (
        "Compare Equipment NG",
        "CompareEquipmentNG.ini",
        "[Controls]\n#Default 47 (V key)\nCompare Key = 47\nController Compare Key = 268\n",
        {"Compare": "V", "Compare (gamepad)": "DPad Left"},
    ),
    (
        "Unsearched Corpse Indicator",
        "UnsearchedCorpsesIndicator.ini",
        "; Unsearched Corpse Indicator Settings\nfDelay = 0\n; Set to 0 to disable the hotkey\niToggleKey = 38\n",
        {"Toggle corpse icons": "L"},
    ),
    (
        "Player Rotation in ShowRaceMenu",
        "PlayerRotation.ini",
        "[Main]\nKeyCode=257\nSensitivity=0.5\n",
        {"Rotate player": "Right Mouse"},
    ),
    (
        "STB Widgets",
        "STB_Widgets.ini",
        "﻿[Keys]\nHideWidgets = 87\n\n[Main]\nfPosResistWidgetX = -78.9\n",
        {"Hide widgets": "F11"},
    ),
    (
        "Native Mesh Light Flicker Fix",
        "NativeMeshLightFlickerFix.ini",
        " ;Native Mesh Light Flicker Fix\n[UI]\nEnableStatusOverlay=1\n\n; Examples: F2, F8, Insert, Delete, A, 0, None\n"
        "StatusOverlayHotkey=None\n",
        {"Status overlay": BindStatus.UNBOUND},
    ),
    (
        "Theo's Render Pipeline",
        "TheosRenderPipeline.ini",
        "[Hotkeys]\n\n; Win32 virtual key (0x79 is F10) or a key name\nToggleOverlay = 0x23\n",
        {"Toggle overlay": "End"},
    ),
    (
        "Sleep in Bed",
        "SleepInBedSKSE.ini",
        "[Input]\n; -1 = the game's Wait binding.\niSleepKey=-1\n",
        {"Open sleep menu in bed (uses Wait)": BindStatus.SAME_AS_GAME},
    ),
    (
        "Extended Hotkey System",
        "ExtendedHotkeySystem.ini",
        "\ufeff[GENERAL]\n\n# Default value is 29, which is the left control key.\niModifierKey = 29\n\n\n"
        "[WHITELIST]\nbEnableWhitelist = false\nsWhitelist = 2,3,4,5,6,7,8,9,10,11\n",
        {"Hold to assign a hotkey": "LCtrl"},
    ),
    (
        "Sky Parkour",
        "SkyParkourNG.ini",
        "\ufeff[ESP]\nsEspName = SkyParkour.esp\n\n\n[MCM]\nbEnableMod = true\nbUsePresetKey = true\n"
        "iPresetKeyIndex = 0\niCustomKeybind = 0\nfInputDelay = 0.0\n",
        {"Parkour (uses Jump)": BindStatus.SAME_AS_GAME},
    ),
    (
        "SmoothCam",
        "SmoothCam.json",
        json.dumps(
            {
                "applyZOffsetKey": -1,
                "modToggleKey": 184,
                "nextPresetKey": -1,
                "shoulderSwapKey": 47,
                "toggleUserDefinedOffsetGroupKey": -1,
            },
            indent=4,
        ),
        {
            "Toggle SmoothCam": "RAlt",
            "Swap shoulder": "V",
            "Next preset": BindStatus.UNBOUND,
            "Apply Z offset": BindStatus.UNBOUND,
            "Toggle user offset group": BindStatus.UNBOUND,
        },
    ),
    (
        "Skyrim Upscaler",
        "SkyrimUpscaler.ini",
        UPSCALER_INI,
        {
            "Screenshot": chord_label(0x58, {0x1D}),
            "Frame generation stage capture": chord_label(0x57, {0x1D, 0x2A}),
            "Toggle FrameWarp": chord_label(0x4E, set()),
            "Toggle frame generation": chord_label(0x37, set()),
            "Toggle DLSS NR": chord_label(0x4A, set()),
            "Toggle menu": chord_label(0xCF, set()),
        },
    ),
    (
        "SkyrimNet",
        "SkyrimNet/config/Hotkey.yaml",
        "toggleGlobalAI: -1\n"
        "toggleGameMaster: -1\n"
        "recordSpeech: 65\n"
        "textInput: 1\n"
        "voiceThought: -1\n"
        "voiceDialogueTransform: -1\n"
        "toggleContinuousMode: -1\n"
        "toggleWorldEventReactions: -1\n"
        "voiceDirectInput: -1\n"
        "continueNarration: -1\n"
        "wheelMenu: 66\n"
        "toggleWhisperMode: -1\n"
        "toggleOpenMic: -1\n"
        "captureCrosshair: -1\n"
        "generateDiaryBio: -1\n"
        "interruptDialogue: -1\n"
        "toggleDashboard: -1\n"
        "dialogueChoice: -1\n"
        "openLabelPanel: -1\n",
        {
            "Toggle Global AI": BindStatus.UNBOUND,
            "Toggle GameMaster": BindStatus.UNBOUND,
            "Voice Recording": "A",
            "Text Input": "Left Mouse",
            "Voice Thought": BindStatus.UNBOUND,
            "Voice Dialogue Transform": BindStatus.UNBOUND,
            "Toggle Continuous Mode": BindStatus.UNBOUND,
            "Toggle World Events": BindStatus.UNBOUND,
            "Voice Direct Input": BindStatus.UNBOUND,
            "Continue Narration": BindStatus.UNBOUND,
            "Wheel Menu": "B",
            "Toggle Whisper Mode": BindStatus.UNBOUND,
            "Toggle Open Mic": BindStatus.UNBOUND,
            "Capture Target (Hold: Player)": BindStatus.UNBOUND,
            "Generate Diary & Bio": BindStatus.UNBOUND,
            "Interrupt Dialogue": BindStatus.UNBOUND,
            "Open Dashboard": BindStatus.UNBOUND,
            "Dialogue Choice": BindStatus.UNBOUND,
            "Open Label Panel": BindStatus.UNBOUND,
        },
    ),
]


def outcome(b):
    if b.chord:
        return chord_label(b.chord.code, b.chord.modifiers)
    return b.status


class TestEveryRule(unittest.TestCase):
    def test_every_rule_has_a_case(self):
        with open(RULES, encoding="utf-8") as f:
            names = {p["name"] for p in json.load(f)["plugins"]}
        self.assertEqual(names, {c[0] for c in CASES})

    def test_cases(self):
        files = {f"mods/{mod}/{P}/{name}": text for mod, name, text, _ in CASES}
        files[f"mods/SkyrimNet/{SKYRIMNET_DLL}"] = ""
        with TempTree(files) as root:
            r = SkseRulesParser().parse(DirVfs(root))
        self.assertEqual(r.warnings, [])
        got = {(b.mod, b.action): outcome(b) for b in r.binds}
        want = {(mod, a): v for mod, _, _, exp in CASES for a, v in exp.items()}
        self.assertEqual(got, want)


class TestBehaviour(unittest.TestCase):
    def parse(self, files, priority=None):
        with TempTree(files) as root:
            return SkseRulesParser().parse(DirVfs(root, priority)), root

    def test_skyrimnet_overwrite_only_owner_and_source_location(self):
        r, _ = self.parse(
            {
                f"mods/Native Owner/{SKYRIMNET_DLL}": "",
                f"overwrite/{SKYRIMNET_CONFIG}": "# Native keys\nrecordSpeech:  65 # A\n",
            }
        )
        self.assertEqual(r.warnings, [])
        (b,) = r.binds
        self.assertEqual((b.mod, outcome(b)), ("Native Owner", "A"))
        self.assertEqual((b.source.set_in, b.source.origin), (SetIn.OVERWRITE, "Overwrite"))
        self.assertEqual((b.source.setting, b.source.raw_value), ("recordSpeech", "65"))
        self.assertEqual((b.source.line, b.source.column), (2, 16))

    def test_skyrimnet_stale_config_without_dll_is_ignored(self):
        r, _ = self.parse({f"overwrite/{SKYRIMNET_CONFIG}": "recordSpeech: 65\n"})
        self.assertEqual(r.binds, [])
        self.assertEqual(r.warnings, [])

    def test_skyrimnet_winner_clear_preserves_lower_source(self):
        r, _ = self.parse(
            {
                f"mods/SkyrimNet/{SKYRIMNET_DLL}": "",
                f"mods/SkyrimNet/{SKYRIMNET_CONFIG}": "recordSpeech: 65\nwheelMenu: 66\n",
                f"overwrite/{SKYRIMNET_CONFIG}": "recordSpeech: -1\n",
            }
        )
        self.assertEqual(r.warnings, [])
        (b,) = r.binds
        self.assertEqual(b.status, BindStatus.UNBOUND)
        self.assertEqual(b.source.origin, "Overwrite")
        self.assertEqual([layer.raw_value for layer in b.layers], ["65"])

    def test_skyrimnet_malformed_yaml_winner_shadows_lower_copy(self):
        for bad in (
            "recordSpeech: [65]\n",
            "  recordSpeech: 65\n",
            "recordSpeech: 65\nrecordSpeech: 66\n",
        ):
            with self.subTest(bad=bad):
                r, _ = self.parse(
                    {
                        f"mods/SkyrimNet/{SKYRIMNET_DLL}": "",
                        f"mods/SkyrimNet/{SKYRIMNET_CONFIG}": "recordSpeech: 65\n",
                        f"overwrite/{SKYRIMNET_CONFIG}": bad,
                    }
                )
                self.assertEqual(r.binds, [])
                self.assertEqual(len(r.warnings), 1)
                self.assertIn("YAML", r.warnings[0])

    def test_skyrimnet_unmapped_vk_warns_and_case_is_exact(self):
        r, _ = self.parse(
            {
                f"mods/SkyrimNet/{SKYRIMNET_DLL}": "",
                f"overwrite/{SKYRIMNET_CONFIG}": "recordSpeech: 300\nWheelMenu: 65\ntextInput: 2\n",
            }
        )
        self.assertEqual([outcome(b) for b in r.binds], ["Right Mouse"])
        self.assertEqual(len(r.warnings), 1)
        self.assertIn("recordSpeech", r.warnings[0])

    def test_skyrimnet_conditional_native_action_does_not_count(self):
        r, _ = self.parse(
            {
                f"mods/SkyrimNet/{SKYRIMNET_DLL}": "",
                f"overwrite/{SKYRIMNET_CONFIG}": "openLabelPanel: 65\n",
            }
        )
        (b,) = r.binds
        self.assertEqual(outcome(b), "A")
        self.assertEqual(b.status, BindStatus.UNCONFIRMED)
        self.assertFalse(b.counts)
        self.assertTrue(b.behavior_note)

    def test_line_column_and_set_in(self):
        r, _ = self.parse({f"mods/TK Dodge RE/{P}/TK Dodge RE.ini": "[Main]\n\nDodgeHotkey = 16\n"})
        b = r.binds[0]
        self.assertEqual((b.source.line, b.source.column, b.source.raw_value), (3, 15, "16"))
        self.assertEqual(b.source.set_in, SetIn.MOD_FILE)
        self.assertEqual((b.context, b.context_known), (GAMEPLAY, False))

    def test_overwrite_wins_owner_stays(self):
        r, _ = self.parse(
            {
                f"mods/TK Dodge RE/{P}/TK Dodge RE.ini": "[Main]\nDodgeHotkey = 16\n",
                f"mods/Controller Setup/{P}/TK Dodge RE.ini": "[Main]\nDodgeHotkey = -1\n",
                f"overwrite/{P}/TK Dodge RE.ini": "[Main]\nDodgeHotkey = 42\n",
            },
            ["TK Dodge RE", "Controller Setup"],
        )
        b = r.binds[0]
        self.assertEqual(b.mod, "TK Dodge RE")
        self.assertEqual(outcome(b), "LShift")
        self.assertEqual(b.source.set_in, SetIn.OVERWRITE)
        self.assertEqual([layer.origin for layer in b.layers], ["Controller Setup", "TK Dodge RE"])

    def test_gamepad_name_is_a_gamepad_button(self):
        r, _ = self.parse(
            {
                f"mods/SMF/{P}/SKSEMenuFramework.ini": "[General]\nToggleKey = A\nToggleKeyGamePad = A\n"
            }
        )
        self.assertEqual(
            {b.action: b.chord.code for b in r.binds},
            {"Toggle menu": 0x1E, "Toggle menu (gamepad)": 276},
        )

    def test_known_context(self):
        r, _ = self.parse(
            {
                f"mods/C/{P}/po3_ConsolePlusPlus.ini": "[CopyPaste]\niPrimaryKey = 29\niSecondaryKey = 47\n"
            }
        )
        self.assertEqual((r.binds[0].context, r.binds[0].context_known), ("Console", True))

    def test_disabled_by_switches_to_the_custom_key(self):
        r, _ = self.parse(
            {
                f"mods/SP/{P}/SkyParkourNG.ini": "[MCM]\nbUsePresetKey = false\niPresetKeyIndex = 1\niCustomKeybind = 46\n"
            }
        )
        self.assertEqual([(b.action, outcome(b)) for b in r.binds], [("Parkour", "C")])
        r, _ = self.parse(
            {
                f"mods/SP/{P}/SkyParkourNG.ini": "[MCM]\nbUsePresetKey = true\niPresetKeyIndex = 2\niCustomKeybind = 46\n"
            }
        )
        self.assertEqual(
            [(b.action, outcome(b)) for b in r.binds],
            [("Parkour (uses Activate)", BindStatus.SAME_AS_GAME)],
        )

    def test_modifier_without_key_is_unpaired(self):
        r, _ = self.parse(
            {
                f"mods/DWP/{P}/DualWieldParryingSKSE.ini": "[DualWieldParrying]\nParryKey = 1000000\nModifier = 157\n"
            }
        )
        b = r.binds[0]
        self.assertIsNone(b.chord)
        self.assertEqual(b.unpaired_modifier, 157)
        self.assertEqual(b.source.setting, "DualWieldParrying:Modifier")

    def test_later_file_overrides_per_setting(self):
        r, _ = self.parse(
            {
                f"mods/TRP/{P}/TheosRenderPipeline.ini": "[Hotkeys]\nToggleOverlay = 0x23\n",
                f"mods/TRP/{P}/TheosRenderPipeline.User.ini": "[Hotkeys]\nToggleOverlay = F9\n",
            }
        )
        b = r.binds[0]
        self.assertEqual(outcome(b), "F9")
        self.assertTrue(b.source.vfs_path.endswith("User.ini"))
        self.assertEqual([layer.raw_value for layer in b.layers], ["0x23"])

    def test_missing_setting_is_skipped_and_bad_value_warns(self):
        r, _ = self.parse(
            {
                f"mods/A/{P}/TK Dodge RE.ini": "[Main]\nStepDodge = true\n",
                f"mods/B/{P}/STB_Widgets.ini": "[Keys]\nHideWidgets = banana\n",
            }
        )
        self.assertEqual(r.binds, [])
        self.assertEqual(len(r.warnings), 1)
        self.assertIn("HideWidgets", r.warnings[0])

    def test_bad_json_warns(self):
        r, _ = self.parse({f"mods/S/{P}/SmoothCam.json": "{ nope"})
        self.assertEqual(r.binds, [])
        self.assertIn("not valid JSON", r.warnings[0])

    def test_bad_winning_json_still_shadows_lower_copies(self):
        r, _ = self.parse(
            {
                f"mods/Low/{P}/SmoothCam.json": '{"modToggleKey": 47}',
                f"mods/High/{P}/SmoothCam.json": "{ nope",
            },
            ["Low", "High"],
        )
        self.assertEqual(r.binds, [])
        self.assertIn("High", r.warnings[0])

    def test_same_as_game_control_is_listed_not_counted(self):
        r, _ = self.parse({f"mods/S/{P}/SleepInBedSKSE.ini": "[Input]\niSleepKey=-1\n"})
        b = r.binds[0]
        self.assertEqual(
            (b.action, b.status), ("Open sleep menu in bed (uses Wait)", BindStatus.SAME_AS_GAME)
        )
        self.assertFalse(b.counts)
        from keybind_manager.model import ScanResult
        from keybind_manager.scanner import summary

        self.assertEqual(summary(ScanResult([b], [], {})).unbound, 0)
        r, _ = self.parse({f"mods/S/{P}/SleepInBedSKSE.ini": "[Input]\niSleepKey=-2\n"})
        self.assertEqual(r.binds[0].status, BindStatus.UNBOUND)

    def test_unreadable_winner_still_shadows_lower_copies(self):
        from unittest import mock

        from keybind_manager.parsers import skse_rules

        real = skse_rules.read_text

        def read(path):
            if "High" in path:
                raise PermissionError(13, "Permission denied", path)
            return real(path)

        with mock.patch.object(skse_rules, "read_text", read):
            r, root = self.parse(
                {
                    f"mods/Low/{P}/TK Dodge RE.ini": "[Main]\nDodgeHotkey = 16\n",
                    f"mods/High/{P}/TK Dodge RE.ini": "[Main]\nDodgeHotkey = 42\n",
                },
                ["Low", "High"],
            )
        self.assertEqual(r.binds, [])
        self.assertEqual(r.warnings, ["High: SKSE/Plugins/TK Dodge RE.ini: Permission denied"])

    def test_duplicate_json_key_does_not_crash(self):
        r, _ = self.parse(
            {
                f"mods/S/{P}/SmoothCam.json": '{"other": {"nested": 1}, "other": 0, "modToggleKey": 47}'
            }
        )
        self.assertEqual([outcome(b) for b in r.binds], ["V"])

    def test_out_of_range_code_warns(self):
        r, _ = self.parse({f"mods/T/{P}/TK Dodge RE.ini": "[Main]\nDodgeHotkey = 255\n"})
        self.assertEqual(r.binds, [])
        self.assertIn("DodgeHotkey", r.warnings[0])

    def test_bad_separate_modifier_drops_the_bind(self):
        r, _ = self.parse(
            {
                f"mods/DWP/{P}/DualWieldParryingSKSE.ini": "[DualWieldParrying]\nParryKey = 48\nModifier = 255\n"
            }
        )
        self.assertEqual(r.binds, [])
        self.assertIn("Modifier", r.warnings[0])

    def test_display_tweaks_enable_default_and_custom(self):
        base = f"mods/SDT/{P}/SSEDisplayTweaks.ini"
        r, _ = self.parse({base: "[OSD]\nEnable = false\nToggleKey = 0x44\n"})
        self.assertEqual(r.binds, [])
        r, _ = self.parse({base: "[OSD]\nToggleKey = 0x44\n"})  # Enable defaults to off
        self.assertEqual(r.binds, [])
        r, _ = self.parse({base: "[OSD]\nEnable = true\nToggleKey = 0\nComboKey = 0\n"})
        self.assertEqual(outcome(r.binds[0]), "Insert")
        r, _ = self.parse({base: "[OSD]\nEnable = true\nComboKey = 0\n"})  # ToggleKey absent
        self.assertEqual(outcome(r.binds[0]), "Insert")
        r, _ = self.parse({base: "[OSD]\nEnable = true\nToggleKey = 300\n"})  # ComboKey absent
        self.assertEqual((outcome(r.binds[0]), r.warnings), ("LShift + Insert", []))
        r, _ = self.parse(
            {
                base: "[OSD]\nEnable = true\nComboKey = 0\nToggleKey = 0xD2\n",
                f"mods/SDT/{P}/SSEDisplayTweaks_custom.ini": "[OSD]\nToggleKey = 0x44\n",
            }
        )
        self.assertEqual(outcome(r.binds[0]), "F10")

    def test_toml_and_list_combo(self):
        rules = {
            "plugins": [
                {
                    "name": "T",
                    "files": [f"{P}/T.toml"],
                    "binds": [
                        {"action": "Debug overlay", "key": "Hotkeys:DebugHotkey", "combo": True},
                        {"action": "Menu", "key": "Hotkeys:MenuKey", "codes": "name"},
                    ],
                }
            ]
        }
        files = {
            "rules.json": json.dumps(rules),
            f"mods/T/{P}/T.toml": "[Hotkeys]\nDebugHotkey = [56, 50]  # LAlt + M\nMenuKey = 'F10'\n",
        }
        with TempTree(files) as root:
            r = SkseRulesParser(os.path.join(root, "rules.json")).parse(DirVfs(root))
        self.assertEqual(r.warnings, [])
        self.assertEqual([outcome(b) for b in r.binds], ["LAlt + M", "F10"])

    def upscaler(self, hotkeys, **kw):
        return self.parse({UPSCALER: f"[Hotkeys]\n{hotkeys}\n"}, **kw)[0]

    def test_upscaler_binds_are_global(self):
        r = self.upscaler("mScreenshot = CTRL+F12\nmToggleMenu = End")
        self.assertEqual(len(r.binds), 2)
        for b in r.binds:
            self.assertEqual((b.context, b.context_known), (GLOBAL, True), b.action)

    def test_upscaler_empty_and_none_are_unbound(self):
        for value in ("", "None"):
            r = self.upscaler(f"mScreenshot = {value}")
            self.assertEqual(
                [(b.action, b.status) for b in r.binds], [("Screenshot", BindStatus.UNBOUND)], value
            )
            self.assertEqual(r.warnings, [], value)

    def test_upscaler_modifier_without_key_warns(self):
        r = self.upscaler("mScreenshot = CTRL+")
        self.assertEqual([b for b in r.binds if b.chord], [])
        self.assertEqual(len(r.warnings), 1)
        self.assertIn("mScreenshot", r.warnings[0])

    def test_upscaler_key_without_directinput_code_warns(self):
        r = self.upscaler("mScreenshot = CTRL+F20")
        self.assertEqual([b for b in r.binds if b.chord], [])
        self.assertEqual(len(r.warnings), 1)
        self.assertIn("mScreenshot", r.warnings[0])

    def test_upscaler_names_ignore_case(self):
        r = self.upscaler("mFGStageCapture = ctrl+shift+f11")
        self.assertEqual([outcome(b) for b in r.binds], [chord_label(0x57, {0x1D, 0x2A})])
        self.assertEqual(r.warnings, [])

    def test_upscaler_overwrite_wins_owner_stays(self):
        r, _ = self.parse(
            {
                UPSCALER: "[Hotkeys]\nmScreenshot = CTRL+F12\n",
                f"overwrite/{P}/SkyrimUpscaler.ini": "[Hotkeys]\nmScreenshot = ALT+F9\n",
            }
        )
        b = r.binds[0]
        self.assertEqual(b.mod, "Skyrim Upscaler")
        self.assertEqual(outcome(b), chord_label(0x43, {0x38}))
        self.assertEqual(b.source.set_in, SetIn.OVERWRITE)


if __name__ == "__main__":
    unittest.main()
