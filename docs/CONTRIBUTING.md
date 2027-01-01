# Contributing

This guide defines the working agreements for contributors and coding agents.
Update it here when a convention changes. For local deployment and manual
checks in MO2, see [Development](../README.md#development).

## Sanitizing GitHub content

Before publishing, review issue, PR and review titles and descriptions, all
comments, committed content, and attached or linked evidence. Keep personal
modlist names, installed mod lists, mod order, load order and priorities, and
named per-mod observations from personal setups out of GitHub. Also remove MO2
instance and profile identifiers, save names and identifiers, personal key
assignments, local file paths, and identifying details in logs, screenshots,
exports and other test artifacts. Keep raw evidence local.

Public mod and plugin names, published defaults and other public compatibility
information are allowed when relevant to the work. Use generic or synthetic
reproductions, relative configuration paths and synthetic or published example
bind values that preserve the format. Report anonymized aggregate test outcomes,
including pass/fail results, counts and coverage, and preserve technical
findings without linking them to a personal setup.

## Planning work

Search open issues first. Create one issue with a verifiable outcome and get
agreement before implementing it. Choose the matching [issue form](../.github/ISSUE_TEMPLATE).
Blank issues are disabled. Each form sets GitHub's native Type.

| Form | Type | Use when |
| --- | --- | --- |
| Bug report | Bug | The plugin crashes, misreads a file, or shows a wrong bind or conflict. |
| Feature request | Feature | You want new behavior in the dialog, scan or viewer. |
| Parser / rule request | Feature | A mod or SKSE plugin source needs support. Give the public mod name and link, relative configuration path, and synthetic or published example bind lines. Use Bug if existing support regresses. |
| Task | Task | Maintenance such as CI, releases, refactoring or documentation. |

Use a parent Feature issue for a larger outcome spanning independent deliveries.
Use Feature sub-issues for independently verifiable stories and Task or Bug
sub-issues for separately tracked work. Keep implementation steps in the
delivery issue's checklist if they can be completed and verified together.
Prefer one level of children unless independent ownership or scheduling needs
another level.

Use GitHub's [sub-issue relationships](https://docs.github.com/en/issues/tracking-your-work-with-issues/using-issues/adding-sub-issues)
to link children, and [Blocked by dependencies](https://docs.github.com/en/issues/tracking-your-work-with-issues/using-issues/creating-issue-dependencies)
to sequence work. Record what must happen before work can resume for external
dependencies. The parent closes after its overall acceptance criteria and
remaining child scope have been verified or explicitly moved.

### Milestones

Create a [milestone](https://docs.github.com/en/issues/using-labels-and-milestones-to-track-work/about-milestones)
for an agreed release or coordinated initiative with a deliverable scope
and readiness criteria. Assign it to each independently tracked issue that
must ship. Leave grouping parents and linked PRs out of the milestone count
when their children own delivery. Leave unscheduled work in Backlog and set
a due date only for a real deadline. Before closing a milestone, verify
remaining scope and move deferred work explicitly.

## Triage and labels

Apply an `area:` label for each affected component using the
[label catalog](../.github/labels.json). Use native Type for classification and
native dependencies for blocking. Assign `area: parsers` to parser and rule
work, and add the other relevant areas when a change crosses components.

Use `needs-info` when waiting on the reporter and `needs verification` when
an issue still needs live MO2 or Skyrim validation. Record the missing
configuration, source, game phase or verification steps without identifying a
personal setup. Use `security` for hardening or sensitive data concerns and
`good first issue` for focused beginner work. PRs can use `needs-review` to
opt into CodeRabbit.
Historical type labels remain available for earlier PRs. Use native Duplicate
and Not planned statuses for issue resolutions.

Set the native single-select [Priority field](https://docs.github.com/en/issues/tracking-your-work-with-issues/using-issues/managing-issue-fields)
in the issue sidebar after triage. Leave untriaged priorities unset and
preserve existing choices unless reprioritization is requested.

| Priority | When to use it |
| --- | --- |
| Urgent | Exposure, data loss or a blocking failure that needs immediate action. |
| High | Important for the next release or blocks a critical deliverable. |
| Medium | Standard planned work. |
| Low | Work that can wait for capacity. |

### Draft PR workflow

Use the Issues board grouped by [Status](https://docs.github.com/en/issues/tracking-your-work-with-issues/learning-about-issues/about-issue-statuses)
and filter by milestone for a release. Prefer reviewing existing PRs before
starting more work. Limit active implementation to two issues per developer.

| Status | How to use it |
| --- | --- |
| Backlog | Unscheduled work or work awaiting prerequisites. New issues start here. |
| Todo | Committed, actionable work after checking dependencies. |
| In progress | Implementation has started. Linking a draft PR can advance a Backlog or Todo issue here. |
| In review | A linked PR is ready for review and can advance the issue here. |
| Done | All acceptance criteria are met. Closing as completed sets this status. |
| Not planned | Intentionally dropped scope with a recorded reason. |
| Duplicate | Link to the canonical issue and resolve the duplicate. |

If active work stalls, preserve its current stage and record the dependency
using Blocked by. Reassess downstream issues when their blockers close.
Automatic status transitions require the person linking or changing the PR
to have permission to choose the issue's status. Contributors without that
permission should ask a maintainer to update the status if it does not change.

1. On the first push, open a draft PR against the intended base branch.
   Use `Closes #N` for an issue the merge will complete. Verify the link in
   the Development sidebar and check that the issue is In progress.
2. Use `Refs #N` for a parent, partial deliverable or outstanding live
   verification. Update status manually when a reference does not link
   the PR to the delivery issue.
3. Run the [checks](#testing), complete the PR template and mark it ready
   for review. Verify the delivery issue is In review and update the status
   manually or ask a maintainer if GitHub leaves it unchanged. Convert back to
   draft when more implementation is needed.
4. After merge, verify completed delivery issues closed on the default
   branch. For outstanding live checks, retain In progress and
   `needs verification`, and record the required access and acceptance
   checks. Remove the label and close the issue after successful verification.

## Branches and commits

Start independent work on a short-lived branch from an up-to-date `main`. Use `<type>/<short-name>`
with `fix`, `feat`, `docs` or `chore`, for example `fix/ini-bom`. Work in a
separate Git worktree under `.worktrees/<branch-name>`. For coordinated
release work, follow the tracker’s base branch and PR targets. For example,
[#53](https://github.com/glitchwerks/mo2-keybind-manager/issues/53) targets
`feature-1.4.0` for its four feature PRs.

Keep each commit focused. Use a short, imperative subject with a type prefix
and the issue number, for example `test: exercise dialog shortcuts (#58)`.

## Coding conventions

Start with the [architecture overview](design/README.md) and read the relevant
design notes before changing behavior.
Follow the surrounding code's naming and formatting.

### Python standards

- Target Python 3.11, the oldest version tested in CI and the supported MO2
  compatibility baseline. Use four spaces for indentation, double quotes and
  a 100-character formatting width.
- Use `snake_case` for functions and variables, `PascalCase` for classes
  and `UPPER_SNAKE_CASE` for constants. Add type hints to public interfaces
  and document non-obvious behavior.
- Group imports into standard library, third-party and local imports. Keep
  imports at the top of a module unless initialization or an optional
  dependency requires them elsewhere.
- [Ruff](https://docs.astral.sh/ruff/) checks imports, selected pycodestyle
  errors and Pyflakes diagnostics using `ruff.toml`. It also formats Python
  files. Keep any necessary lint suppression narrow and explain its reason.
- Use only the standard library in the Python core. Keep MO2 and Qt imports
  in the plugin entry points and UI.

### Project conventions

- Read mod files through the VFS. Capture MO2 data on the UI thread and pass
  the snapshot to the worker. If a parser needs a new folder or root file,
  update [snapshot.py](../keybind_manager/snapshot.py) and its
  [tests](../tests/test_snapshot.py).
- Report malformed mod files as warnings so the rest of the scan can finish.
  Use explicit SKSE key rules. Cover each new rule in
  [test_skse_rules.py](../tests/test_skse_rules.py) and each new context
  entry in [test_scanner.py](../tests/test_scanner.py).
- For [quest defaults](../README.md#adding-a-plugin-default), check the winning
  record and how a save or explicit clear affects the same control. For
  [behavior handlers](../README.md#adding-a-mod-behavior-handler), test
  detection, missing data and the effect on existing rows.
- In the [shared viewer](../keybind_manager/assets/viewer/unified.js), use
  `camelCase` for functions and variables. Keep filtering and key matching
  testable in Node without a running game.

## Testing

Add tests for new behavior and a regression case for each bug fix. Use
synthetic fixtures. Never commit real mod files, saves or Bethesda assets.

Before pushing, run both suites from the repository root in Bash. Use Node.js
20+ and an active Python environment with PyQt6 installed. If you use uv,
install PyQt6 with `uv pip install PyQt6`. In a linked worktree, activate the
project environment first and run the commands from that worktree.

Install the pinned Ruff version into the active development environment:

```bash
uv pip install -r requirements-dev.txt
python -m ruff check .
python -m ruff format --check .
```

Use `python -m ruff check --fix .` for safe lint fixes and
`python -m ruff format .` to format. Review the changes before committing.
The **Python quality** CI job runs the same two checks.

```bash
REQUIRE_QT=1 QT_QPA_PLATFORM=offscreen python -m unittest discover -s tests -t . -v
node --test tests/viewer.test.cjs
node --test tests/browse-model.test.cjs
node --test tests/shared-browse-dom.test.cjs
```

The shared browsing DOM suite requires Node.js 22+ and a Chromium browser.
Set `KEYBIND_CHROME` to the path of Chrome or Chromium if it is not found
automatically. The same DOM scenarios are available in the synthetic host
review document. See [shared browsing verification](design/shared-browsing.md)
for the desktop and game checks.

The [Tests workflow](../.github/workflows/test.yml) runs Python 3.11 through
3.13 with offscreen Qt on pushes and pull requests. The 3.11 job pins both
PyQt6 and Qt to 6.7.1 for [#85](https://github.com/glitchwerks/mo2-keybind-manager/issues/85).
The other jobs use current PyQt6 releases. CI runs the viewer suite
once on Node.js 22. Setting `REQUIRE_QT=1` makes a missing PyQt6 installation
fail the run instead of skipping dialog tests.

- For UI changes, exercise visible controls and verify the result. See
  [Testing dialog interactions](../README.md#testing-dialog-interactions).
- If scan output changes intentionally, [regenerate the golden scan](../README.md#fixtures-and-packaging)
  and review the diff before committing it.
- For dialog or parser changes, [check in MO2](../README.md#checking-in-mo2).

## Pull requests

- Open one delivery PR per issue using the [draft PR workflow](#draft-pr-workflow).
  Use the [PR checklist](../.github/pull_request_template.md) or one of the
  [specialized templates](../.github/PULL_REQUEST_TEMPLATE). Use `Closes #N`
  only when merging completes that issue and repeat the keyword for each
  completed issue. Use `Refs #N` for partial work and parents.
- Describe user impact, verification results, any remaining live checks
  and rollout or rollback steps. Record "None" when rollout is unnecessary.
- Report which [checks](#testing) you ran, their results and any checks you
  could not run.
- Check titles, descriptions, comments, reviews, committed content, and
  attached or linked evidence against the
  [sanitization guidance](#sanitizing-github-content) before posting.
- Update the relevant design notes when behavior changes and the README when
  setup, usage, builds or development steps change.
- Add user-visible changes under `[Unreleased]` in the [changelog](../CHANGELOG.md).
  Skip this for documentation-only and internal changes.
- Check review feedback, resolve review conversations and wait for all
  required checks on the latest commit. Keep `main` releasable by merging
  through a PR with a merge commit.

### Repository settings

The [main ruleset](../.github/rulesets/main.json) requires a PR, an
up-to-date branch, passing Python quality and all three versioned unittest
jobs, and resolved review conversations. The single-maintainer configuration
requires zero approvals. Revisit the approval count when a second reviewer
is active. GitHub deletes eligible source branches after merge.

Keep the [label catalog](../.github/labels.json) and ruleset version-controlled.
A file change alone does not update GitHub. A repository administrator must
apply the corresponding live label and ruleset changes and verify the
result. Keep required check names synchronized with the Tests workflow.
Native issue Type and Priority fields are managed in organization settings,
and Status is managed by GitHub's issue lifecycle. Use the existing native
fields and verify their availability when updating the workflow.

### CodeRabbit review (`needs-review`)

CodeRabbit does not review PRs by default. It reviews only a PR labeled `needs-review`, and only the PR as opened: later pushes are not re-reviewed. Reviews are rate-limited, so spend them where they pay off. Apply the label when opening the PR; adding it after later pushes buys little.

| Apply `needs-review` | Skip it |
| --- | --- |
| Behavior or contract change in code: `parsers/`, `conflicts.py`, `scanner.py`, `snapshot.py`, `vfs.py`, `keycodes.py`, `rules/*.json` | Docs-only, always (`docs/`, `README.md`, `CHANGELOG.md`) |
| CI workflows, `tools/`, release packaging | Small, behavior-preserving change: refactor, comment, test-only |
| UI changes that touch threading (`ScanWorker`, `snapshot.py` capture) | Single-file fix under ~150 lines |
| Large or cross-cutting diff, new dependency | |

If signals disagree, any "apply" row wins. When CodeRabbit requests changes, fix or resolve every comment, nits included: its verdict does not clear until all are addressed, and it will not re-scan to notice.

## Releases

Versions follow [SemVer](https://semver.org/spec/v2.0.0.html).

1. Open a `chore/release-X.Y.Z` PR. Set `VERSION` in [plugin_tools.py](../keybind_manager/plugin_tools.py), update versioned examples in the README and move the `[Unreleased]` entries under `## [X.Y.Z] - YYYY-MM-DD`.
2. Before merging, [review UI automation candidates](#review-ui-automation-candidates), [check release evidence](#check-release-evidence) and record the outcome in the release tracker or PR.
3. After it merges, check out the merge commit on `main`. Run `git tag vX.Y.Z` then `git push origin vX.Y.Z`.
4. From the tagged commit, run `python tools/package_plugin.py` to build `dist/keybind-manager-X.Y.Z.zip`. This plugin already includes the exporter.
5. When shipping the optional viewer, run `python tools/package_viewer.py` to build `dist/keybind-viewer-magelight-<version>.zip`. The viewer has its own version in the [manifest](../Magelight/KeybindManager/manifest.json). The script also creates a stamped exporter ZIP and a browser preview for [local testing](design/in-game-keybind-viewer.md).
6. From the tagged commit, run `python -m tools.package_support` to build `dist/keybind-manager-support-X.Y.Z.zip`. This source-only preparation tool uses pinned vendor inputs and local MO2 runtime files. Attach the source tool ZIP. Keep generated vendor support ZIPs and renderer caches local.
7. Create a GitHub Release for the tag. Use that version's changelog section as the notes. Attach the plugin ZIP, support preparation tool ZIP and, if applicable, the Magelight viewer ZIP. See [v1.3.0](https://github.com/glitchwerks/mo2-keybind-manager/releases/tag/v1.3.0) for an example of release notes.

Use the same process for patch releases from `main`.

### Check release evidence

Run the [release UI checks](../README.md#release-ui-checks) against the
candidate commit. Link the workflow run or paste its summary into the
release tracker. Compare the IDs with [#79](https://github.com/glitchwerks/mo2-keybind-manager/issues/79).
Investigate missing coverage, failures, skips and layout blockers before
sign-off. Count a shared scenario against each dependent ID only when it
completed successfully.

Extract the source-only support preparation ZIP into an isolated folder and
prepare the matched local support for official MO2 2.5.0 and 2.5.2. Verify the
upstream SHA-256 inputs, the retained vendor source and license notices, and
that the distributed source ZIP contains only the expected source, instructions
and project license. Exercise actual installed candidate ZIPs with a newly
prepared renderer cache and its reuse. Keep the prepared runtime artifacts and
cache outside the release payload.

Run the [live MO2 workflow](../README.md#live-mo2-release-checks) against
the release candidate on the intended profile. The local command deploys
the plugin, launches MO2, selects the configured save, exercises the
installed dialog, verifies restored browsing preferences across repeated dialog
reopens within the same MO2 process using an isolated settings overlay, and
restores the previous installation. Check its exit status and report, including
cleanup and reopen verification. For actual MO2 process-restart persistence,
use `--plugin-zip` and `--restart-persistence` on an isolated portable installation.
The additional two launches check the real stored preferences across processes
and restore the starting INI. Use MO2 directly or Computer Use to inspect
warning details and cover any skipped profile cases. Record only
[sanitized results](#sanitizing-github-content) on GitHub. Keep the local report
out of Git and CI.

Record the detailed starting state and comparisons below locally, then
summarize the verification outcome on GitHub.

- **01–03** — Confirm the intended instance, profile and build. Record
  warnings, filters, hidden contexts, mod choices, grouping, assumed setting,
  selected save and viewer shortcut before changing anything. Establish
  totals with filters cleared and no save selected.
- **21–23** — Verify the actual profile's plugin defaults and saved source
  with a suitable local save. Record unavailable cases and their reasons.
- **24–25 and 29** — Even after failure, restore the starting choices and
  compare them on reopen. Reset transient filters and selections. Record
  differences as blockers. Cancel shortcut previews without saving.
- **26–28 and 30** — Review the scripted summaries alongside live findings.
  For viewer releases, verify launch, export profile and time, shortcut and
  return to gameplay in Skyrim. Record the build, results, exceptions,
  restoration and maintainer decision. Keep private paths and saves local.

### Review UI automation candidates

For every release, including patches, compare the changes since the previous
tag and the current release checklist with the [native dialog tests](../tests/test_native_controls.py)
and [shared browsing tests](../tests/shared-browse-dom.test.cjs).
Look for new or changed controls, regressions found during testing, repeated
manual steps, and checks that failed or were skipped. Revisit earlier deferrals.
Use [#79](https://github.com/glitchwerks/mo2-keybind-manager/issues/79) as a
starting point and update expectations when behavior changes.

Record the outcome for each candidate in the release tracker or PR.

- **Covered** — Link the test that exercises the behavior and the run that verified it.
- **Automatable** — Add a deterministic test or link a follow-up GitHub issue
  with the steps and expected result. Search existing issues first. Keep the
  [regression test requirement](#testing) for fixes in this release.
- **Live check** — Explain which MO2, profile or game behavior needs a live
  check. Record the result or the reason for skipping it and verify that
  any changed settings were restored.

When there are no new candidates, record **No new UI automation candidates**
and the scope reviewed. Keep automated and live results separate. For example,
the [1.5 live test run](https://github.com/glitchwerks/mo2-keybind-manager/issues/69)
skipped the three-owner conflict on the live profile even though the synthetic
test passed.
