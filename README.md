# Keybind Manager for Mod Organizer 2

A Mod Organizer 2 tool plugin for Skyrim SE/AE that lists every keybind in the
active profile, flags conflicts, and opens the file each bind came from.

**Status:** milestone 2 of 4. The Qt-free core (file lookup, every v1 reader,
conflict engine, golden scan) is done and tested; the dialog arrives in
milestone 3. Until then the Tools menu entry shows a scan summary.

## What it reads

| Source | Files | Notes |
|---|---|---|
| MCM Helper hotkeys | `MCM/Config/<Mod>/keybinds.json` + `MCM/Settings/keybinds.json` | user keys from Overwrite |
| MCM Helper keymaps | `MCM/Config/<Mod>/config.json` + `settings.ini` + `MCM/Settings/<Mod>.ini` | user value replaces default; modifiers paired |
| Vanilla controls | winning `Interface/Controls/PC/controlmap.txt`, else the bundled vanilla table, with `ControlMap_Custom.txt` applied over it | contexts from block order and headers; `!0,Event` references resolved |
| SKSE plugins | `SKSE/Plugins/*.ini`, `.json`, `.toml` named in `rules/skse_keybinds.json` (16 plugins) | modifiers as a second setting, a value table, on/off flags or combo values like `0x2A+0x2F` |
| ENB | `enblocal.ini` `[INPUT]` in the game folder or a Root Builder `Root/` folder | VK codes; `KeyCombination` held with the keys ENB documents as combinations; Global |
| ReShade | `ReShade.ini` `[INPUT]`, same folders | `vk,ctrl,shift,alt`; Global |
| Can't read | plain SkyUI MCMs, `GlobalValue` keymaps | keys live in the save; listed by name |

Known gap: `ControlMap_Custom.txt` (in-game remaps) has not been checked on a
real install. The plugin looks in `Documents\My Games\Skyrim Special Edition`,
then the game folder, reads it as text, and warns and keeps the base map if it
is not text.

### Adding an SKSE plugin

Add an entry to `keybind_manager/rules/skse_keybinds.json` (the format is in
its `_comment`) and a case to `tests/test_skse_rules.py` shaped like the real
file.

## Conflict levels

| Level | Rule |
|---|---|
| Conflict | same key, same modifiers, same context, different mods |
| Same mod | as above, but every bind is from one mod (usually intended) |
| Overlap | same key and context, bare vs with modifiers (G vs LShift + G) |
| Modifier warning | a bare key that another bind uses as its modifier |
| Unpaired | a modifier setting with no key to pair with |

## Development

Standard library only. Run the tests from the repo root:

```bash
python -m unittest discover -s tests -t . -v
```

The golden scan (`tests/test_golden.py`) reproduces the mockup's 19 binds and
summary counts; after an intended change, regenerate `golden_scan.json` with
`UPDATE_GOLDEN=1 python -m unittest tests.test_golden` and review the diff.

Rebuild the bundled vanilla table with `python tools/build_vanilla_table.py
<controlmap.txt>...` (one vanilla file, or several mod copies for a consensus).

Build the release zip with `python tools/package_plugin.py`.

## License

GPL-3.0, see [LICENSE](LICENSE).
