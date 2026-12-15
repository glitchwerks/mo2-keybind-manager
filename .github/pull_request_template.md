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

- [ ] `python -m unittest discover -s tests -t . -v` passes
- [ ] Golden scan regenerated (`UPDATE_GOLDEN=1`) if parser or scanner output changed
- [ ] Checked in MO2 (if the dialog or a parser changed)

## Checklist

- [ ] `CHANGELOG.md` `[Unreleased]` updated for user-facing changes
- [ ] Technical plan in `docs/design/` updated if behavior changed
- [ ] New SKSE rule or `contexts.json` entry has a test case
- [ ] No real mod files or Bethesda files committed
