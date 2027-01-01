"""Measure synthetic v1.8/shared browsing parity before the v2 cutover.

The corpus and data are committed test fixtures. Timings cover named model
operations only, and do not qualify renderer, actual MO2 or Skyrim latency.
"""

from __future__ import annotations

import argparse
import json
import platform
import subprocess
from collections.abc import Callable
from dataclasses import asdict
from pathlib import Path
from statistics import median
from time import perf_counter_ns
from typing import TypeVar
from unittest.mock import patch

from keybind_manager import projection, projection_publication, scanner, view, viewer
from keybind_manager.model import Keybind, ScanResult
from keybind_manager.snapshot import capture
from keybind_manager.vfs import DirVfs
from tests.test_golden import GOLDEN_DIR, GOLDEN_JSON
from tests.test_projection_publication import CORPUS, sample_result

ROOT = Path(__file__).resolve().parents[1]
NODE_HARNESS = Path(__file__).with_suffix(".cjs")
LEGACY_FILES = (
    "keybind_manager/view.py",
    "keybind_manager/query.py",
    "keybind_manager/scanner.py",
    "keybind_manager/model.py",
    "keybind_manager/conflicts.py",
    "keybind_manager/keycodes.py",
    "keybind_manager/snapshot.py",
    "keybind_manager/vfs.py",
)
T = TypeVar("T")


def timed(operation: Callable[[], T], iterations: int) -> tuple[T, float]:
    """Warm up once, then return the last result and median milliseconds."""
    if iterations < 1:
        raise ValueError("Iterations must be positive")
    result = operation()
    durations = []
    for _ in range(iterations):
        start = perf_counter_ns()
        result = operation()
        durations.append((perf_counter_ns() - start) / 1_000_000)
    return result, round(median(durations), 6)


def _groups(rows: list[Keybind], shown: ScanResult, by: str) -> list[dict]:
    return [
        {
            "identity": list(group.identity),
            "title": group.title,
            "device": group.device,
            "rowIds": [row.id for row in group.binds],
        }
        for group in view.group(rows, shown, by)
    ]


def python_browse(shown: ScanResult, cases: list[dict]) -> dict:
    """Calculate row/facet/group results directly with the legacy Python view."""
    measured = []
    for case in cases:
        arguments = case["filter"]
        flt = view.Filter(
            **{
                key: frozenset(value) if isinstance(value, list) else value
                for key, value in arguments.items()
            }
        )
        rows = [row for row in shown.binds if flt.accepts(row, shown)]
        measured.append(
            {
                "name": case["name"],
                "filter": arguments,
                "rowIds": sorted(row.id for row in rows),
                "deviceCounts": dict(view.device_counts(shown.binds, flt, shown)),
                "sourceCounts": dict(view.source_counts(shown.binds, flt, shown)),
                "setInCounts": dict(view.set_in_counts(shown.binds, flt, shown)),
                "modifierCounts": dict(view.modifier_counts(shown.binds, flt, shown)),
                "keyCounts": dict(view.key_counts(shown.binds, flt, shown)),
                "keyGroupCounts": [
                    {"label": group, "count": count, "keys": dict(keys)}
                    for group, count, keys in view.grouped_key_counts(shown.binds, flt, shown)
                ],
                "groups": _groups(rows, shown, "Key"),
            }
        )
    summary, members = scanner.summary_with_rows(shown)
    return {
        "cases": measured,
        "summary": {
            "counts": {**asdict(summary), "assumed": 0},
            "rowIds": {**{key: sorted(ids) for key, ids in members.items()}, "assumed": []},
        },
        "findings": [
            {"severity": item.severity.name, "ignored": item.ignored, "rowIds": list(item.bind_ids)}
            for item in shown.findings
        ],
        "groups": {by: _groups(shown.binds, shown, by) for by in ("Key", "Mod")},
        "rowLabels": [
            {
                "id": row.id,
                "key": view.key_text(row),
                "context": view.context_text(row),
                "source": row.source.kind,
                "setIn": view.set_in_text(row),
                "status": row.status.value,
            }
            for row in shown.binds
        ],
    }


def _differences(expected: dict, actual: dict) -> list[str]:
    differences = []
    expected_cases = expected["cases"]
    actual_cases = actual["cases"]
    if [case["name"] for case in expected_cases] != [case["name"] for case in actual_cases]:
        differences.append("cases:order-or-membership")
    actual_by_name = {case["name"]: case for case in actual_cases}
    for case in expected_cases:
        result = actual_by_name.get(case["name"], {})
        for name, value in case.items():
            if result.get(name) != value:
                differences.append(f"case:{case['name']}:{name}")
    for name in ("summary", "findings", "groups", "rowLabels"):
        if expected[name] != actual.get(name):
            differences.append(name)
    return differences


def frozen_differences(fixture: dict, actual: dict) -> list[str]:
    """Compare covered semantics against the committed v1.8 benchmark corpus."""
    expected = {
        "cases": fixture["cases"],
        "summary": {"counts": fixture["summary"], "rowIds": fixture["summaryRowIds"]},
        "findings": [
            {name: item[name] for name in ("severity", "ignored", "rowIds")}
            for item in fixture["projection"]["findings"]
        ],
        "groups": fixture["groups"],
        "rowLabels": fixture["rowLabels"],
    }
    return _differences(expected, actual)


def engine_differences(legacy: dict, shared: dict) -> list[str]:
    """Compare fresh engine results including filtered key-group membership."""
    return _differences(legacy, shared)


def _node_measurement(fixture: dict, iterations: int, node: str) -> dict:
    response = subprocess.run(
        [node, str(NODE_HARNESS), str(iterations)],
        input=json.dumps(fixture, ensure_ascii=True),
        capture_output=True,
        encoding="utf-8",
        cwd=ROOT,
        timeout=120,
        check=True,
    )
    return json.loads(response.stdout)


def _serialized_size(value: dict) -> int:
    # Match viewer.publish's JSON options and UTF-8 encoding.
    return len(json.dumps(value, ensure_ascii=False).encode("utf-8"))


def _git_reference() -> dict:
    def git(*args: str) -> subprocess.CompletedProcess:
        return subprocess.run(["git", *args], cwd=ROOT, capture_output=True, text=True, check=False)

    head = git("rev-parse", "HEAD")
    status = git("status", "--porcelain")
    tag = git("rev-parse", "--verify", "v1.8.0^{commit}")
    equality = None
    if tag.returncode == 0:
        result = git("diff", "--quiet", "v1.8.0", "--", *LEGACY_FILES)
        if result.returncode in (0, 1):
            equality = result.returncode == 0
    return {
        "head": head.stdout.strip() if head.returncode == 0 else None,
        "worktree_dirty": bool(status.stdout.strip()) if status.returncode == 0 else None,
        "legacy_tag": "v1.8.0",
        "legacy_commit": tag.stdout.strip() if tag.returncode == 0 else None,
        "legacy_semantic_files_identical": equality,
        "legacy_semantic_files_compared": list(LEGACY_FILES),
    }


def build_report(iterations: int, node: str = "node") -> dict:
    """Recreate the frozen fixture and compare both actual browsing engines."""
    fixture = json.loads(CORPUS.read_text(encoding="utf-8"))
    # The synthetic corpus pins US labels, independently of Windows input locale.
    with patch("keybind_manager.keycodes._windows_name", return_value=None):
        snap, capture_ms = timed(lambda: capture(DirVfs(GOLDEN_DIR)), iterations)
        golden, scan_ms = timed(lambda: scanner.scan(snap), iterations)
        golden_matches = scanner.to_json(golden) == json.loads(
            Path(GOLDEN_JSON).read_text(encoding="utf-8")
        )
        result = sample_result()
        hidden = {"Hidden example"}
        shown = view.visible(result, hidden)
        legacy, legacy_ms = timed(
            lambda: viewer.payload(result, "Synthetic profile", hidden, save="Example.ess"),
            iterations,
        )
        current, projection_ms = timed(
            lambda: projection.payload(
                result, "Synthetic profile", 7, hidden=hidden, save="Example.ess"
            ),
            iterations,
        )
        pair, pair_ms = timed(
            lambda: projection_publication.publication_pair(
                result, "Synthetic profile", 7, hidden=hidden, save="Example.ess"
            ),
            iterations,
        )
        py, python_ms = timed(lambda: python_browse(shown, fixture["cases"]), iterations)

    # Identity and time are regenerated on each actual publication. Normalize
    # only those fields when checking against the deterministic frozen corpus.
    paired_legacy, paired_current = pair
    normalized = []
    for data, name in ((paired_legacy, "legacy"), (paired_current, "projection")):
        normalized.append(
            {
                **data,
                "generatedUtc": fixture[name]["generatedUtc"],
                "publicationId": fixture[name]["publicationId"],
            }
        )
    node_result = _node_measurement({**fixture, "projection": paired_current}, iterations, node)
    shared = node_result["results"]
    python_drift = frozen_differences(fixture, py)
    shared_drift = frozen_differences(fixture, shared)
    engines_drift = engine_differences(py, shared)
    frozen_pair_matches = normalized == [fixture["legacy"], fixture["projection"]]
    passed = (
        golden_matches
        and frozen_pair_matches
        and not (python_drift or shared_drift or engines_drift)
    )
    return {
        "passed": passed,
        "reference": _git_reference(),
        "data": {
            "golden_fixture": "tests/fixtures/golden",
            "golden_rows": len(golden.binds),
            "browse_corpus": "tests/fixtures/shared_projection.json",
            "visible_rows": len(shown.binds),
            "hidden_rows": len(result.binds) - len(shown.binds),
            "active_rows": paired_current["snapshot"]["coverage"]["active"],
            "filter_cases": len(fixture["cases"]),
        },
        "parity": {
            "snapshot_scan_matches_golden": golden_matches,
            "paired_publication_matches_frozen": frozen_pair_matches,
            "python_vs_frozen_differences": python_drift,
            "shared_vs_frozen_differences": shared_drift,
            "python_vs_shared_differences": engines_drift,
            "python": py,
            "shared": shared,
        },
        "payload_utf8_bytes": {
            "legacy_schema2": _serialized_size(legacy),
            "shared_schema3": _serialized_size(current),
            "paired_schema2": _serialized_size(paired_legacy),
            "paired_schema3": _serialized_size(paired_current),
            "paired_total": _serialized_size(paired_legacy) + _serialized_size(paired_current),
        },
        "timing": {
            "method": "one untimed warm-up, median of measured repetitions, milliseconds",
            "iterations": iterations,
            "scope": "local synthetic model operations only; no open/render or live host latency",
            "golden_capture_DirVfs_ms": capture_ms,
            "golden_scan_captured_snapshot_ms": scan_ms,
            "synthetic_legacy_payload_ms": legacy_ms,
            "synthetic_shared_projection_ms": projection_ms,
            "synthetic_paired_publication_build_ms": pair_ms,
            "legacy_python_browse_report_batch_ms": python_ms,
            "shared_node_browse_report_batch_ms": node_result["median_ms"],
            "python_version": platform.python_version(),
            "node_version": node_result["node_version"],
            "browse_batch": (
                "all filter cases with selected rows, marginal counts and key groups; "
                "default key/mod groups, summary, findings and labels. Shared project also "
                "computes scope, finding facets and selection, so timings describe each "
                "measured operation rather than equal-cost microbenchmarks."
            ),
        },
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--iterations", type=int, default=20)
    parser.add_argument("--node", default="node", help="Node.js executable")
    args = parser.parse_args()
    if args.iterations < 1:
        parser.error("--iterations must be positive")
    report = build_report(args.iterations, args.node)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with args.output.open("x", encoding="utf-8") as handle:
        json.dump(report, handle, ensure_ascii=False, indent=2)
        handle.write("\n")
    print(f"Synthetic cutover parity: {'PASS' if report['passed'] else 'FAIL'} · {args.output}")
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
