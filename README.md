# Keybind Manager for Mod Organizer 2

A Mod Organizer 2 tool plugin for Skyrim SE/AE that lists every keybind in the
active profile, flags conflicts, and opens the file each bind came from.

**Status:** milestone 1 of 4. The Qt-free core (file lookup, parsers, conflict
engine) is done and tested; the dialog arrives in milestone 3. Until then the
Tools menu entry shows a scan summary.

## What it reads

| Source | Files | Notes |
|---|---|---|
| MCM Helper hotkeys | `MCM/Config/<Mod>/keybinds.json` + `MCM/Settings/keybinds.json` | user keys from Overwrite |
| MCM Helper keymaps | `MCM/Config/<Mod>/config.json` + `settings.ini` + `MCM/Settings/<Mod>.ini` | user value replaces default; modifiers paired |
| Vanilla controls | winning `Interface/Controls/PC/controlmap.txt`, else bundled table, with `ControlMap_Custom.txt` (game root) applied over it | contexts from block headers |
| Can't read | plain SkyUI MCMs, `GlobalValue` keymaps | keys live in the save; listed by name |

SKSE plugin configs, ENB and ReShade come in milestone 4.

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

Build the release zip with `python tools/package_plugin.py`.

## License

GPL-3.0, see [LICENSE](LICENSE).
