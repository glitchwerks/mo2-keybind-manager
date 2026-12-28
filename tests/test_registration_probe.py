"""Coverage evidence and matching runtime requests for the prototype."""

import json
import unittest
from pathlib import Path
from unittest.mock import patch

from keybind_manager.parsers.skse_registration import Registration
from tools.probe_key_registrations import (
    make_request,
    measure,
    mod_providers,
    read_runtime,
    source_markers,
)

from .helpers import TempTree


class TestRegistrationProbe(unittest.TestCase):
    def test_matches_original_loose_provider_only_for_supported_key_values(self):
        rows = [
            Registration("key", 45, 1, "a.esp"),
            Registration("key", 46, 1, "a.esp"),
            Registration("key", 0xFFFFFFFF, 2, "b.esp"),
            Registration("control", "Jump", 3, "b.esp"),
            Registration("key", 256, 4, None),
        ]
        with TempTree(
            {
                "mods/Patch/A.esp": b"",
                "mods/Original/a.esp": b"",
                "mods/Disabled/A.esp": b"",
                "mods/Control/b.esp": b"",
                "modlist.txt": b"+Patch\n-Disabled\n+Control\n+Original\n",
            }
        ) as root:
            providers = mod_providers(
                Path(root, "modlist.txt"), Path(root, "mods"), {"a.esp", "b.esp"}
            )
        result = measure(rows, providers, {"Original", "Patch", "Control"}, {})
        self.assertEqual(result["candidate_matches"], ["Original"])
        self.assertEqual(result["valid_key_registrations"], 3)
        self.assertEqual(result["control_registrations"], 1)
        self.assertEqual(
            result["registrations"][0]["loose_plugin_providers"], ["Patch", "Original"]
        )

    def test_runtime_report_must_match_save_digest_and_all_handles(self):
        cosave = Path("Hero.skse")
        digest = "a" * 64
        handles = {1, 2}
        self.assertEqual(
            make_request(cosave, digest, handles),
            f"KBM1\n{digest}\nHero\n0000000000000001\n0000000000000002\n",
        )
        rows = [
            {
                "saved_handle": "0000000000000001",
                "runtime_handle": "0000000000000011",
                "scripts": ["Example"],
            },
            {"saved_handle": "0000000000000002", "runtime_handle": None, "scripts": []},
        ]
        data = {
            "schema": 1,
            "runtime_version": "1.5.97",
            "cosave_sha256": digest,
            "save_name": "Hero",
            "recipients": rows,
        }
        for change in (
            {},
            {"cosave_sha256": "b" * 64},
            {"save_name": "Other"},
            {"recipients": rows[:1]},
            {"recipients": rows + rows[:1]},
        ):
            with (
                self.subTest(change=change),
                TempTree(
                    {
                        "runtime.json": json.dumps(
                            {
                                **data,
                                **change,
                            }
                        ).encode()
                    }
                ) as root,
            ):
                path = Path(root, "runtime.json")
                if not change:
                    self.assertEqual(
                        read_runtime(path, cosave, digest, handles), {1: rows[0], 2: rows[1]}
                    )
                else:
                    with self.assertRaises(ValueError):
                        read_runtime(path, cosave, digest, handles)

    def test_runtime_report_rejects_malformed_shapes_and_handles(self):
        good = {
            "saved_handle": "0000000000000001",
            "runtime_handle": "0000000000000011",
            "scripts": ["Example"],
        }
        base = {
            "schema": 1,
            "runtime_version": "1.5.97",
            "cosave_sha256": "a" * 64,
            "save_name": "Hero",
            "recipients": [good],
        }
        for data in (
            [],
            None,
            {**base, "schema": True},
            {**base, "runtime_version": ""},
            {**base, "runtime_version": None},
            {key: val for key, val in base.items() if key != "runtime_version"},
            {**base, "recipients": [None]},
            {**base, "recipients": [{**good, "saved_handle": "1"}]},
            {**base, "recipients": [{**good, "saved_handle": 1}]},
            {
                **base,
                "recipients": [{key: val for key, val in good.items() if key != "runtime_handle"}],
            },
            {**base, "recipients": [{**good, "runtime_handle": "0x00000000000011"}]},
            {**base, "recipients": [{**good, "runtime_handle": None}]},
            {**base, "recipients": [{**good, "scripts": [""]}]},
            {**base, "recipients": [{**good, "scripts": [" "]}]},
            {**base, "recipients": [{**good, "scripts": ["Example", "example"]}]},
            {**base, "recipients": [{**good, "scripts": "Example"}]},
        ):
            with (
                self.subTest(data=data),
                TempTree({"runtime.json": json.dumps(data).encode()}) as root,
            ):
                with self.assertRaises(ValueError):
                    read_runtime(Path(root, "runtime.json"), Path("Hero.skse"), "a" * 64, {1})

    def test_runtime_report_size_is_bounded_before_decoding(self):
        with (
            TempTree({"runtime.json": b"x" * 17}) as root,
            patch("tools.probe_key_registrations.MAX_RUNTIME_REPORT_BYTES", 16, create=True),
            self.assertRaisesRegex(ValueError, "runtime report size limit"),
        ):
            read_runtime(Path(root, "runtime.json"), Path("Hero.skse"), "a" * 64, {1})

    def test_runtime_script_providers_are_independent_candidates(self):
        rows = [
            Registration("key", 45, 1, "a.esp"),
            Registration("control", "Jump", 2, None),
            Registration("key", 0xFFFFFFFF, 3, None),
            Registration("key", 46, 4, None),
        ]
        runtime = {
            1: {"scripts": ["Example", "OtherScript", "Missing"]},
            2: {"scripts": ["ControlScript"]},
            3: {"scripts": ["SentinelScript"]},
            4: {"scripts": ["Example"]},
        }
        with TempTree(
            {
                "mods/Patch/Scripts/Example.pex": b"",
                "mods/Original/scripts/example.PEX": b"",
                "mods/Other/Scripts/OtherScript.pex": b"",
                "mods/Control/Scripts/ControlScript.pex": b"",
                "mods/Sentinel/Scripts/SentinelScript.pex": b"",
                "mods/Disabled/Scripts/OtherScript.pex": b"",
                "mods/Unrelated/not_scripts/Missing.pex": b"",
                "mods/Unrelated/Scripts/ExampleExtra.pex": b"",
                "modlist.txt": b"+Patch\n-Disabled\n+Original\n+Other\n+Control\n+Sentinel\n+Unrelated\n",
            }
        ) as root:
            providers = mod_providers(
                Path(root, "modlist.txt"),
                Path(root, "mods"),
                {
                    "example.pex",
                    "otherscript.pex",
                    "missing.pex",
                    "controlscript.pex",
                    "sentinelscript.pex",
                },
                directory="Scripts",
            )
        result = measure(
            rows,
            {"a.esp": ["Form"]},
            {"Form", "Patch", "Original", "Other", "Control", "Sentinel"},
            runtime,
            providers,
        )
        self.assertEqual(result["candidate_matches"], ["Form"])
        self.assertEqual(result["runtime_script_candidate_matches"], ["Original", "Other"])
        self.assertEqual(result["valid_key_script_providers"], 2)
        evidence = result["registrations"][0]
        self.assertEqual(
            evidence["runtime_script_providers"],
            {
                "Example": ["Patch", "Original"],
                "OtherScript": ["Other"],
                "Missing": [],
            },
        )
        self.assertEqual(evidence["candidate_script_providers"], ["Original", "Other"])

    def test_source_markers_count_candidate_mods_and_exact_length_prefixed_names(self):
        def marker(name):
            return len(name).to_bytes(2, "big") + name

        with TempTree(
            {
                "mods/A/Scripts/a.pex": marker(b"RegisterForKey") + marker(b"AddKeyMapOption"),
                "mods/A/Scripts/b.pex": marker(b"registerforkey"),
                "mods/B/scripts/entry.PEX": marker(b"AddKeyMapOptionST") + marker(b"IsKeyPressed"),
                "mods/B/scripts/notes.psc": marker(b"RegisterForControl"),
                "mods/B/scripts/decoy.pex": marker(b"FakeGetMappedKey") + b"GetMappedKey",
                "mods/B/Elsewhere/b.pex": marker(b"OnKeyUp"),
                "mods/Disabled/Scripts/c.pex": marker(b"OnKeyUp"),
                "mods/Unrelated/Scripts/d.pex": marker(b"OnKeyUp"),
                "modlist.txt": b"+A\n+B\n-Disabled\n+Unrelated\n",
            }
        ) as root:
            report = source_markers(
                Path(root, "modlist.txt"), Path(root, "mods"), {"A", "B", "Disabled"}, {"A"}
            )
        self.assertEqual(report["scanned_candidates"], 2)
        self.assertEqual(
            report["candidate_markers"],
            {
                "A": ["AddKeyMapOption", "RegisterForKey"],
                "B": ["AddKeyMapOptionST", "IsKeyPressed"],
            },
        )
        counts = report["marker_candidate_counts"]
        self.assertEqual(counts["RegisterForKey"], 1)
        self.assertEqual(counts["IsKeyPressed"], 1)
        self.assertEqual(counts["RegisterForControl"], 0)
        self.assertEqual(counts["GetMappedKey"], 0)
        self.assertEqual(counts["OnKeyUp"], 0)
        self.assertEqual(report["keymap_candidates"], 2)
        self.assertEqual(report["keymap_candidates_without_form_hint"], 1)
