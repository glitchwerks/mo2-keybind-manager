import unittest

from keybind_manager import keycodes as kc


class TestControlmapTranslation(unittest.TestCase):
    def test_keyboard_is_identity(self):
        self.assertEqual(kc.controlmap_to_code("keyboard", 0x2A), 42)
        self.assertEqual(kc.controlmap_to_code("keyboard", 0x9D), 157)

    def test_mouse_adds_256(self):
        self.assertEqual(kc.controlmap_to_code("mouse", 0x0), 256)
        self.assertEqual(kc.controlmap_to_code("mouse", 0x1), 257)
        self.assertEqual(kc.controlmap_to_code("mouse", 0x8), 264)

    def test_mouse_move_has_no_code(self):
        self.assertIsNone(kc.controlmap_to_code("mouse", 0xA))

    def test_gamepad_bitmask(self):
        cases = {0x0001: 266, 0x0010: 270, 0x1000: 276, 0x8000: 279, 0x0009: 280, 0x000A: 281}
        for hexval, code in cases.items():
            self.assertEqual(kc.controlmap_to_code("gamepad", hexval), code, hex(hexval))

    def test_sticks_have_no_code(self):
        self.assertIsNone(kc.controlmap_to_code("gamepad", 0x000B))

    def test_0xff_is_unbound_on_every_device(self):
        for device in ("keyboard", "mouse", "gamepad"):
            self.assertIsNone(kc.controlmap_to_code(device, 0xFF))


class TestVkToDik(unittest.TestCase):
    def test_examples(self):
        self.assertEqual(kc.vk_to_dik(0x23), 207)  # End
        self.assertEqual(kc.vk_to_dik(ord("A")), 0x1E)
        self.assertEqual(kc.vk_to_dik(ord("0")), 0x0B)
        self.assertEqual(kc.vk_to_dik(0x70), 0x3B)  # F1
        self.assertEqual(kc.vk_to_dik(0xA3), 157)  # RCtrl
        self.assertEqual(kc.vk_to_dik(0x02), 257)  # right mouse

    def test_unknown(self):
        self.assertIsNone(kc.vk_to_dik(0xFF))

    def test_every_letter_maps(self):
        for ch in "ABCDEFGHIJKLMNOPQRSTUVWXYZ":
            self.assertEqual(kc.label(kc.vk_to_dik(ord(ch))), ch)


class TestParseChord(unittest.TestCase):
    def test_forms(self):
        self.assertEqual(kc.parse_chord("42,29"), (29, frozenset({42})))
        self.assertEqual(kc.parse_chord("[56, 50]"), (50, frozenset({56})))
        self.assertEqual(kc.parse_chord("0x2A+0x1D"), (0x1D, frozenset({0x2A})))
        self.assertEqual(kc.parse_chord("34"), (34, frozenset()))

    def test_unbound_parts_drop(self):
        self.assertEqual(kc.parse_chord("-1,34"), (34, frozenset()))
        self.assertIsNone(kc.parse_chord("-1"))
        self.assertIsNone(kc.parse_chord("abc"))


class TestLabels(unittest.TestCase):
    def test_devices(self):
        self.assertEqual(kc.device_of(42), "Keyboard")
        self.assertEqual(kc.device_of(257), "Mouse")
        self.assertEqual(kc.device_of(280), "Gamepad")

    def test_labels(self):
        self.assertEqual(kc.label(57), "Space")
        self.assertEqual(kc.label(264), "Wheel Up")
        self.assertEqual(kc.label(276), "A")
        self.assertEqual(kc.label(999), "Key 999")

    def test_chord_label_orders_modifiers(self):
        self.assertEqual(kc.chord_label(34, frozenset({42, 29})), "LCtrl + LShift + G")

    def test_unbound(self):
        for v in (-1, 0, None):
            self.assertTrue(kc.is_unbound(v))
        self.assertFalse(kc.is_unbound(1))


class TestNames(unittest.TestCase):
    def test_name_to_code(self):
        from keybind_manager.keycodes import name_to_code

        self.assertEqual(name_to_code("F10"), 0x44)
        self.assertEqual(name_to_code("LB"), 274)
        self.assertEqual(name_to_code("page up"), 0xC9)
        self.assertEqual(name_to_code("Left Shift"), 0x2A)
        self.assertEqual(name_to_code("None"), 0)
        self.assertIsNone(name_to_code("banana"))

    def test_sentinels_and_punctuation_before_squashing(self):
        from keybind_manager.keycodes import name_to_code

        self.assertEqual(name_to_code("-1"), 0)
        self.assertEqual(name_to_code("-"), 0x0C)
        self.assertEqual(name_to_code("0"), 0x0B)  # the 0 key, not unbound
        self.assertEqual(name_to_code("="), 0x0D)

    def test_gamepad_names(self):
        from keybind_manager.keycodes import name_to_code

        self.assertEqual(name_to_code("A"), 0x1E)
        self.assertEqual(name_to_code("A", "gamepad"), 276)
        self.assertEqual(name_to_code("Start", "gamepad"), 270)
        self.assertEqual(name_to_code("F10", "gamepad"), 0x44)

    def test_generic_modifier_names_are_the_left_keys(self):
        from keybind_manager.keycodes import name_to_code

        self.assertEqual(name_to_code("CTRL"), 0x1D)
        self.assertEqual(name_to_code("SHIFT"), 0x2A)
        self.assertEqual(name_to_code("ALT"), 0x38)
        self.assertEqual(name_to_code("ctrl"), 0x1D)
        self.assertEqual(name_to_code("LCtrl"), 0x1D)

    def test_numpad_digit_names(self):
        from keybind_manager.keycodes import name_to_code

        want = [0x52, 0x4F, 0x50, 0x51, 0x4B, 0x4C, 0x4D, 0x47, 0x48, 0x49]
        for digit, code in enumerate(want):
            self.assertEqual(name_to_code(f"Numpad{digit}"), code, digit)

    def test_numpad_operator_names(self):
        from keybind_manager.keycodes import name_to_code

        want = {
            "NumpadAdd": 0x4E,
            "NumpadSubtract": 0x4A,
            "NumpadMultiply": 0x37,
            "NumpadDivide": 0xB5,
            "NumpadDecimal": 0x53,
            "NumpadEnter": 0x9C,
        }
        for name, code in want.items():
            self.assertEqual(name_to_code(name), code, name)

    def test_existing_names_unchanged_by_numpad_names(self):
        from keybind_manager.keycodes import name_to_code

        self.assertEqual(name_to_code("End"), 0xCF)
        self.assertEqual(name_to_code("0"), 0x0B)


if __name__ == "__main__":
    unittest.main()
