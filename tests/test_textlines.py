import unittest

from keybind_manager.textlines import JsonError, find_json_key_line, ini_lookup, load_json, scan_ini


class TestScanIni(unittest.TestCase):
    TEXT = (
        "\ufeff; comment\n[Keys]\nuTargetLockKey = 258 ; inline\n# also comment\n"
        "iKey=10\n[keys]\nIKEY=11\nnot a setting\n"
    )

    def test_entries_and_positions(self):
        entries = scan_ini(self.TEXT)
        first = entries[0]
        self.assertEqual(
            (first.section, first.key, first.value, first.line),
            ("Keys", "uTargetLockKey", "258", 3),
        )
        self.assertEqual(first.column, 18)  # where "258" starts
        self.assertEqual(len(entries), 3)

    def test_last_value_wins_case_insensitive(self):
        lookup = ini_lookup(scan_ini(self.TEXT))
        self.assertEqual(lookup[("keys", "ikey")].value, "11")
        self.assertEqual(lookup[("keys", "ikey")].line, 7)


class TestJson(unittest.TestCase):
    TEXT = """{
  // comment
  "keybinds": [
    {"keycode": 42, "id": "a"},
    {
      "keycode": 34,
      "id": "b",
    },
  ],
  /* block */ "version": 1
}"""

    def test_values_and_positions(self):
        doc = load_json(self.TEXT)
        self.assertEqual(doc.data["keybinds"][1]["keycode"], 34)
        self.assertEqual(doc.data["version"], 1)
        pos = doc.positions[("keybinds", 1, "keycode")]
        self.assertEqual((pos.line, pos.column), (6, 18))
        self.assertEqual(doc.key_positions[("keybinds", 0, "id")].line, 4)

    def test_find_json_key_line(self):
        self.assertEqual(find_json_key_line(self.TEXT, ("keybinds", 1, "id")), 7)
        self.assertIsNone(find_json_key_line(self.TEXT, ("nope",)))
        self.assertIsNone(find_json_key_line("{", ("a",)))

    def test_matches_stdlib_on_plain_json(self):
        import json

        text = '{"a": [1, 2.5, true, false, null, "x\\"y\\u00e9"], "b": {"c": -3}}'
        self.assertEqual(load_json(text).data, json.loads(text))

    def test_errors(self):
        for bad in ('{"a" 1}', "[1 2]", '{"a": tru}', '"open', "{} x"):
            with self.assertRaises(JsonError, msg=bad):
                load_json(bad)


if __name__ == "__main__":
    unittest.main()
