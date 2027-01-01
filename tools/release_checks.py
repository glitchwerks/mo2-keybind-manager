"""Run the offscreen release checklist and write Markdown evidence (#79)."""

import inspect
import os
import subprocess
import unittest
from pathlib import Path

from tools.package_plugin import plugin_version

# A scenario can prove several IDs. Every named dependency must pass.
NATIVE_TESTS = {
    "test_native_title_geometry_and_settings_restore": (1, 2, 24, 25),
    "test_unavailable_save_directory_still_scans_and_displays_warning": (2,),
    "test_release_owner_across_contexts": (12, 14, 18),
    "test_release_mod_labels_clear_checkboxes": (12,),
    "test_native_visibility_keyboard_restore_and_round_trip": (24, 25, "113-unified-ui"),
    "test_release_two_owners": (10, 11, 12, 13, 14, 15),
    "test_release_global_pairs": (16, 17, 18, 19),
    "test_release_three_owners": (20,),
    "test_release_assumed_overlap": (21, 22, 23),
    "test_saved_assignment_and_clear_keep_winning_provenance": (21, 23),
    "test_assumed_defaults_publication_survives_launch_before_close": (21, 23),
    "test_viewer_search_previews_uses_and_reservations_before_selection": ("1.4-viewer",),
    "test_native_viewer_capture_rejects_chords_and_never_saves_implicitly": ("1.4-viewer",),
    "test_native_viewer_key_checks_hidden_rows_and_requires_explicit_save": ("1.4-viewer",),
    "test_native_context_overrides_reapply_round_trip_and_clear": (24, 25),
}
SHARED_TESTS = {
    "test_first_scan_projects_visible_rows_and_opaque_handles": (1, 2, 3),
    "test_browse_preferences_migrate_and_round_trip": (24, 25),
    "test_rescan_rejects_requests_until_async_reply": (9,),
    "test_native_save_picker_accept_cancel_clear_and_revision_check": (21, 22, 23, 24, 25),
    "test_visibility_changes_publish_new_generation_and_remove_hidden_handles": (
        12,
        14,
        "113-unified-ui",
    ),
}
BROWSER_TESTS = {
    "shared_browse_model": (4, 5, 6, 7, 8, "1.4-tree", "113-unified-ui"),
    "shared_browse_chromium": (3, 4, 5, 6, 7, 8, 9, "1.4-tree", "113-unified-ui"),
}
BROWSER_FILES = {
    "shared_browse_model": "tests/browse-model.test.cjs",
    "shared_browse_chromium": "tests/shared-browse-dom.test.cjs",
}
TESTS = {**NATIVE_TESTS, **SHARED_TESTS, **BROWSER_TESTS}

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
        location = locations.get(
            name,
            BROWSER_FILES.get(
                name,
                "tests/test_native_controls.py"
                if name in NATIVE_TESTS
                else "tests/test_shared_dialog.py",
            ),
        )
        lines.append(f"#### {labels[name]}")
        link = f"[{name}]({url}/{location})"
        lines.append(f"{link} — {status} {detail}".rstrip())
        lines.append("")
    return "\n".join(lines), not blockers


def run_browser(path: str) -> tuple[tuple[str, str], bool]:
    """Require an actual successful Node suite, including every viewport subtest."""
    try:
        result = subprocess.run(
            ["node", "--test", "--test-reporter=tap", path],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=240,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as error:
        return ("not run", str(error)), False
    print(result.stdout)
    if result.stderr:
        print(result.stderr)
    lines = result.stdout.splitlines()
    executed = any(line.startswith("# tests ") and int(line.split()[-1]) > 0 for line in lines)
    if result.returncode or not executed or "# fail 0" not in lines:
        return ("fail", f"Node suite exited {result.returncode}; see test output"), False
    if "# skipped 0" not in lines or "# cancelled 0" not in lines or "# todo 0" not in lines:
        return ("skip", "Browser suite did not complete every test"), False
    return ("pass", ""), True


def main() -> int:
    """Require offscreen Qt and publish the same evidence locally and in CI."""
    os.environ["QT_QPA_PLATFORM"] = "offscreen"
    os.environ["REQUIRE_QT"] = "1"
    from tests.test_native_controls import TestNativeControls
    from tests.test_shared_dialog import TestSharedDialog

    commit = subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip()
    results = {}
    locations = dict(BROWSER_FILES)
    ok = True
    for case, names in ((TestNativeControls, NATIVE_TESTS), (TestSharedDialog, SHARED_TESTS)):
        outcomes, passed = run(case, names)
        results.update(outcomes)
        ok &= passed
        for name in names:
            method = getattr(case, name, None)
            if method:
                source = Path(inspect.getsourcefile(method)).relative_to(Path.cwd()).as_posix()
                locations[name] = f"{source}#L{inspect.getsourcelines(method)[1]}"
    for name, path in BROWSER_FILES.items():
        results[name], passed = run_browser(path)
        ok &= passed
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
