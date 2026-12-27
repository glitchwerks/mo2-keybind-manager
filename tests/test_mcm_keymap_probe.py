"""Tests for the opt-in MCM diagnostic request and private analysis."""

import contextlib
import io
import json
import unittest
from pathlib import Path

from .helpers import TempTree


class TestMcmKeymapProbe(unittest.TestCase):
    def test_request_contains_fresh_identity_and_cosave_digest(self):
        from tools.probe_key_registrations import save_digest
        from tools.probe_mcm_keymaps import create_request

        with TempTree({"Hero.skse": b"synthetic"}) as root:
            cosave = Path(root, "Hero.skse")
            request = Path(root, "request.txt")
            create_request(cosave, request)
            lines = request.read_text(encoding="utf-8").splitlines()
            self.assertEqual(lines[0], "KBMMCM1")
            self.assertRegex(lines[1], r"^[a-f0-9]{32}$")
            self.assertEqual(lines[2:], [save_digest(cosave), "Hero"])
            create_request(cosave, request)
            self.assertNotEqual(request.read_text(encoding="utf-8").splitlines()[1], lines[1])
            with self.assertRaises(ValueError):
                create_request(cosave, cosave)

    @staticmethod
    def _runtime(request: Path) -> dict:
        """Construct a representative menu with several keymap results."""
        _, request_id, digest, name = request.read_text(encoding="utf-8").splitlines()
        return {
            "schema": 1,
            "request_id": request_id,
            "requested_cosave_sha256": digest,
            "save_name": name,
            "runtime_version": "1.5.97",
            "complete": True,
            "error": None,
            "menus": [
                {
                    "registry_index": 0,
                    "menu_name": "Secret Example Menu",
                    "script": "ExampleMCM",
                    "plugin": "Example.esp",
                    "form_id": "05000001",
                    "status": "complete",
                    "detail": None,
                    "pages": [
                        {
                            "index": -1,
                            "name": "Keys",
                            "status": "complete",
                            "detail": None,
                            "options": [
                                {
                                    "index": i,
                                    "state": None,
                                    "label": f"Option {i}",
                                    "key_code": value,
                                    "flags": flag,
                                }
                                for i, (value, flag) in enumerate(
                                    [
                                        (45, 0),
                                        (256, 1),
                                        (281, 2),
                                        (-1, 0),
                                        (0, 0),
                                        (255, 0),
                                        (-4, 0),
                                        (None, 0),
                                    ]
                                )
                            ],
                        }
                    ],
                }
            ],
        }

    def test_analysis_preserves_keys_and_distinguishes_unknown_and_invalid(self):
        from tools.probe_mcm_keymaps import analyze_report, create_request

        with TempTree({"Hero.skse": b"save"}) as root:
            cosave = Path(root, "Hero.skse")
            request, runtime = Path(root, "request.txt"), Path(root, "runtime.json")
            create_request(cosave, request)
            runtime.write_text(json.dumps(self._runtime(request)), encoding="utf-8")
            report = analyze_report(cosave, request, runtime)
        summary = report["summary"]
        self.assertEqual(summary["menu_count"], 1)
        self.assertEqual(summary["unique_scripts"], 1)
        self.assertEqual(summary["keymap_options"], 8)
        self.assertEqual(summary["valid_keys"], 3)
        self.assertEqual(summary["visible_enabled_valid_keys"], 1)
        self.assertEqual(summary["unbound_keys"], 2)
        self.assertEqual(summary["invalid_keys"], 2)
        self.assertEqual(summary["unknown_keys"], 1)
        options = report["menus"][0]["pages"][0]["options"]
        self.assertTrue(options[1]["disabled"])
        self.assertTrue(options[2]["hidden"])
        self.assertEqual(options[3]["key_status"], "unbound")
        self.assertEqual(options[-1]["key_status"], "unknown")
        self.assertFalse(any(option["confirmed_action"] for option in options))

    def test_empty_and_partial_captures_preserve_observations(self):
        from tools.probe_mcm_keymaps import analyze_report, create_request

        with TempTree({"Hero.skse": b"save"}) as root:
            cosave = Path(root, "Hero.skse")
            request, runtime = Path(root, "request.txt"), Path(root, "runtime.json")
            create_request(cosave, request)
            data = self._runtime(request)
            runtime.write_text(json.dumps({**data, "menus": []}), encoding="utf-8")
            self.assertEqual(analyze_report(cosave, request, runtime)["summary"]["menu_count"], 0)
            data["complete"] = False
            menu = data["menus"][0]
            menu["status"] = "partial"
            menu["pages"][0]["status"] = "timeout"
            runtime.write_text(json.dumps(data), encoding="utf-8")
            report = analyze_report(cosave, request, runtime)
            self.assertFalse(report["complete"])
            self.assertEqual(report["menus"][0]["status"], "partial")
            self.assertEqual(report["summary"]["valid_keys"], 3)

    def test_unresolved_registry_entries_preserve_duplicates_and_exclude_empty_script(self):
        from tools.probe_mcm_keymaps import analyze_report, create_request

        with TempTree({"Hero.skse": b"save"}) as root:
            cosave = Path(root, "Hero.skse")
            request, runtime = Path(root, "request.txt"), Path(root, "runtime.json")
            create_request(cosave, request)
            data = self._runtime(request)
            missing = {
                **data["menus"][0],
                "script": "",
                "plugin": None,
                "form_id": None,
                "status": "error",
                "pages": [],
            }
            data["complete"] = False
            data["menus"].extend(
                [{**missing, "registry_index": 4}, {**missing, "registry_index": 8}]
            )
            runtime.write_text(json.dumps(data), encoding="utf-8")
            report = analyze_report(cosave, request, runtime)
            self.assertEqual(report["summary"]["menu_count"], 3)
            self.assertEqual(report["summary"]["unique_scripts"], 1)
            self.assertEqual(report["summary"]["unresolved_menus"], 2)
            self.assertEqual(report["menus"][2]["registry_index"], 8)

    def test_duplicate_resolved_registry_error_is_preserved_without_double_counting(self):
        from tools.probe_mcm_keymaps import analyze_report, create_request

        with TempTree({"Hero.skse": b"save"}) as root:
            cosave = Path(root, "Hero.skse")
            request, runtime = Path(root, "request.txt"), Path(root, "runtime.json")
            create_request(cosave, request)
            data = self._runtime(request)
            data["complete"] = False
            duplicate = {
                **data["menus"][0],
                "registry_index": 3,
                "status": "error",
                "detail": "Duplicate registered object",
                "pages": [],
            }
            data["menus"].append(duplicate)
            runtime.write_text(json.dumps(data), encoding="utf-8")
            report = analyze_report(cosave, request, runtime)
            self.assertEqual(report["summary"]["menu_count"], 2)
            self.assertEqual(report["summary"]["unique_menu_identities"], 1)
            self.assertEqual(report["summary"]["keymap_options"], 8)

    def test_fallback_roster_source_preserves_diagnostics_and_registration_ids(self):
        from tools.probe_mcm_keymaps import analyze_report, create_request

        with TempTree({"Hero.skse": b"save"}) as root:
            cosave = Path(root, "Hero.skse")
            request, runtime = Path(root, "request.txt"), Path(root, "runtime.json")
            create_request(cosave, request)
            data = self._runtime(request)
            data.update(
                roster_source="registered_instances",
                roster_detail="Manager arrays unavailable",
                complete=False,
            )
            data["menus"][0]["registration_id"] = -2
            runtime.write_text(json.dumps(data), encoding="utf-8")
            result = analyze_report(cosave, request, runtime)
            self.assertEqual(result["roster_source"], "registered_instances")
            self.assertEqual(result["roster_detail"], "Manager arrays unavailable")
            self.assertEqual(result["menus"][0]["registration_id"], -2)
            self.assertFalse(result["complete"])
            self.assertEqual(result["summary"]["complete_menus"], 1)

            data.update(roster_source="manager_arrays", roster_detail=None, complete=True)
            data["menus"][0]["registration_id"] = 0
            runtime.write_text(json.dumps(data), encoding="utf-8")
            result = analyze_report(cosave, request, runtime)
            self.assertTrue(result["complete"])

            for unknown_source in (None, "unknown"):
                data.update(roster_source=unknown_source, complete=False, menus=[])
                runtime.write_text(json.dumps(data), encoding="utf-8")
                result = analyze_report(cosave, request, runtime)
                self.assertEqual(result["summary"]["menu_count"], 0)

    def test_invalid_roster_metadata_and_claimed_complete_fallback_are_rejected(self):
        from tools.probe_mcm_keymaps import analyze_report, create_request

        with TempTree({"Hero.skse": b"save"}) as root:
            cosave = Path(root, "Hero.skse")
            request, runtime = Path(root, "request.txt"), Path(root, "runtime.json")
            create_request(cosave, request)
            for change in (
                {"roster_source": "other"},
                {"roster_source": True},
                {"roster_source": "registered_instances"},
                {"roster_source": "unknown"},
                {"roster_source": None},
                {"roster_detail": 17},
            ):
                with self.subTest(change=change):
                    runtime.write_text(
                        json.dumps({**self._runtime(request), **change}), encoding="utf-8"
                    )
                    with self.assertRaises(ValueError):
                        analyze_report(cosave, request, runtime)
            for registration_id in (True, "1", 0x80000000):
                with self.subTest(registration_id=registration_id):
                    data = self._runtime(request)
                    data["menus"][0]["registration_id"] = registration_id
                    runtime.write_text(json.dumps(data), encoding="utf-8")
                    with self.assertRaises(ValueError):
                        analyze_report(cosave, request, runtime)

    def test_capture_requires_pages_for_a_complete_resolved_menu_and_signed_keys(self):
        from tools.probe_mcm_keymaps import analyze_report, create_request

        with TempTree({"Hero.skse": b"save"}) as root:
            cosave = Path(root, "Hero.skse")
            request, runtime = Path(root, "request.txt"), Path(root, "runtime.json")
            create_request(cosave, request)
            for change in ("empty_script", "empty_pages", "missing_default_page", "unsigned_key"):
                with self.subTest(change=change):
                    data = self._runtime(request)
                    menu = data["menus"][0]
                    if change == "empty_script":
                        menu["script"] = ""
                    elif change == "empty_pages":
                        menu["pages"] = []
                    elif change == "missing_default_page":
                        menu["pages"][0]["index"] = 0
                    else:
                        menu["pages"][0]["options"][0]["key_code"] = 0xFFFFFFFF
                    runtime.write_text(json.dumps(data), encoding="utf-8")
                    with self.assertRaises(ValueError):
                        analyze_report(cosave, request, runtime)

    def test_rejects_unbounded_inputs_and_duplicate_json_fields(self):
        from unittest.mock import patch

        from tools.probe_mcm_keymaps import analyze_report, create_request

        with TempTree({"Hero.skse": b"save"}) as root:
            cosave = Path(root, "Hero.skse")
            request, runtime = Path(root, "request.txt"), Path(root, "runtime.json")
            create_request(cosave, request)
            report = json.dumps(self._runtime(request))
            runtime.write_text(report, encoding="utf-8")
            with patch("tools.probe_mcm_keymaps.MAX_RUNTIME_REPORT_BYTES", 100):
                with self.assertRaises(ValueError):
                    analyze_report(cosave, request, runtime)
            runtime.write_text(
                report.replace('"schema": 1', '"schema": 1, "schema": 1'), encoding="utf-8"
            )
            with self.assertRaises(ValueError):
                analyze_report(cosave, request, runtime)

    def test_metadata_and_duplicate_identities_fail_validation(self):
        from tools.probe_mcm_keymaps import analyze_report, create_request

        with TempTree({"Hero.skse": b"save"}) as root:
            cosave = Path(root, "Hero.skse")
            request, runtime = Path(root, "request.txt"), Path(root, "runtime.json")
            create_request(cosave, request)
            for field, value in (
                ("schema", True),
                ("request_id", "0" * 32),
                ("requested_cosave_sha256", "0" * 64),
                ("save_name", "Other"),
                ("runtime_version", "1.6.1170"),
                ("complete", 1),
                ("error", "failure"),
            ):
                with self.subTest(field=field):
                    runtime.write_text(
                        json.dumps({**self._runtime(request), field: value}), encoding="utf-8"
                    )
                    with self.assertRaises(ValueError):
                        analyze_report(cosave, request, runtime)
            for kind in ("menu", "registry_index", "page", "option", "bool_code", "status"):
                with self.subTest(kind=kind):
                    data = self._runtime(request)
                    menu = data["menus"][0]
                    page = menu["pages"][0]
                    if kind == "menu":
                        data["menus"].append(
                            {**menu, "registry_index": 1, "menu_name": "Different"}
                        )
                    elif kind == "registry_index":
                        data["menus"].append({**menu, "form_id": "05000002"})
                    elif kind == "page":
                        menu["pages"].append(page)
                    elif kind == "option":
                        page["options"].append(page["options"][0])
                    elif kind == "bool_code":
                        page["options"][0]["key_code"] = True
                    else:
                        page["status"] = "timeout"
                    runtime.write_text(json.dumps(data), encoding="utf-8")
                    with self.assertRaises(ValueError):
                        analyze_report(cosave, request, runtime)
            runtime.write_text(json.dumps(self._runtime(request)), encoding="utf-8")
            cosave.write_bytes(b"different bytes")
            with self.assertRaises(ValueError):
                analyze_report(cosave, request, runtime)

    def test_cli_reports_providers_and_keeps_names_private(self):
        from tools.probe_mcm_keymaps import main

        with TempTree(
            {
                "Hero.skse": b"save",
                "mods/Original/Example.esp": b"",
                "mods/Script/Scripts/ExampleMCM.pex": b"",
                "mods/Patch/example.esp": b"",
                "mods/Patch/scripts/examplemcm.pex": b"",
                "mods/Disabled/Scripts/ExampleMCM.pex": b"",
                "modlist.txt": b"+Patch\n-Disabled\n+Script\n+Original\n",
                "inventory.json": b'{"plain_skyui_mcm_candidate_mods":["Original","Script","Other"]}',
            }
        ) as root:
            cosave = Path(root, "Hero.skse")
            request, runtime = Path(root, "request.txt"), Path(root, "runtime.json")
            output = Path(root, "analysis.json")
            console = io.StringIO()
            with contextlib.redirect_stdout(console):
                main(["request", str(cosave), "--output", str(request)])
                runtime.write_text(json.dumps(self._runtime(request)), encoding="utf-8")
                main(
                    [
                        "report",
                        str(cosave),
                        "--request",
                        str(request),
                        "--runtime-json",
                        str(runtime),
                        "--output",
                        str(output),
                        "--modlist",
                        str(Path(root, "modlist.txt")),
                        "--mods",
                        str(Path(root, "mods")),
                        "--inventory",
                        str(Path(root, "inventory.json")),
                    ]
                )
            report = json.loads(output.read_text(encoding="utf-8"))
        self.assertEqual(report["summary"]["candidate_count"], 3)
        self.assertEqual(report["summary"]["candidate_menu_provider_matches"], 2)
        self.assertEqual(report["summary"]["candidate_valid_key_provider_matches"], 2)
        self.assertEqual(report["menus"][0]["loose_plugin_providers"], ["Patch", "Original"])
        self.assertEqual(report["menus"][0]["loose_script_providers"], ["Patch", "Script"])
        for private in ("Secret Example Menu", "ExampleMCM", "Original", "Patch", "Script"):
            self.assertNotIn(private, console.getvalue())
