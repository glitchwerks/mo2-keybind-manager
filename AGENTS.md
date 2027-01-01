# Keybind Manager agent instructions

Before starting work, read and follow [the contribution guide](docs/CONTRIBUTING.md).
It is the source of truth for repository conventions. Before opening a pull
request, check your changes against its [PR checklist](docs/CONTRIBUTING.md#pull-requests).

Use the guide's native GitHub issue Type, Priority, Status, sub-issues and
dependency links. Apply the relevant area labels. Open a draft PR on the first
push. Link completed delivery work with `Closes #N` and partial work with
`Refs #N`. Keep an issue open while required live verification is outstanding.

## GitHub privacy

Before posting to GitHub, sanitize issue, PR and review titles and descriptions,
comments, committed content and attached or linked evidence. Keep personal
modlists, mod order, load-order priorities, named per-mod observations from a
personal setup, MO2 instance/profile or save identifiers, personal key
bindings, and identifying paths, logs or screenshots out of GitHub. Keep raw
evidence local. Public mod compatibility facts, synthetic examples and
anonymized aggregate test results are allowed. Follow the
[sanitization guidance](docs/CONTRIBUTING.md#sanitizing-github-content).

## Project purpose

Keybind Manager is a Mod Organizer 2 (MO2) tool for Skyrim SE/AE. It lists
supported bindings in the active profile, flags conflicts and opens text
sources. It leaves mod bindings and saves unchanged. The MO2 plugin can
export a key list and save the viewer shortcut to Magelight settings.
See the [architecture overview](docs/design/README.md)
for the dialog scan, launch export and source priority.

Choose the simplest solution that fully solves the current problem. Keep
complexity that the behavior requires, avoid building for hypothetical needs
and stop once the solution works.

## Project structure

The release ZIP contains the [plugin package](keybind_manager/). Paths below
are relative to that package unless linked elsewhere. Only `__init__.py`,
`plugin_tools.py` and `ui/` import `mobase` or Qt. The scanner, parsers and
view logic run without Qt.

### Scanning

- `vfs.py` defines the `Vfs` protocol. `OrganizerVfs` reads the live MO2 profile
  and `DirVfs` reads a folder tree for tests. For ENB and ReShade, `root_files`
  checks Root Builder `Root/` folders before the game folder.
- In `snapshot.py`, `capture(vfs)` collects lookups from `FOLDERS`, `TREES`
  and `ROOT_FILES` on the UI thread, along with plugin and patch candidates.
  The worker reads a `SnapshotVfs`. Follow
  the [coding conventions](docs/CONTRIBUTING.md#coding-conventions) when adding a source.
- `model.py` defines frozen bindings and source records. `keycodes.py` translates key codes.
  The INI and JSON readers in `textlines.py` preserve line and column numbers.
- Each parser registered in `parsers/__init__.py` exposes a `PARSER` with
  `name` and `parse(vfs) -> ParseResult`.
  `rules/skse_keybinds.json` holds a hand-written rule for each SKSE plugin.
  `rules/plugin_defaults.json` maps quest properties for the plugin and save readers.
- `scanner.py` adds `SaveKeysParser` for a selected save. After parsing,
  `handlers/` applies mod behavior such as Extended Hotkey System. The scanner
  applies `rules/frameworks.json` and `rules/contexts.json`, merges saved values
  with defaults and calls `reapply` to apply context overrides, number rows
  and rebuild findings in `conflicts.py`.
  `summary()` supplies the counts and `to_json()` produces the golden scan.
- `viewer.py` exports a separate launch scan without a save. The shortcut
  picker in `ui/viewer_key.py` checks the full dialog scan, including hidden
  contexts, through `viewer_key.py`.

### Dialog

- `view.py` handles row marks, filtering, grouping, sorting and detail text.
  `visible()` accounts for hidden contexts. The Keys popup uses `Filter.keys`,
  `key_groups` and `modifiers`. `KEY_GROUPS` and `key_group` group codes by range.
  `grouped_key_counts`, `modifier_counts` and `keys_button_text`
  supply the popup counts and button label.
- `query.py` handles text filters with `key:`, `modifier:`, `mod:`, `action:`,
  `OR`, `NOT` and parentheses.
- `ui/native_host.py` owns `ScanWorker`, scan lifecycle, and native MO2 actions.
  `ui/shared_dialog.py` integrates the shared WebView, projection, validated
  host commands, preferences and recovery.
- `assets/viewer/unified.js`, `browse-model.js` and `unified.css` implement shared
  browsing, with `mo2-adapter.js` and `magelight-adapter.js` for the two hosts.
- `ui/filter_panel.py` and `ui/sidebar.py` implement native visibility controls.
  `ui/mod_contexts.py` edits inherited and individual overrides.
  `ui/theme.py` defines the native palette, fonts and dialog-scoped QSS.

### Data and fixtures

- [The vanilla table builder](tools/build_vanilla_table.py) generates
  `assets/controlmap_vanilla.json`. Never commit Bethesda's source file.
- [Modlist](tests/fixtures/modlist/) and [golden](tests/fixtures/golden/) are
  synthetic MO2 instances with `mods/`, `overwrite/` and an optional `gameroot/`.
  [The golden scan](tests/fixtures/golden_scan.json) records the expected result.

## Invariants

- Normalize keys to Papyrus codes (keyboard 1–237, mouse 256–265, gamepad 266–281).
- A user keymap value, saved quest key or explicit clear supersedes its
  matching default. Keep the default source as a layer on that row.
- For MCM and SKSE config rules, `Keybind.mod` identifies the mod that first
  shipped the declaring file. For `controlmap.txt`, the winning provider owns the whole
  map ([#22](https://github.com/glitchwerks/mo2-keybind-manager/issues/22)).
  The bundled fallback belongs to Vanilla.
- Use `Keybind.counts` for confirmed chord comparisons. Unbound, unregistered,
  replaced, unconfirmed and plugin-default rows stay out. The optional
  `view.with_assumed_defaults` check counts possible conflicts and overlaps
  separately. The engine reports unpaired modifiers separately.
- Identify SKSE config keys only through explicit rules. Never infer them from setting names.
