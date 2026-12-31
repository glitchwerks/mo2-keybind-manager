"""Freeze v1.8 browsing expectations and exercise independent viewer upgrades."""

import json
import os
import unittest
from dataclasses import asdict, replace
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from uuid import UUID

from keybind_manager import conflicts, projection_publication, scanner, view, viewer
from keybind_manager.model import GLOBAL, BindStatus, Keybind, ScanResult, SetIn
from keybind_manager.vfs import DirVfs

from .helpers import FIXTURES, bind
from .test_golden import GOLDEN_DIR

CORPUS = Path(FIXTURES) / "shared_projection.json"
STAMP = "2026-12-31T00:00:00+00:00"
MARKER = UUID("01234567-89ab-cdef-0123-456789abcdef")


def sample_result() -> ScanResult:
    """The golden modlist plus synthetic edge cases absent from its readers."""
    golden = scanner.scan(DirVfs(GOLDEN_DIR))
    next_id = max(b.id for b in golden.binds) + 1
    extra: list[Keybind] = [
        bind(next_id, 30, mod="Straße", action="Keyboard A"),
        bind(next_id + 1, 276, mod="Straße", action="Gamepad A"),
        bind(next_id + 2, 30, (54,), mod="Alias", action="Right shift A"),
        bind(next_id + 3, 30, (42, 29), mod="Alias", action="Left shift ctrl A"),
        bind(next_id + 4, 44, mod="Global example", context=GLOBAL),
        bind(next_id + 5, 45, mod="Inactive example", status=BindStatus.PLUGIN_DEFAULT),
        bind(next_id + 6, None, mod="Unbound example", status=BindStatus.UNBOUND),
        bind(next_id + 7, 46, mod="Excluded example", context="Hidden example"),
        bind(next_id + 8, 47, mod="Saved example"),
    ]
    saved = extra[-1]
    extra[-1] = replace(saved, source=replace(saved.source, set_in=SetIn.SAVE))
    rows = golden.binds + extra
    findings = conflicts.find(rows)
    return replace(golden, binds=rows, findings=findings, by_bind=conflicts.by_bind(findings))


def fixture_data() -> dict:
    """Use the v1.8 Python UI as the independent filter and grouping oracle."""
    result = sample_result()
    visible = view.visible(result, {"Hidden example"})
    summary, members = scanner.summary_with_rows(visible)
    cases = {
        "unicode-casefold": {"text": "mod:STRASSE"},
        "same-label": {"keys": ["A"]},
        "same-label-mouse-only": {"keys": ["A"], "devices": ["Mouse"]},
        "stale-key-option": {"keys": ["Missing synthetic key"], "devices": ["Mouse"]},
        "empty-key-group": {"key_groups": ["Letters"], "devices": ["Mouse"]},
        "both-modifiers": {"text": "key:a modifier:shift modifier:ctrl"},
        "right-left-alias": {"text": "key:a modifier:shift"},
        "no-modifiers": {"modifiers": ["None"]},
        "file-disk": {"set_ins": [view.FILE_DISK]},
        "saved-winning-source": {"set_ins": [SetIn.SAVE.value]},
        "warnings": {"conflicts_only": True},
        "query-or-not": {"text": "key:a OR (key:g NOT modifier:shift)"},
        "combined-facets": {"devices": ["Keyboard", "Gamepad"], "keys": ["A"]},
    }
    checks = []
    for name, args in cases.items():
        flt = view.Filter(
            **{k: frozenset(v) if isinstance(v, list) else v for k, v in args.items()}
        )
        checks.append(
            {
                "name": name,
                "filter": args,
                "rowIds": [b.id for b in visible.binds if flt.accepts(b, visible)],
                "deviceCounts": dict(view.device_counts(visible.binds, flt, visible)),
                "sourceCounts": dict(view.source_counts(visible.binds, flt, visible)),
                "setInCounts": dict(view.set_in_counts(visible.binds, flt, visible)),
                "modifierCounts": dict(view.modifier_counts(visible.binds, flt, visible)),
                "keyCounts": dict(view.key_counts(visible.binds, flt, visible)),
                "keyGroupCounts": [
                    {"label": group, "count": count, "keys": dict(keys)}
                    for group, count, keys in view.grouped_key_counts(visible.binds, flt, visible)
                ],
            }
        )
    with patch.object(projection_publication, "uuid4", return_value=MARKER):
        legacy, current = projection_publication.publication_pair(
            result, "Synthetic profile", 7, hidden={"Hidden example"}, save="Example.ess"
        )
    legacy["generatedUtc"] = current["generatedUtc"] = STAMP
    return {
        "projection": current,
        "legacy": legacy,
        "cases": checks,
        "summary": {**asdict(summary), "assumed": 0},
        "summaryRowIds": {**{key: sorted(ids) for key, ids in members.items()}, "assumed": []},
        "groups": {
            kind: [
                {
                    "identity": list(g.identity),
                    "title": g.title,
                    "device": g.device,
                    "rowIds": [b.id for b in g.binds],
                }
                for g in view.group(visible.binds, visible, kind)
            ]
            for kind in ("Key", "Mod")
        },
        "rowLabels": [
            {
                "id": b.id,
                "key": view.key_text(b),
                "context": view.context_text(b),
                "source": b.source.kind,
                "setIn": view.set_in_text(b),
                "status": b.status.value,
            }
            for b in visible.binds
        ],
    }


class TestProjectionPublication(unittest.TestCase):
    def test_frozen_v18_parity_corpus(self):
        # Windows keyboard localization must not change the committed sample.
        with patch("keybind_manager.keycodes._windows_name", return_value=None):
            data = fixture_data()
        if os.environ.get("UPDATE_PROJECTION_FIXTURE") == "1":
            CORPUS.write_text(
                json.dumps(data, ensure_ascii=False, indent=1) + "\n", encoding="utf-8"
            )
        self.assertEqual(json.loads(CORPUS.read_text(encoding="utf-8")), data)
        legacy, current = data["legacy"], data["projection"]
        self.assertEqual(legacy["schema"], 2)
        self.assertEqual(current["schema"], 3)
        self.assertEqual(current["snapshot"], legacy["snapshot"])
        self.assertEqual(current["publicationId"], legacy["publicationId"])
        self.assertEqual(current["summary"]["counts"], data["summary"])
        self.assertEqual(current["summary"]["rowIds"], data["summaryRowIds"])
        self.assertEqual(
            [
                {
                    "id": row["id"],
                    "key": row["keyText"],
                    "context": row["contextText"],
                    "source": row["source"]["kind"],
                    "setIn": row["setInText"],
                    "status": row["status"],
                }
                for row in current["rows"]
            ],
            data["rowLabels"],
        )
        for kind, expected in data["groups"].items():
            self.assertEqual(
                [
                    {name: group[name] for name in ("identity", "title", "device", "rowIds")}
                    for group in current["groupings"][kind.lower()]
                ],
                expected,
            )

    def test_new_publication_is_versioned_and_legacy_commits_last(self):
        result = sample_result()
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            order = []

            def validate():
                order.append((root / projection_publication.EXPORT).exists())

            projection_publication.publish_pair(
                root, result, "Example", 1, validate=validate, save="Example.ess"
            )
            self.assertEqual(order, [False, True])
            current = json.loads((root / projection_publication.EXPORT).read_text(encoding="utf-8"))
            legacy = json.loads((root / viewer.EXPORT).read_text(encoding="utf-8"))
            self.assertEqual(current["publicationId"], legacy["publicationId"])
            self.assertEqual(current["snapshot"], legacy["snapshot"])

    def test_interrupted_pair_does_not_relabel_old_legacy_snapshot(self):
        result = sample_result()
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            projection_publication.publish_pair(root, result, "Example", 1, save="Example.ess")
            legacy_path = root / viewer.EXPORT
            old = legacy_path.read_bytes()
            calls = 0

            def validate():
                nonlocal calls
                calls += 1
                if calls == 2:
                    raise ValueError("Profile changed")

            with self.assertRaisesRegex(ValueError, "Profile changed"):
                projection_publication.publish_pair(
                    root, result, "Other profile", 2, validate=validate, save="Example.ess"
                )
            self.assertEqual(old, legacy_path.read_bytes())
            current = json.loads((root / projection_publication.EXPORT).read_text(encoding="utf-8"))
            legacy = json.loads(old)
            self.assertNotEqual(current["publicationId"], legacy["publicationId"])
            self.assertEqual(current["generation"], 2)
            # The reader uses the still-valid committed legacy snapshot.

    def test_rollback_exporter_keeps_legacy_compatible(self):
        result = sample_result()
        legacy, current = projection_publication.publication_pair(
            result, "Example", 1, save="Example.ess"
        )
        downgraded = viewer.payload(result, "Example", save="Example.ess")
        self.assertEqual(legacy["schema"], downgraded["schema"])
        self.assertNotIn("publicationId", downgraded)
        self.assertEqual(current["snapshot"], downgraded["snapshot"])

    def test_pair_preserves_opted_in_assumed_findings_and_legacy_coverage(self):
        rows = [
            bind(1, 30, mod="Confirmed"),
            bind(2, 30, mod="Default", status=BindStatus.PLUGIN_DEFAULT),
        ]
        findings = conflicts.find(rows)
        result = ScanResult(rows, findings, conflicts.by_bind(findings))
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            projection_publication.publish_pair(root, result, "Example", 1, assume_defaults=True)
            current = json.loads((root / projection_publication.EXPORT).read_text(encoding="utf-8"))
            legacy = json.loads((root / viewer.EXPORT).read_text(encoding="utf-8"))
        self.assertTrue(current["assumeDefaults"])
        self.assertEqual(current["summary"]["counts"]["assumed"], 1)
        self.assertEqual(current["summary"]["rowIds"]["assumed"], [1, 2])
        self.assertEqual(current["snapshot"], legacy["snapshot"])
        self.assertEqual(legacy["snapshot"]["coverage"]["active"], 1)
