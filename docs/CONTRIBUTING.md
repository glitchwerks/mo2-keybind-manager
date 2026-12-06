# Contributing

Working agreements for this repo. Keep it simple; add process only when a problem shows up.

## Issues

Blank issues are disabled. Pick a template:

| Template | Use when |
| --- | --- |
| Bug report | The plugin crashes, misreads a file, or shows a wrong bind or conflict. |
| Feature request | You want new behavior in the dialog or scan. |
| Parser / rule request | A mod or SKSE plugin keybind source is missing or read wrong. Give the mod, a link, the config file path and example bind lines. Do not attach Bethesda or other copyrighted files. |
| Task | Maintainer chore: CI, release, refactor, docs. |

Search open issues first. One problem per issue.

## Labels

One type label per issue. No priority labels; order work by milestone or by judgment.

| Label | Color | Meaning |
| --- | --- | --- |
| `bug` | `d73a4a` | Something is broken or wrong. |
| `enhancement` | `a2eeef` | New feature or improvement. |
| `docs` | `0075ca` | Documentation only. |
| `chore` | `cfd3d7` | CI, release, refactor, tooling. |
| `parser` | `5319e7` | A parser, `rules/*.json` entry, or SKSE keybind source. Combines with a type label. |
| `needs-info` | `fbca04` | Waiting on the reporter. |
| `needs-review` | `0e8a16` | PR only. Requests a CodeRabbit review. See Branching and release. |
| `blocked` | `b60205` | Waiting on something outside this repo. |
| `good first issue` | `7057ff` | Small and well scoped. |
| `duplicate` | `cccccc` | Already tracked elsewhere; link it and close. |
| `wontfix` | `ffffff` | Out of scope (v1 is read-only); explain and close. |

## Branching and release

Trunk-based. `main` is always releasable and changes only through a PR whose Tests workflow passes.

- Branch from an up-to-date `main`: `<type>/<short-name>` with type `fix`, `feat`, `docs` or `chore` (for example `fix/ini-bom`). Keep branches short-lived.
- One PR per issue. Put `Closes #N` in the PR body.
- Merge with a merge commit, as the history already does. Do not squash or rebase.
- Run `python -m unittest discover -s tests -t . -v` before pushing.
- Add a line under `[Unreleased]` in `CHANGELOG.md` for every user-visible change. Docs-only and internal changes need none.

### CodeRabbit review (`needs-review`)

CodeRabbit does not review PRs by default. It reviews only a PR labeled `needs-review`, and only the PR as opened: later pushes are not re-reviewed. Reviews are rate-limited, so spend them where they pay off. Apply the label when opening the PR; adding it after later pushes buys little.

| Apply `needs-review` | Skip it |
| --- | --- |
| Behavior or contract change in code: `parsers/`, `conflicts.py`, `scanner.py`, `snapshot.py`, `vfs.py`, `keycodes.py`, `rules/*.json` | Docs-only, always (`docs/`, `README.md`, `CHANGELOG.md`) |
| CI workflows, `tools/`, release packaging | Small, behavior-preserving change: refactor, comment, test-only |
| UI changes that touch threading (`ScanWorker`, `snapshot.py` capture) | Single-file fix under ~150 lines |
| Large or cross-cutting diff, new dependency | |

If signals disagree, any "apply" row wins. When CodeRabbit requests changes, fix or resolve every comment, nits included: its verdict does not clear until all are addressed, and it will not re-scan to notice.

### Releasing

Versions follow [SemVer](https://semver.org/spec/v2.0.0.html).

1. Open a `chore/release-X.Y.Z` PR that sets `VERSION` in `keybind_manager/plugin_tools.py` and moves the `[Unreleased]` entries under `## [X.Y.Z] - YYYY-MM-DD`.
2. After it merges, tag the merge commit on `main`: `git tag vX.Y.Z` then `git push origin vX.Y.Z`.
3. Run `python tools/package_plugin.py` to build `dist/keybind-manager-X.Y.Z.zip`.
4. Create a GitHub Release for the tag. Paste that version's changelog section as the notes and attach the zip.

Patch releases are another release from `main`; no release branches unless a need appears.

No tag exists yet. `VERSION` is 1.0.0 and the changelog already has a `[1.0.0]` heading, so the first release skips step 1: tag `v1.0.0` on `main` and continue from step 2. Before tagging, confirm `[Unreleased]` holds nothing that belongs in 1.0.0.

## Setting up labels (one-time)

Run from the repo root with `gh` authenticated. Re-running fails on existing labels; use `gh label edit` to change one.

```powershell
gh label create bug --color d73a4a --description "Something is broken or wrong"
gh label create enhancement --color a2eeef --description "New feature or improvement"
gh label create docs --color 0075ca --description "Documentation only"
gh label create chore --color cfd3d7 --description "CI, release, refactor, tooling"
gh label create parser --color 5319e7 --description "Parser, rules JSON or SKSE keybind source"
gh label create needs-info --color fbca04 --description "Waiting on the reporter"
gh label create needs-review --color 0e8a16 --description "Request a CodeRabbit review (PRs only)"
gh label create blocked --color b60205 --description "Waiting on something outside this repo"
gh label create "good first issue" --color 7057ff --description "Small and well scoped"
gh label create duplicate --color cccccc --description "Already tracked elsewhere"
gh label create wontfix --color ffffff --description "Out of scope"
```
