"""Portable projection parity and privacy contracts against the v1.8 view."""

import json
import os
import unittest
from dataclasses import asdict, replace

from keybind_manager import conflicts, projection, scanner, view, viewer
from keybind_manager.model import GLOBAL, BindStatus, ScanResult, SetIn, Severity
from keybind_manager.vfs import DirVfs

from .helpers import FIXTURES, bind

TIMESTAMP = "2026-12-31T00:00:00+00:00"
GENERATION = 7


def project(result, **kwargs):
    """Project fixture data with a fixed generation and timestamp."""
    return projection.payload(
        result, "Synthetic profile", GENERATION, generated_utc=TIMESTAMP, **kwargs
    )


def scan_result(*binds):
    """Run the actual conflict engine over synthetic inputs."""
    found = conflicts.find(list(binds))
    return ScanResult(list(binds), found, conflicts.by_bind(found))


def labels(entries):
    """Compare facet options and counts independently of ordering."""
    return [(entry["label"], entry["count"]) for entry in entries]


class TestProjection(unittest.TestCase):
    def test_version_identity_and_legacy_coverage_match(self):
        result = scan_result(
            bind(5, 30, mod="First"),
            bind(8, status=BindStatus.UNBOUND, mod="Second"),
            bind(9, status=BindStatus.NO_KEY, mod="Third"),
            bind(11, 30, mod="Hidden"),
        )
        save = r"D:\Private\Captions\Synthetic.ess"
        data = project(result, hidden_mods={"Hidden"}, save=save, notice="Synthetic notice")
        legacy = viewer.payload(
            result,
            "Synthetic profile",
            hidden_mods={"Hidden"},
            save=save,
            notice="Synthetic notice",
        )
        self.assertEqual(data["schema"], 3)
        self.assertEqual(data["generation"], GENERATION)
        self.assertEqual(data["generatedUtc"], TIMESTAMP)
        self.assertEqual(data["profile"], legacy["profile"])
        self.assertEqual(data["snapshot"], legacy["snapshot"])
        self.assertEqual([row["id"] for row in data["rows"]], [5, 8, 9])
        self.assertEqual([row["counts"] for row in data["rows"]], [True, False, False])
        self.assertEqual(
            [row["status"] for row in data["rows"]],
            [
                BindStatus.SET_IN_GAME.value,
                BindStatus.UNBOUND.value,
                BindStatus.NO_KEY.value,
            ],
        )
        self.assertEqual(json.loads(json.dumps(data, ensure_ascii=False)), data)

    def test_rejects_invalid_generation(self):
        for generation in (True, -1, "1", None, 2.5, 2**53):
            with self.subTest(generation=generation), self.assertRaises(ValueError):
                projection.payload(scan_result(), "Synthetic", generation)

    def test_visible_saved_rows_require_a_selected_save(self):
        row = bind(1, 30, mod="Saved")
        saved = replace(row, source=replace(row.source, set_in=SetIn.SAVE))
        result = scan_result(saved)
        with self.assertRaisesRegex(ValueError, "selected save"):
            project(result)

        data = project(result, save="Synthetic.ess")
        self.assertEqual(data["snapshot"]["mode"], "save")
        self.assertEqual(data["snapshot"]["coverage"]["saved"], 1)

    def test_hidden_saved_rows_do_not_require_a_selected_save(self):
        row = bind(1, 30, mod="Saved")
        saved = replace(row, source=replace(row.source, set_in=SetIn.SAVE))
        result = scan_result(saved, bind(2, 31, mod="Current", context=GLOBAL))
        for hidden in ({"hidden_mods": {"Saved"}}, {"hidden": {saved.context}}):
            with self.subTest(hidden=hidden):
                data = project(result, **hidden)
                self.assertEqual(data["snapshot"]["mode"], "profile")
                self.assertEqual(data["snapshot"]["coverage"]["saved"], 0)
                self.assertEqual([row["id"] for row in data["rows"]], [2])

    def test_golden_summary_category_membership_and_marks(self):
        result = scanner.scan(DirVfs(os.path.join(FIXTURES, "golden")))
        data = project(result)
        expected, category_rows = scanner.summary_with_rows(result)
        self.assertEqual(
            {k: data["summary"]["counts"][k] for k in asdict(expected)}, asdict(expected)
        )
        for name, members in category_rows.items():
            self.assertEqual(data["summary"]["rowIds"][name], sorted(members))
        finding_ids = {finding: i for i, finding in enumerate(result.findings, 1)}
        self.assertEqual(len(data["findings"]), len(finding_ids))
        rows = {row["id"]: row for row in data["rows"]}
        for bind_row in result.binds:
            with self.subTest(row=bind_row.id):
                row = rows[bind_row.id]
                self.assertEqual(row["keyText"], view.key_text(bind_row))
                self.assertEqual(row["contextText"], view.context_text(bind_row))
                self.assertEqual(row["setInText"], view.set_in_text(bind_row))
                self.assertEqual(
                    row["markIds"], [finding_ids[f] for f in view.marks(bind_row, result)]
                )
                self.assertEqual(
                    row["findingIds"], [finding_ids[f] for f in result.by_bind.get(bind_row.id, ())]
                )
                severity = view.row_severity(bind_row, result)
                self.assertEqual(row["severity"], severity.name if severity else None)
        for finding in result.findings:
            projected = data["findings"][finding_ids[finding] - 1]
            self.assertEqual(projected["rowIds"], list(finding.bind_ids))
            self.assertEqual(projected["severity"], finding.severity.name)

    def test_scope_and_group_memberships_match_view_with_hidden_and_global_rows(self):
        result = scan_result(
            bind(1, 30, mod="Alpha", context=GLOBAL),
            bind(2, 30, mod="Alpha"),
            bind(3, 30, mod="Beta", context="Menu"),
            bind(4, 30, mod="Secret", context="Hidden"),
            bind(5, 30, mod="Hidden mod"),
            bind(6, 276, mod="Gamma"),
        )
        hidden, hidden_mods = {"Hidden"}, {"Hidden mod"}
        data = project(result, hidden=hidden, hidden_mods=hidden_mods)
        shown = view.visible(result, hidden, hidden_mods)
        scopes = data["scopes"]
        self.assertEqual(
            [(s["kind"], s["context"], s["mod"], s["count"], s["conflictCount"]) for s in scopes],
            [
                (r.kind, r.context, r.mod, r.binds, r.conflicts)
                for r in view.build_tree(shown, (), shown=shown)
            ],
        )
        for scope in scopes:
            if scope["kind"] == "all":
                selection = view.EMPTY_SELECTION
            elif scope["kind"] == "context":
                selection = view.Selection(frozenset({scope["context"]}), frozenset())
            else:
                selection = view.Selection(
                    frozenset(), frozenset({(scope["context"], scope["mod"])})
                )
            self.assertEqual(
                scope["selectedRowIds"],
                [b.id for b in shown.binds if view.in_selection(b, selection, hidden)],
            )
            self.assertEqual(scope["count"], len(scope["rowIds"]))
        for by in ("Key", "Mod"):
            groups = data["groupings"][by.casefold()]
            expected = view.group(shown.binds, shown, by)
            self.assertEqual([g["identity"] for g in groups], [list(g.identity) for g in expected])
            self.assertEqual(
                [g["rowIds"] for g in groups], [[b.id for b in g.binds] for g in expected]
            )
        self.assertSetEqual({g["identity"][1] for g in data["groupings"]["key"]}, {30, 276})
        text = json.dumps(data)
        for secret in ('"Secret"', '"Hidden mod"', '"Hidden"'):
            self.assertNotIn(secret, text)

    def test_facets_canonical_query_and_same_label_numeric_identities(self):
        bare = bind(1, 30, mod="Straße", action="İSTANBUL")
        combo = bind(2, 30, mods={42, 157}, mod="Beta")
        pad = bind(3, 276, mod="Gamma")
        mouse = bind(4, 259, mods={54}, mod="Delta")
        unpaired = bind(5, unpaired=54, mod="Epsilon")
        saved = replace(mouse, source=replace(mouse.source, set_in=SetIn.SAVE))
        result = scan_result(bare, combo, pad, saved, unpaired)
        data = project(result, save="Synthetic.ess")
        rows = {r["id"]: r for r in data["rows"]}
        self.assertEqual(rows[1]["query"]["mod"], "strasse")
        self.assertEqual(rows[1]["query"]["action"], "i\u0307stanbul")
        self.assertEqual(rows[2]["query"]["modifiers"], ["ctrl", "shift"])
        self.assertEqual(rows[4]["query"]["key"], "mouse4")
        self.assertEqual(rows[5]["modifierNames"], ["shift"])
        self.assertEqual(rows[1]["sort"]["mod"], view.sort_key(bare, "mod"))
        self.assertEqual(rows[2]["modifierCodes"], [42, 157])
        self.assertEqual(rows[3]["device"], "Gamepad")
        self.assertEqual(rows[1]["device"], "Keyboard")
        self.assertEqual(rows[4]["setIns"], [SetIn.SAVE.value])
        self.assertIn(view.FILE_DISK, rows[1]["setIns"])
        facets = data["facets"]
        flt = view.Filter()
        for name, function in (
            ("devices", view.device_counts),
            ("sources", view.source_counts),
            ("setIns", view.set_in_counts),
            ("keys", view.key_counts),
            ("modifiers", view.modifier_counts),
        ):
            self.assertEqual(labels(facets[name]), function(result.binds, flt, result))
        self.assertEqual([g["label"] for g in facets["keyGroups"]], list(view.KEY_GROUPS))
        grouped = {g["label"]: g for g in facets["keyGroups"]}
        self.assertEqual(grouped["Numbers"]["count"], 0)
        self.assertEqual(grouped["Letters"]["keys"][0]["codes"], [30])
        self.assertEqual(grouped["Gamepad"]["keys"][0]["codes"], [276])
        for group, count, keys in view.grouped_key_counts(result.binds, flt, result):
            self.assertEqual(grouped[group]["count"], count)
            self.assertEqual(labels(grouped[group]["keys"]), keys)

    def test_portable_inspector_does_not_expose_source_paths_settings_or_raw_data(self):
        unpaired = bind(2, unpaired=42, mod="Synthetic")
        source = replace(
            unpaired.source,
            real_path=r"D:\Private\path.ini",
            vfs_path="private-vfs.ini",
            setting="private-setting",
            raw_value="private-raw",
            origin="Synthetic owner",
        )
        unpaired = replace(unpaired, source=source, layers=(source,))
        data = project(scan_result(unpaired))
        text = json.dumps(data, ensure_ascii=False)
        for secret in (source.real_path, source.vfs_path, source.setting, source.raw_value):
            self.assertNotIn(json.dumps(secret, ensure_ascii=False)[1:-1], text)
        row = data["rows"][0]
        self.assertEqual(
            row["source"],
            {"kind": source.kind, "origin": source.origin, "setIn": source.set_in.value},
        )
        self.assertEqual(row["layers"], [row["source"]])
        self.assertEqual(row["unpairedModifier"], 42)
        self.assertIn("modifier setting has no key to pair with", data["findings"][0]["summary"])

    def test_assumptions_supplement_findings_without_changing_confirmed_coverage(self):
        result = scan_result(
            bind(1, 34, mod="Alpha"), bind(2, 34, mod="Beta", status=BindStatus.PLUGIN_DEFAULT)
        )
        standard = project(result)
        assumed = project(result, assume_defaults=True)
        self.assertEqual(assumed["snapshot"], standard["snapshot"])
        self.assertEqual(assumed["summary"]["counts"]["conflicts"], 0)
        self.assertEqual(assumed["summary"]["counts"]["assumed"], 1)
        self.assertEqual(assumed["summary"]["rowIds"]["assumed"], [1, 2])
        self.assertEqual(assumed["rows"][1]["severity"], Severity.ASSUMED.name)
