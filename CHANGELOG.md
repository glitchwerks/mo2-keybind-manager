# Changelog

All notable changes to this project are documented here. This project adheres to
[Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

### Added

- Reorder the binding table columns by dragging their headers (#154).
- Resize the inspector on wide layouts by dragging the divider (#155).
- Group bindings by any table column (#158).

### Changed

- Display Binds and Sources together, visually separated from interactive
  findings controls (#157).

### Fixed

- Read SkyrimNet's native hotkey configuration and select the active hotkey
  system using the saved mode flag (#159).

### Removed

- Remove the Issues only button. Use the existing findings controls to filter
  by conflicts and warnings (#156).

## [2.0.0] - 2027-01-01

### Added

- Use the shared responsive browsing interface in MO2 with a matching local
  WebView support bundle. Live scan, save selection and native host actions
  remain available (#142).
- Use the same responsive browsing application in Magelight with a read-only
  paired publication, legacy snapshot compatibility, profile-scoped browsing
  preferences, coverage and binding details. Requires Magelight viewer 0.4.0
  for the shared interface (#143).
- Provide a source-only WebEngine support preparation tool for official MO2
  2.5.0 and 2.5.2. It verifies pinned upstream vendor inputs and prepares the
  matched local support directory, including vendor source and notices (#144).

### Removed

- Retire the MO2 external browser tools and standalone live-snapshot export.
  Keep the synthetic shared browser preview for development and testing (#149).
- Retire the v1.8 Qt browsing presentation and standalone viewer renderer after
  installed-host parity verification. Keep native MO2 actions, shared browsing
  tests, and compatible snapshot reading. Report missing WebView support and
  provide renderer recovery in the shared host (#144).

## [1.8.0] - 2026-12-31

### Added

- Publish an explicitly selected save or profile-only snapshot to the optional
  in-game viewer. Show the snapshot profile, save caption, UTC time and
  coverage, including supported Papyrus/MCM and co-save bindings. Refresh on
  launch from the selected profile and fall back safely for a changed or
  unavailable save. Requires the matching Magelight viewer 0.3.0 (#107).
- Open or export the current scan as a standalone offline HTML keybind
  viewer, including selected-save assignments and coverage. Browse or import
  compatible local viewer snapshots from a desktop browser (#108).

### Changed

- Add more internal space around the labels in the Add filter tabs (#120).
- Keep supported Source and Set in choices visible at zero matches, and add
  File/Disk as a combined Set in filter for file-backed winning values (#122).
- Select Keyboard, Mouse and Gamepad together with device checkbox filters,
  marginal counts and persisted selections (#121).
- Show the base key once in each key-group header and highlight the
  binding modifiers, mod and action in its rows. Full chords remain visible in
  other groupings and in the selected binding's inspector (#118).

## [1.7.0] - 2026-12-30

### Added

- Browse the active profile's saves in a dedicated searchable window with
  character and save-type filters, screenshot previews, saved-game metadata
  and co-save availability. Confirm or clear a save to rescan (#100).
- With a selected save, recover named Papyrus MCM keymaps from verified saved
  members, globals and JSON stores, plus MCM Helper saved globals and integer
  auto-properties. Show recovered keys, explicit clears, source evidence and
  partial coverage in the dialog (#103).
- Filter by the winning source kind and where a value is set. Source and
  Set in appear in Add filter, with exact counts, independent removable
  chips and `source:` / `setin:` search fields. Saved explicit clears retain
  Save game provenance (#114).

### Changed

- Unified browsing controls with search, an Add filter chooser for scope,
  keys, device and findings, removable active filter chips, and Clear filters.
  Pin scope when useful and manage context and mod exclusions in a separate
  Visibility window. Compact toolbar, quieter result rows and a collapsible
  inspector with fixed source actions make more space for bindings (#113).

### Fixed

- Pressing Enter in the search field commits a removable search filter and
  preserves validation feedback for invalid queries (#119).

## [1.6.0] - 2026-12-27

### Changed

- Main table groups show a compact key or mod heading and binding count,
  with device icons and stronger confirmed-conflict headers. Collapse or
  expand individual groups or use the table's bulk actions (#94).
- Show a dedicated scanning screen when Keybind Manager opens. Display the
  populated dialog after the first scan, or offer a retry if it fails (#93).
- Use the new **Mods** sidebar tab to hide a mod's bindings across all
  contexts. Mods excluded from conflict checks in 1.5.0 start hidden.
  Check them again to restore them. The in-game viewer is unchanged (#77).

### Fixed

- Mod names in the **Mods** tab now start clear of their checkboxes in MO2 (#85).
- The Key column keeps long chords, key codes and modifier notes readable
  with the sidebar open. Narrow tables scroll horizontally when needed (#81).

## [1.5.0] - 2026-12-26

### Added

- Select a summary count to filter the table by conflicts, overlap or modifier
  warnings, unbound keys or unpaired modifiers. Select it again to clear (#66).
- Exclude a mod from conflict checks across all contexts with its sidebar
  checkbox or **X**. Its bindings remain available in the full list (#68).

### Fixed

- Selected summary filters keep their full labels and gold highlight in
  MO2 themes that add margins to checked buttons (#72).
- The Key column uses available space to show long chords, key codes and
  modifier warnings. Manually resized columns keep their width (#73).

## [1.4.0] - 2026-12-24

### Added

- **Assumed/Default Conflicts** checks for possible conflicts and overlaps
  when a save cannot confirm a plugin key. Turn it on to see a separate
  count without changing confirmed totals. Saved keys and explicit clears
  take precedence (#50).
- **Expand All** and **Collapse All** in the context sidebar's right-click
  menu keep your selection, filters and hidden contexts intact. The tree
  remembers its expansion state across rescans in the same session (#51).

### Changed

- **Viewer key…** supports search and single-key capture. The list flags
  reserved keys and existing assignments. Select an occupied key to see
  which mods, actions and contexts use it before saving (#45).
- **Quest key mappings** now live in `keybind_manager/rules/plugin_defaults.json`.
  The plugin and save readers use the same mapping for OBody NG. Contributors
  can add supported quest properties without editing Python (#43).

## [1.3.0] - 2026-12-23

### Added

- **Extended Hotkey System** (#47) is the first mod-specific hotkey handler.
  Select a save to check keyboard and mouse Favorites in its SKSE co-save.
  The scanner and viewer shortcut picker now use the saved assignments.
  The original keyboard and mouse slots remain visible as Replaced or Unconfirmed.

- **Saved MCM keys** let you select a Skyrim SE/AE save in Keybind Manager. OBody NG's saved Presets list key replaces the default in conflict checks and preserves an explicit unbind. The details pane shows the profile, save and original default.

- **Optional in-game viewer** (#36) — Install the viewer mod with Magelight UI 1.12.0 or newer. Press F11 by default to browse the active profile. Search by mod, action or key combination, filter by device and context, and resume where you left off. MO2 refreshes the list at launch with context overrides and hidden contexts applied. Save-only keys stay in MO2. Use **Viewer key…** to check for conflicts and change the shortcut.

- **Plugin defaults** show OBody NG's initial Presets list key from the winning quest record. The details pane identifies the plugin, script property and winning mod. Only a key confirmed by the selected save participates in conflict checks.

- **Context overrides** (#34) — Set a binding's context in the details pane or press Ctrl+M to manage individual bindings and whole mods. Whole-mod overrides include keys added in later versions. Use **Overridden only** to review changes and **Use detected** to clear an override. Overrides affect conflict checks and apply across profiles in the same MO2 instance. Mod files stay unchanged.

### Changed

- **Skyrim Upscaler hotkeys** now default to Global and are checked against bindings in every context.

### Fixed

- **Control map attribution** (#22) — The sidebar, Mod column and details now show the provider of the winning `controlmap.txt`. If you set context overrides under the previous owner, reapply them under the winning provider.

## [1.2.0] - 2026-12-18

### Added

- **Skyrim Upscaler hotkeys:** the six hotkeys in `SKSE/Plugins/SkyrimUpscaler.ini` (screenshot, frame generation stage capture, toggle FrameWarp, toggle frame generation, toggle DLSS NR, toggle menu) are listed, including chords such as `CTRL+F12`.
- **Name-based chords:** an SKSE rule with `"codes": "name"` and `"combo": true` reads key names joined by `+`. `CTRL`, `SHIFT` and `ALT` are accepted as the left keys, as are `Numpad0` to `Numpad9`, `NumpadAdd`, `NumpadSubtract`, `NumpadMultiply`, `NumpadDivide`, `NumpadDecimal` and `NumpadEnter`. An empty value is unbound; a trailing `+` or a name with no key code is reported as a warning.
- **Deploy script:** `MO2_DIR` in `.env` may list several MO2 install folders separated by `;` (for example `MO2_DIR=C:/Modding/MO2;D:/Test/MO2`), and `python tools/deploy.py` deploys to each. Whitespace around entries is trimmed, empty entries are ignored and duplicates are deployed once. All targets are validated first, and nothing is deployed if any is invalid. If a copy to one target fails, the others are still deployed and the script exits 1. A single path works as before.

## [1.1.0] - 2026-12-13

### Added

- **Deploy script:** `python tools/deploy.py [--dry-run]` copies the plugin into the MO2 install named by `MO2_DIR` in `.env` (see `.env.example`).
- **Build stamp:** deploy writes a `BUILD` file (git short SHA, `-dirty` if uncommitted) and the dialog title shows it after the version. Release zips have no stamp, so the title shows only the version.

- **Context sidebar:** a left-side tree replaces the Contexts button and the context tab strip. It lists All, a pinned Global row, then each context with the mods that bind keys in it, each with a conflict badge or bind count. Click selects, Ctrl/Cmd-click adds or removes a mod or whole context, Shift-click selects a range, and a partly selected context shows `n/m`. The eye on each context hides it (Global included) as before, and the choice is kept in `hidden_contexts`. From the keyboard, arrows move, Enter selects, Space toggles like Ctrl-click, and `H` toggles the eye, also on hidden rows. The footer shows what the selection covers (with `+ Global` when Global binds are shown alongside it) and how many contexts are hidden. The selection survives a rescan but is not saved between sessions.

- **Resizable, collapsible sidebar:** drag the splitter between the sidebar and the table to resize it (140 to 400 px, default 190; double-click the handle to reset). A slim arrow handle on the left edge of the body (or Ctrl+B) hides and restores it at its last width; the arrow points the way a click moves the edge. Every sidebar row has a tooltip with its full name. Width and collapsed state last for the session only.

- **Filter query language:** the filter box takes `key:`, `modifier:`, `mod:` and `action:` terms, quoted phrases, `OR`, `NOT` and parentheses; plain words still match anywhere and space still means AND. A mistake outlines the box in red with the reason in its tooltip, and the table keeps the last valid filter.
- **Keys popup:** a Keys button next to the device switch opens a popup with a grouped key tree (see Key groups), a search box, Shift, Ctrl, Alt and None modifier toggle buttons with counts, and a Clear button. It stays open while you tick, and the table follows at once. Any checked key passes; checked modifiers must all be held, and None stands alone. The counts follow the filter box, device, Conflicts only and the sidebar, and the choice is kept between sessions.
- **Key groups, label cap and popup size cap:** the Keys list is a tree of key groups (Letters, Numbers, Symbols, Function, Navigation, Editing, Numpad, Modifier keys, Media & system, Mouse, Gamepad, Other), each with a tri-state box and a rolled-up count; checking a group filters to the whole group, including keys not in the current scan, and it is kept between sessions as `key_groups`. Unchecking one key of a checked group turns the group off and keeps the others. Searching expands the groups with matches. The Keys button names at most three groups and keys, then `+N more`, has a fixed width so it never squeezes the filter box, and its tooltip lists everything. The popup's lists shrink to fit the screen (120 to 280 px tall) and scroll instead of growing.
- **Modifier buttons:** the Keys popup shows its modifiers as a row of four toggle buttons (Shift, Ctrl, Alt, None, each with a count) under a full-width Keys list, replacing the Modifiers list and its search box. A checked button is filled gold; None still stands alone, and the popup is no wider than before.

### Removed

- **Column filters:** the funnels on the table header and their value lists are gone, since long lists were hard to use. Filter by mod or action with `mod:` and `action:` in the filter box, by context in the sidebar, and by key in the Keys popup. Clicking a column header still sorts.

### Changed

- **Dialog polish:** one 4px spacing scale, a shared left edge, equal-height toolbar controls, a readable type scale (nothing under 12px), text contrast of at least 4.5:1, consistent hover, pressed, focus (gold ring), selected and disabled states, and a clearer selected row. No behavior change.

## [1.0.0] - 2026-12-06

First release.

### Added

- **Column filters:** a funnel on each column header (Key, Mod, Action, Context, Source,
  Set in) opens a list of that column's values with row counts, a search box and Select
  all. Unticked values leave the table; the funnel fills gold while a filter is active.
  The lists combine with the search box, device, Conflicts only, tabs and Contexts menu,
  and each offers only values the other filters leave. Clear filter undoes one column;
  jumping to a hidden bind clears them all.

- **Modifier warning details:** hovering a bare key's "Modifier warning" line lists
  every combo that holds that key as a modifier (key, mod, action, context). The
  detail pane shows them under "Used as modifier in (N)"; clicking one selects that
  bind, clearing filters or switching to the All tab if they hide it.

- The dialog is modeless: MO2 stays usable while it is open. Tools > Keybind Manager
  again brings the open window to the front (Rescan picks up changes); for another
  profile it closes and opens a new one.

- **Contexts filter:** a Contexts menu lists every context in the scan with its bind
  count. Unticked contexts leave the table, the summary pills and the conflict check
  (a Global ENB/ReShade bind is matched only against the contexts still shown). The
  choice is kept between sessions.
- **Context tabs** above the table: All, then one tab per shown context with its bind
  count. A context tab lists only that context's binds (plus Global ones, active
  everywhere), so Key groups never mix contexts; a tab with conflicts carries the
  warning icon. The last tab is kept between sessions.
- The footer is one line ("54 mods can't be read. 20 library binds skipped.");
  **Details** opens the known limits and the full lists, unreadable mods grouped by
  reason. A long list no longer squeezes the table and detail pane.
- **Context rules** (`rules/contexts.json`): a mod's settings can be given the context
  they work in. Photo Mode's in-mode controls (tabs, take photo, freeze, reset, pan)
  are now Photo Mode, not Gameplay, which removes its false conflicts with the
  control map; its open key stays Gameplay.

- **Release readiness (milestone 4):**
  - Open source file (button, double-click, Enter, the row's open icon) opens the
    real file in VS Code at the bind's line (`Code.exe -g path:line`, found beside
    `code` on PATH or in the default install folders). A plugin setting,
    `editor_command`, takes another editor's command line instead, e.g.
    `notepad++.exe -n{line} "{path}"`; it is split before the path is filled in
    and never runs through a shell. With no editor the OS default app opens the
    file and the dialog names the setting and line to look for.
  - SKSE rules for Extended Hotkey System (the Favorites menu modifier) and Sky
    Parkour (a preset game control or its own key). Rules can name a
    `disabled_by` switch.
  - Conflicts with lists one line per mod: several binds from one mod read
    `Skyrim ×4 · Jump, Activate, …`.
  - Known gap updated: a real `ControlMap_Custom.txt` (Complete Controller Setup's)
    is binary, so in-game remaps are not read; the base map is kept with a warning.
  - The release zip carries the GPL text as `keybind_manager/LICENSE`.
- **Main dialog (milestone 3):** Tools > Keybind Manager opens the dialog from the
  approved mockup, in the Skyrim style (gold on black, bundled Cinzel and Barlow
  Semi Condensed under the OFL, a stylesheet scoped to the dialog so MO2's theme is
  untouched).
  - Summary pills counted over the whole scan; filter box (space-separated terms,
    all must match key, mod or action); Device and Group by switches; Conflicts only.
  - Bind table grouped by key with conflict groups first, then by key code, Unpaired
    and Unbound last; by mod; or flat. Group headers carry the findings
    ("G ×2 in Gameplay: … · LShift + G overlaps bare G"). Rows show the highest
    finding's icon and tint, key caps with modifier chips, the "also the modifier in
    N combos" line, and a Set in badge. Column headers sort inside each group.
  - Selected bind pane: key caps, Conflicts with and Overlap warning callouts, key
    code, modifier, context, source, Set in, setting and raw value, overridden
    copies, the real path and line, Open source file,
    Show in folder and Copy path. Change key… is reserved, disabled.
  - Footer: the known limits note, the Can't read mods, binds skipped from library
    mods, and a warnings button listing every read warning.
  - Window geometry, Group by and Device persist in MO2's plugin store.
- **Background scan:** MO2 is asked for every copy of each file the readers use on
  the UI thread (`snapshot.capture`), then the readers and conflict engine run on a
  worker thread over that snapshot, so no MO2 call ever leaves the UI thread. A
  reader that asks for a folder the snapshot lacks gets a scan warning; tests
  require none.
- Offscreen dialog tests (`tests/test_dialog.py`), run in CI with PyQt6.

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
  `SKSE/Plugins/IED/Settings.json`, which is not read yet (only the INI is); the
  Nolvus copy holds no key settings to write a rule from.
- ReShade modifiers match either side (Shift is LShift or RShift); they are stored
  as the left key, so a conflict with an RShift chord is missed.
- Whether the game counts every blank line in `controlmap.txt` as a block break is
  unverified; a run of blank lines is read as one break.
