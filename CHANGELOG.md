# Changelog

All notable changes to this project are documented here. This project adheres to
[Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

### Added

- **Qt-free core (milestone 1)**, runnable and tested without MO2:
  - `Vfs` over MO2's virtual file system (`OrganizerVfs`) and over a plain folder
    tree for tests (`DirVfs`); every copy of a file is kept, winner first.
  - Data model: `KeyChord`, `SourceRef`, `Keybind`, `Finding`, `ScanResult`, with
    Set in (Mod default, Mod file, Overwrite, Game default, Custom) and bind status
    (Set in game, Default not yet saved, No key yet, Unbound).
  - Key tables: DIK keyboard, mouse 256-265, gamepad 266-281, controlmap.txt hex
    and XInput bitmask translation, Windows VK to DIK, combo values (`42,29`,
    `0x2A+0x1D`), US labels with the user's layout on Windows.
  - MCM Helper hotkeys: `MCM/Config/<Mod>/keybinds.json` joined to
    `MCM/Settings/keybinds.json`, with line and column of each key.
  - MCM Helper keymaps: `config.json` keymap controls, user value from
    `MCM/Settings/<Mod>.ini` replacing the `settings.ini` default (kept as a
    layer), modifier pairing by name, unpaired modifiers kept, `$` labels
    translated.
  - `controlmap.txt` reader with context blocks; a bundled vanilla table is used when
    no loose file exists. `ControlMap_Custom.txt` (game root) overrides single
    assignments; a non-text file is reported and the base map kept.
  - Mods with save-bound keys (plain SkyUI MCMs, GlobalValue keymaps) listed as
    "Can't read".
  - Conflict engine: Conflict, Overlap, Modifier warning, Unpaired, and Same mod
    notes; Global context matched against every context.
  - Scanner with a library-mod skip list (`rules/frameworks.json`).
  - Tools menu entry that shows a scan summary until the dialog lands (M3).
  - `tools/package_plugin.py`, `tools/build_vanilla_table.py`, GitHub Actions tests.
