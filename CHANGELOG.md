# Changelog

All notable changes to this project are documented here. This project adheres to
[Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

### Added

- **Readers and golden scan (milestone 2):**
  - SKSE plugin keys from `rules/skse_keybinds.json`: 16 plugins written from real
    config files (SSE Display Tweaks, Immersive Equipment Displays, SmoothCam, Open
    Animation Replacer, SKSE Menu Framework, TK Dodge RE, Dual Wield Parrying and
    more). INI, TOML and JSON; DIK, VK and key-name codes; modifiers as a second
    setting, a value table or on/off flags; combo values (`0x2A+0x2F`, `[56, 50]`);
    a later file (`TheosRenderPipeline.User.ini`) overriding per setting; a modifier
    with no key is Unpaired; a setting that reuses a game control's key (Sleep in
    Bed `-1` = Wait) is listed as "Uses a game control's key" and never conflicts.
    SSE Display Tweaks reads `SSEDisplayTweaks_custom.ini` over the base file, lists
    the OSD key only when `[OSD] Enable` is on, and uses Insert for a missing or invalid
    key and LShift for a missing ComboKey, as the
    plugin does. Codes outside the Papyrus ranges warn instead of entering the
    conflict engine.
  - ENB (`enblocal.ini`) and ReShade (`ReShade.ini`) hotkeys, as Global binds, from
    the game folder or a Root Builder `Root/` folder (highest priority wins). The
    owner is the mod whose `Root/` copy declares the key. ENB's `KeyCombination`
    defaults to Shift when absent; an unreadable one warns and drops the keys held
    with it.
  - Bundled vanilla control map (`assets/controlmap_vanilla.json`, 168 events, AE
    Creations Menu included), so mod keys are checked against vanilla controls when
    no mod ships a loose `controlmap.txt`.
  - `tools/build_vanilla_table.py` takes several files and keeps each column's
    majority value.
  - `scanner.summary()` (the dialog's pill counts) and `scanner.to_json()`.
  - Golden scan: a fixture modlist reproducing the mockup's 19 binds and counts,
    checked against `tests/fixtures/golden_scan.json`.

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

### Changed

- controlmap.txt blocks are named by a known header among their leading comments,
  else by vanilla block order. Real files put `// Main Gameplay` after the
  explanatory comment block, which M1 misnamed.
- controlmap.txt `!0,Activate` references (vanilla Menu Mode) resolve to the
  referenced event instead of warning.
- `ControlMap_Custom.txt` is looked for in `Documents\My Games\Skyrim Special
  Edition` first, then the game folder. Its format is still unverified.
- A file that can't be read keeps its place: lower-priority copies it shadows are
  never reported as the live value. Warnings carry the reason, not the file's
  physical path.

### Known gaps

- Immersive Equipment Displays: an in-game change to the UI key is saved to
  `SKSE/Plugins/IED/Settings.json`, which is not read yet (only the INI is).
- ReShade modifiers match either side (Shift is LShift or RShift); they are stored
  as the left key, so a conflict with an RShift chord is missed.
- Whether the game counts every blank line in `controlmap.txt` as a block break is
  unverified; a run of blank lines is read as one break.
