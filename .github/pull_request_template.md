<!--
Per-issue-type templates live in .github/PULL_REQUEST_TEMPLATE/:
bug_fix.md, feature.md, parser.md, chore.md.
GitHub has no picker for them. Use one with:
  gh pr create --template bug_fix.md
or add ?template=bug_fix.md to the compare URL.
-->

## Summary

<!-- What does this change and why? -->

Closes #

## Changes

-

## Testing

- [ ] Ran the Python suite with offscreen Qt required and the Node viewer suite per `docs/CONTRIBUTING.md`. Report results and any skipped checks.
- [ ] Golden scan regenerated (`UPDATE_GOLDEN=1`) if parser or scanner output changed
- [ ] Checked in MO2 (if the dialog or a parser changed)
- [ ] For a release or patch, reviewed UI automation candidates per `docs/CONTRIBUTING.md` and recorded test links, follow-up issues, live-only reasons or no new candidates in the release tracker or PR.

## Checklist

- [ ] `CHANGELOG.md` `[Unreleased]` updated for user-facing changes
- [ ] Updated the architecture overview or relevant design notes in `docs/design/` if behavior changed
- [ ] New SKSE rule or `contexts.json` entry has a test case
- [ ] No real mod files or Bethesda files committed
