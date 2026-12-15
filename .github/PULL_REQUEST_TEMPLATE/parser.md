## Parser / rule

Closes #

- **Mod or SKSE plugin:**
- **Config file:** <!-- e.g. SKSE/Plugins/Example.ini -->
- **Change:** <!-- new rule in rules/skse_keybinds.json, new parser module, or fix to an existing one -->

## Testing

- [ ] Rule has a case in `tests/test_skse_rules.py`, or parser has a synthetic fixture under `tests/fixtures/`
- [ ] New folder added to `snapshot.py` `FOLDERS`/`TREES`/`ROOT_FILES` if the parser reads one
- [ ] Golden scan regenerated (`UPDATE_GOLDEN=1`) if scan output changed
- [ ] `python -m unittest discover -s tests -t . -v` passes

## Checklist

- [ ] Keys come from an explicit rule, not guessed from setting names
- [ ] A bad file adds a warning instead of raising
- [ ] `CHANGELOG.md` `[Unreleased]` updated
- [ ] No real mod files or Bethesda files committed (synthetic fixtures only)
