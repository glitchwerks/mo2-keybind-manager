## What changes for the user?

<!-- Use Closes #N only when merging will satisfy all acceptance criteria,
including required live verification. Use Refs #N for partial work,
parent issues or outstanding live verification. -->

- **Mod or SKSE plugin:**
- **Config file:** <!-- e.g. SKSE/Plugins/Example.ini -->
- **Change:** <!-- new rule in rules/skse_keybinds.json, new parser module, or fix to an existing one -->

## How was it verified?

- [ ] Ran Ruff lint and formatting checks and reported the results.
- [ ] Rule has a case in `tests/test_skse_rules.py`, or parser has a synthetic fixture under `tests/fixtures/`
- [ ] Updated `keybind_manager/snapshot.py` and `tests/test_snapshot.py` if the source needs new MO2 lookups
- [ ] Golden scan regenerated (`UPDATE_GOLDEN=1`) if scan output changed
- [ ] Ran the Python suite with offscreen Qt required and the Node viewer suite per `docs/CONTRIBUTING.md`. Report results and any skipped checks.

## Checklist

- [ ] Keys come from an explicit rule, not guessed from setting names
- [ ] A bad file adds a warning instead of raising
- [ ] `CHANGELOG.md` `[Unreleased]` updated
- [ ] No real mod files or Bethesda files committed (synthetic fixtures only)
- [ ] Sanitized the PR title, description, all discussion comments and reviews, committed content, and attached or linked evidence per `docs/CONTRIBUTING.md` (personal setup details and identifying artifacts stay local)

## Rollout

<!-- Describe compatibility and remaining live MO2 verification, including profile/source requirements. Write "None" if unnecessary. -->
