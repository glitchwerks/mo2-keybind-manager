"""Run the offscreen release checklist and write Markdown evidence (#79)."""

import inspect
import os
import subprocess
import unittest
from pathlib import Path

from tools.package_plugin import plugin_version

# A scenario can prove several IDs. Every named dependency must pass.
TESTS = {
    "test_release_start_and_restore": (1, 2, 3, 24, 25),
    "test_pills_match_the_mockup": (3,),
    "test_release_categories": (4, 5, 6, 7),
    "test_summary_buttons_switch_clear_and_preserve_totals": (4, 5, 6, 7),
    "test_checked_summary_keeps_label_space_and_highlight_under_host_theme": (4, 5, 6, 7),
    "test_key_column_fits_long_chords_and_codes_even_after_filtering": (5, 6),
    "test_release_rendered_key_cells": (5, 6),
    "test_grouped_key_cells_render_only_modifiers_and_special_statuses": (5, 6),
    "test_default_width_keeps_long_keys_and_readable_text_columns": (5, 6),
    "test_release_owner_across_contexts": (12, 14, 18),
    "test_release_mod_labels_clear_checkboxes": (12,),
    "test_release_home_filters": (5, 8, 9),
    "test_summary_filter_intersects_other_filters_and_survives_rescan": (8, 9),
    "test_release_two_owners": (10, 11, 12, 13, 14, 15),
    "test_release_global_pairs": (16, 17, 18, 19),
    "test_release_three_owners": (20,),
    "test_release_assumed_overlap": (21, 22, 23),
    "test_assumed_conflicts_follow_saved_key_and_preserve_confirmed_counts": (21, 23),
    "test_sidebar_bulk_actions_keep_selection_hidden_contexts_and_filters": ("1.4-tree",),
    "test_viewer_search_previews_uses_and_reservations_before_selection": ("1.4-viewer",),
    "test_viewer_capture_rejects_combinations_and_never_saves_implicitly": ("1.4-viewer",),
    "test_viewer_key_picker_checks_hidden_rows_and_requires_explicit_save": ("1.4-viewer",),
    "test_the_scope_tree_is_opt_in_and_opens_from_add_filter": ("113-unified-ui",),
    "test_scope_pin_and_unpin_buttons_restore_the_same_tree": ("113-unified-ui",),
    "test_clear_filters_keeps_visibility_grouping_and_assumptions": ("113-unified-ui",),
    "test_visibility_restore_is_separate_from_browsing": ("113-unified-ui",),
    "test_inspector_can_collapse_and_restore_selected_binding": ("113-unified-ui",),
}

FULL = range(4, 21)
EXTRA = ("1.4-tree", "1.4-viewer", "113-unified-ui")
GROUPS = {
    26: range(4, 10),
    27: (*range(10, 16), 20, 24, 25),
    28: (*range(16, 20), 21, 22, 23, *EXTRA),
}


class Evidence(unittest.TextTestResult):
    """Only explicit successes count. A skipped subtest can hide a gap."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.outcomes = {}

    def addSuccess(self, test):
        super().addSuccess(test)
        self.outcomes[test.id().split(".")[-1]] = ("pass", "")


def run(case: type[unittest.TestCase], names) -> tuple[dict, bool]:
    """Run each available scenario once, retaining skipped and failed steps."""
    suite = unittest.TestSuite(case(n) for n in names if hasattr(case, n))
    result = unittest.TextTestRunner(resultclass=Evidence, verbosity=2).run(suite)
    outcomes = result.outcomes
    for test, reason in result.skipped:
        parent = getattr(test, "test_case", test)
        outcomes[parent.id().split(".")[-1]] = ("skip", reason)
    for test, trace in result.failures + result.errors:
        parent = getattr(test, "test_case", test)
        name = parent.id().split(".")[-1]
        previous = outcomes.get(name, ("", ""))[1]
        message = trace.strip().splitlines()[-1]
        if parent is not test:
            message = f"{test.id()[len(parent.id()) :].strip()} {message}"
        outcomes[name] = ("fail", " / ".join(filter(None, (previous, message))))
    ok = result.wasSuccessful() and all(outcomes.get(name) == ("pass", "") for name in names)
    return outcomes, ok


def _status(states):
    """Roll up dependencies without turning a missing check into a pass."""
    return next(
        (s for s in ("fail", "not run", "skip") if s in states), "pass" if states else "not run"
    )


def report(version: str, commit: str, results: dict, locations=None) -> tuple[str, bool]:
    """Return tracker-ready Markdown and whether all scripts passed."""
    url = f"https://github.com/glitchwerks/mo2-keybind-manager/blob/{commit}"
    locations = locations or {}
    labels = {name: f"T{i:02}" for i, name in enumerate(TESTS, 1)}
    rows = {}
    evidence = {}
    covered = 0
    for check in (*range(1, 26), *EXTRA):
        names = [n for n, ids in TESTS.items() if check in ids]
        states = [results.get(n, ("not run", ""))[0] for n in names]
        if check in FULL and states and all(s in ("pass", "fail") for s in states):
            covered += 1
        rows[check] = _status(states)
        evidence[check] = ", ".join(f"[{labels[n]}](#{labels[n].lower()})" for n in names)
    for check, ids in GROUPS.items():
        rows[check] = _status([rows[i] for i in ids])
        evidence[check] = "Review " + ", ".join(map(str, ids))
    rows[29] = rows[30] = "not run"
    evidence[29] = "Live restoration unverified. Any difference blocks release."
    evidence[30] = "Maintainer to record build, results and blockers in tracker."
    passed = sum(rows[i] == "pass" for i in FULL)
    counts = ", ".join(
        f"{sum(rows[i] == s for i in range(1, 31))} {s}"
        for s in ("pass", "fail", "skip", "not run")
    )
    blockers = [str(i) for i in (*range(1, 26), *EXTRA) if rows[i] != "pass"]
    restoration = _status([rows[24], rows[25]])
    lines = [
        f"## UI release checks · {version} · `{commit}`",
        "",
        f"Full checks 04–20 — {covered}/17 covered, {passed}/17 passed.",
        f"Checklist including summaries — {counts}.",
        "Script blockers — " + (", ".join(blockers) or "none") + ".",
        "",
        f"Synthetic settings restoration (24–25) — {restoration}.",
        "Live checks and release approval pending.",
        "See [#79](https://github.com/glitchwerks/mo2-keybind-manager/issues/79) "
        "for the expected behavior of each ID.",
        "",
        "Verify MO2 instance, profile, title, warnings and baseline (01–03).",
        "Check the profile’s actual save and sources (21–23).",
        "Restore settings even on failure and compare on reopen (24–25, 29).",
        "Review 26–28 with live exceptions. Confirm Skyrim launch, shortcut,",
        "export and return to gameplay separately for the 1.4 viewer.",
        "",
        "| ID | Script result | Evidence or outstanding work |",
        "| --- | --- | --- |",
    ]
    for i in range(1, 31):
        lines.append(f"| {i:02} | {rows[i]} | {evidence[i]} |")
    lines.extend(["", "### Additional feature checks", ""])
    for i in EXTRA:
        lines.append(f"- {i} — {rows[i]} — {evidence[i]}")
    lines.extend(["", "### Test evidence", ""])
    for name in TESTS:
        status, reason = results.get(name, ("not run", "test missing or aborted"))
        detail = " ".join(reason.split()).replace("|", r"\|")
        anchor = locations.get(name, "")
        lines.append(f"#### {labels[name]}")
        link = f"[{name}]({url}/tests/test_dialog.py{anchor})"
        lines.append(f"{link} — {status} {detail}".rstrip())
        lines.append("")
    return "\n".join(lines), not blockers


def main() -> int:
    """Require offscreen Qt and publish the same evidence locally and in CI."""
    os.environ["QT_QPA_PLATFORM"] = "offscreen"
    os.environ["REQUIRE_QT"] = "1"
    from tests.test_dialog import TestDialog

    commit = subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip()
    results, ok = run(TestDialog, TESTS)
    locations = {
        name: f"#L{inspect.getsourcelines(getattr(TestDialog, name))[1]}"
        for name in TESTS
        if hasattr(TestDialog, name)
    }
    markdown, complete = report(plugin_version(), commit, results, locations)
    path = Path("dist/ui-release.md")
    path.parent.mkdir(exist_ok=True)
    path.write_text(markdown, encoding="utf-8")
    if summary := os.getenv("GITHUB_STEP_SUMMARY"):
        with open(summary, "a", encoding="utf-8") as output:
            output.write(markdown)
    print("\n".join(markdown.split("\n\n")[1:3]))
    print(f"Report: {path}")
    return 0 if ok and complete else 1


if __name__ == "__main__":
    raise SystemExit(main())
