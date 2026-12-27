# Contributing

This guide defines the working agreements for contributors and coding agents.
Update it here when a convention changes. For local deployment and manual
checks in MO2, see [Development](../README.md#development).

## Issues

Search open issues first. Track one problem per issue and use the matching
[issue template](../.github/ISSUE_TEMPLATE). Blank issues are disabled.

| Template | Use when |
| --- | --- |
| Bug report | The plugin crashes, misreads a file, or shows a wrong bind or conflict. |
| Feature request | You want new behavior in the dialog or scan. |
| Parser / rule request | A mod or SKSE plugin keybind source is missing or read wrong. Give the mod, a link, the config file path and example bind lines. Do not attach Bethesda or other copyrighted files. |
| Task | Maintenance such as CI, releases, refactoring or documentation. |

## Labels

Use one type label per issue. Order work by milestone or by judgment.
The Task template defaults to `chore`. Switch to `docs` for documentation alone.

| Label | Color | Meaning |
| --- | --- | --- |
| `bug` | `d73a4a` | Something is broken or wrong. |
| `enhancement` | `a2eeef` | New feature or improvement. |
| `docs` | `0075ca` | Documentation only. |
| `chore` | `cfd3d7` | CI, release, refactor, tooling. |
| `parser` | `5319e7` | A parser, `rules/*.json` entry, or SKSE keybind source. Combines with a type label. |
| `needs-info` | `fbca04` | Waiting on the reporter. |
| `needs-review` | `0e8a16` | PR only. See [CodeRabbit review](#coderabbit-review-needs-review). |
| `blocked` | `b60205` | Waiting on something outside this repo. |
| `good first issue` | `7057ff` | Small and well scoped. |
| `duplicate` | `cccccc` | Link to the existing issue and close the duplicate. |
| `wontfix` | `ffffff` | Explain why the request is out of scope and close it. |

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
- In the [Magelight viewer](../Magelight/KeybindManager/viewer.js), use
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
```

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

- Open one PR per issue. Use the [PR checklist](../.github/pull_request_template.md)
  and put `Closes #N` in the body. Repeat the keyword for each issue it closes.
- Report which [checks](#testing) you ran, their results and any checks you
  could not run.
- Update the relevant design notes when behavior changes and the README when
  setup, usage, builds or development steps change.
- Add user-visible changes under `[Unreleased]` in the [changelog](../CHANGELOG.md).
  Skip this for documentation-only and internal changes.
- Check review feedback and wait for the Tests workflow to pass on the latest
  commit. Keep `main` releasable by merging through a PR with a merge commit.
  Do not squash or rebase.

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
6. Create a GitHub Release for the tag. Use that version's changelog section as the notes. Attach the plugin ZIP and, if applicable, the Magelight viewer ZIP. See [v1.3.0](https://github.com/glitchwerks/mo2-keybind-manager/releases/tag/v1.3.0) for an example.

Use the same process for patch releases from `main`.

### Check release evidence

Run the [release UI checks](../README.md#release-ui-checks) against the
candidate commit. Link the workflow run or paste its summary into the
release tracker. Compare the IDs with [#79](https://github.com/glitchwerks/mo2-keybind-manager/issues/79).
Investigate missing coverage, failures, skips and layout blockers before
sign-off. Count a shared scenario against each dependent ID only when it
completed successfully.

Run the [live MO2 workflow](../README.md#live-mo2-release-checks) against
the release candidate on the intended profile. The local command deploys
the plugin, launches MO2, selects the configured save, exercises the
installed dialog, verifies settings across a restart and restores the
previous installation. Check its exit status and report, including cleanup
and restart verification. The interactive helper is also available for
troubleshooting. Use MO2 directly or Computer Use to inspect warning
details and cover any skipped profile cases. Record only sanitized results.
Keep the local report out of Git and CI.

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
tag and the current release checklist with the [existing dialog tests](../tests/test_dialog.py).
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
the [1.5 NAC run](https://github.com/glitchwerks/mo2-keybind-manager/issues/69)
skipped the three-owner conflict on the live profile even though the synthetic
test passed.
