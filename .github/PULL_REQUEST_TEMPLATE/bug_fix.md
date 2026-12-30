## What changes for the user?

<!-- What was wrong as the user saw it?
Use Fixes #N only when merging will satisfy all acceptance criteria,
including required live verification. Use Refs #N for partial work,
parent issues or outstanding live verification. -->

## Root cause

<!-- Why it happened: file, function, and the faulty assumption. -->

## Fix

-

## How was it verified?

- [ ] Ran Ruff lint and formatting checks and reported the results.
- [ ] Regression test added that fails without this fix
- [ ] Ran the Python suite with offscreen Qt required and the Node viewer suite per `docs/CONTRIBUTING.md`. Report results and any skipped checks.
- [ ] Golden scan regenerated (`UPDATE_GOLDEN=1`) if scan output changed
- [ ] Checked in MO2 with the reporter's setup, if reproducible

## Checklist

- [ ] `CHANGELOG.md` `[Unreleased]` has a **Fixed** entry
- [ ] No real mod files or Bethesda files committed
- [ ] Sanitized the PR title, description, all discussion comments and reviews, committed content, and attached or linked evidence per `docs/CONTRIBUTING.md` (personal setup details and identifying artifacts stay local)

## Rollout

<!-- Describe any remaining live verification, rollout or rollback steps. Write "None" if unnecessary. -->
