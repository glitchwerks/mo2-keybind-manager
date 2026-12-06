# Keybind Manager for Mod Organizer 2

A Mod Organizer 2 tool plugin for Skyrim SE/AE that lists every keybind in the
active profile, flags conflicts, and opens the file each bind came from.

**Status:** 1.0.0, read-only. Tools > Keybind Manager opens the main dialog:
every bind grouped by key with conflicts first, a filter box, device and
group-by switches, a Conflicts only box, and a details pane with the file each
bind came from. Open source file opens that file in VS Code at the bind's line.

## Install

Needs Mod Organizer 2.5 or later (PyQt6). Unzip the release into MO2's
`plugins/` folder, so that `plugins/keybind_manager/__init__.py` exists, and
restart MO2. Don't install it as a mod: MO2 plugins live outside the mod list.

## Opening files

Open source file starts VS Code at the bind's line. To use another editor, set
Settings > Plugins > Keybind Manager > `editor_command` to its command line, with
`{path}` and `{line}` where the file and line go:

| Editor | `editor_command` |
|---|---|
| Notepad++ | `"C:\Program Files\Notepad++\notepad++.exe" -n{line} "{path}"` |
| Sublime Text | `"C:\Program Files\Sublime Text\subl.exe" "{path}:{line}"` |

With no editor found, the file opens in Windows' default app and the dialog says
which setting and line to look for. The real file is opened, never through MO2's
virtual file system, so an edit lands in that mod's own file.

## What it reads

| Source | Files | Notes |
|---|---|---|
| MCM Helper hotkeys | `MCM/Config/<Mod>/keybinds.json` + `MCM/Settings/keybinds.json` | user keys from Overwrite |
| MCM Helper keymaps | `MCM/Config/<Mod>/config.json` + `settings.ini` + `MCM/Settings/<Mod>.ini` | user value replaces default; modifiers paired |
| Vanilla controls | winning `Interface/Controls/PC/controlmap.txt`, else the bundled vanilla table, with `ControlMap_Custom.txt` applied over it | contexts from block order and headers; `!0,Event` references resolved |
| SKSE plugins | `SKSE/Plugins/*.ini`, `.json`, `.toml` named in `rules/skse_keybinds.json` (18 plugins) | modifiers as a second setting, a value table, on/off flags or combo values like `0x2A+0x2F` |
| ENB | `enblocal.ini` `[INPUT]` in the game folder or a Root Builder `Root/` folder | VK codes; `KeyCombination` held with the keys ENB documents as combinations; Global |
| ReShade | `ReShade.ini` `[INPUT]`, same folders | `vk,ctrl,shift,alt`; Global |
| Can't read | plain SkyUI MCMs, `GlobalValue` keymaps | keys live in the save; listed by name |

Known gap: in-game remaps (`ControlMap_Custom.txt`) are not read. The one real
copy checked (shipped by Complete Controller Setup) is binary, not text. The
plugin looks in `Documents\My Games\Skyrim Special Edition`, then the game
folder, and warns and keeps the base map when the file is not text.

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

The core is standard library only; the dialog uses PyQt6 (MO2 2.5+). Run the
tests from the repo root:

```bash
python -m unittest discover -s tests -t . -v
```

`tests/test_dialog.py` runs the dialog offscreen when PyQt6 is installed
(`pip install PyQt6`) and is skipped otherwise; CI installs it and sets
`REQUIRE_QT=1` so a missing Qt fails instead of skipping.

The golden scan (`tests/test_golden.py`) reproduces the mockup's 19 binds and
summary counts; after an intended change, regenerate `golden_scan.json` with
`UPDATE_GOLDEN=1 python -m unittest tests.test_golden` and review the diff.

Rebuild the bundled vanilla table with `python tools/build_vanilla_table.py
<controlmap.txt>...` (one vanilla file, or several mod copies for a consensus).

Build the release zip with `python tools/package_plugin.py`. The Nexus page text
is `docs/nexus_description.bbcode`.

### Checking in MO2

Unzip the release into MO2's `plugins/` folder, restart MO2, then:

1. Tools > Keybind Manager opens the dialog and the scan finishes within a second or two.
2. The pills and rows match what the profile's mods bind; a key set in an MCM shows
   Set in = Overwrite.
3. A file overridden by a patch is still listed under the original mod; the path
   is the patch's copy (the value the game uses) and the original copy is under
   Overridden copies.
4. Open source file opens VS Code at the bind's line; Show in folder and Copy path act
   on the real file, not a VFS path.
5. Closing and reopening keeps the window size and Group by choice.
6. MO2's own windows keep their theme after the dialog closes.

## License

GPL-3.0, see [LICENSE](LICENSE).
