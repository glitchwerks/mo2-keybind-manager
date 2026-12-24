# Keybind Manager agent instructions

Before starting work, read and follow [the contribution guide](docs/CONTRIBUTING.md).
It is the source of truth for repository conventions. Before opening a pull
request, check your changes against its [PR checklist](docs/CONTRIBUTING.md#pull-requests).

## Project purpose

Keybind Manager is a Mod Organizer 2 (MO2) tool for Skyrim SE/AE. It lists
keybinds in the active profile, flags conflicts and opens the file each bind
came from. It leaves mod bindings unchanged. The optional in-game viewer can
save its own shortcut to Magelight settings.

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
  and `ROOT_FILES` on the UI thread. The worker reads a `SnapshotVfs`. Follow
  the [coding conventions](docs/CONTRIBUTING.md#coding-conventions) when adding a source.
- `model.py` defines frozen data classes. `keycodes.py` translates key codes.
  The INI and JSON readers in `textlines.py` preserve line and column numbers.
- Each source in `parsers/` exposes a `PARSER` with `name` and
  `parse(vfs) -> ParseResult`. Registration lives in `parsers/__init__.py`.
  `rules/skse_keybinds.json` holds a hand-written rule for each SKSE plugin.
- `scanner.py` runs the parsers, applies `rules/frameworks.json` and
  `rules/contexts.json`, numbers binds and runs the engine in `conflicts.py`.
  `summary()` provides the counts in the dialog and `to_json()` produces the
  golden scan.

### Dialog

- `view.py` handles row marks, filtering, grouping, sorting and detail text.
  `visible()` accounts for hidden contexts. The Keys popup uses `Filter.keys`,
  `key_groups` and `modifiers`. `KEY_GROUPS` and `key_group` group codes by range.
  `key_counts`, `group_counts`, `modifier_counts` and `keys_button_text`
  supply the popup counts and button label.
- `query.py` handles text filters with `key:`, `modifier:`, `mod:`, `action:`,
  `OR`, `NOT` and parentheses.
- `ui/dialog.py` owns the layout and `ScanWorker`. `ui/bind_model.py` rebuilds
  the model from `view.group` and uses one delegate to paint every cell.
  `ui/widgets.py` contains `KeysPopup`. `ui/paint.py` draws icons and key caps.
  `ui/theme.py` defines the palette, fonts and dialog-scoped QSS.

### Data and fixtures

- [The vanilla table builder](tools/build_vanilla_table.py) generates
  `assets/controlmap_vanilla.json`. Never commit Bethesda's source file.
- [Modlist](tests/fixtures/modlist/) and [golden](tests/fixtures/golden/) are
  synthetic MO2 instances with `mods/`, `overwrite/` and an optional `gameroot/`.
  [The golden scan](tests/fixtures/golden_scan.json) records the expected result.

## Invariants

- Normalize keys to Papyrus codes (keyboard 1–237, mouse 256–265, gamepad 266–281).
- A user value replaces its default. Keep one bind per control with the default
  preserved as a layer.
- For MCM and SKSE, `Keybind.mod` identifies the mod that first shipped the
  declaring file. For `controlmap.txt`, the winning provider owns the whole
  map ([#22](https://github.com/glitchwerks/mo2-keybind-manager/issues/22)).
  The bundled fallback belongs to Vanilla.
- Exclude **Unbound** and **No key yet** binds from the conflict engine.
- Identify SKSE keys only through explicit rules. Never infer them from setting names.
