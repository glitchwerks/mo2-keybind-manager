## What changes for the user or contributor?

<!-- CI, release, refactor or docs: what changed and why.
Use Closes #N only when merging will satisfy all acceptance criteria,
including required live verification. Use Refs #N for partial work,
parent issues or outstanding live verification. -->

## Changes

-

## How was it verified?

- [ ] Ran Ruff lint and formatting checks and reported the results.
- [ ] Ran the Python suite with offscreen Qt required and the Node viewer suite per `docs/CONTRIBUTING.md`. Report results and any skipped checks.
- [ ] Refactor only: no behavior change, golden scan unchanged

## Checklist

- [ ] `CHANGELOG.md` `[Unreleased]` updated if users would notice
- [ ] Release only: `VERSION` in `keybind_manager/plugin_tools.py` bumped and CHANGELOG section moved
- [ ] For a release or patch, reviewed UI automation candidates per `docs/CONTRIBUTING.md` and recorded test links, follow-up issues, live-only reasons or no new candidates in the release tracker or PR.
- [ ] No real mod files or Bethesda files committed
- [ ] Sanitized the PR title, description, all discussion comments and reviews, committed content, and attached or linked evidence per `docs/CONTRIBUTING.md` (personal setup details and identifying artifacts stay local)

## Rollout

<!-- Describe administrative or configuration changes, release order and rollback. Write "None" if unnecessary. -->
