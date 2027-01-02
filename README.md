# Keybind Manager for Mod Organizer 2

## What it is

Keybind Manager scans supported keybindings in the active Skyrim SE/AE
profile. Open **Tools → Keybind Manager** in Mod Organizer 2 (MO2) to see
which mods share a key and where each binding came from. By default, the
table groups bindings by key and lists conflicts first. MO2 remembers your
grouping and device choices.

Keybind Manager leaves mod bindings and saves unchanged. MO2 stores your
display preferences and context overrides. With the optional viewer enabled,
the plugin also writes a launch export to Overwrite. Saving a viewer shortcut
updates Magelight settings.

[Version 1.5.0](CHANGELOG.md#150---2026-12-26) introduced summary filters
and mod exclusions. [Version 1.6.0](CHANGELOG.md#160---2026-12-27) hides
previously excluded mods. Open **Visibility → Mods** to show them again.
[Version 1.7.0](CHANGELOG.md#170---2026-12-30) adds a searchable save browser,
additional saved-key discovery, unified browsing filters and source provenance filters.
[Version 1.8.0](CHANGELOG.md#180---2026-12-31) adds save-aware in-game and
standalone offline browser viewers, multi-device and File/Disk filters, and
more compact key-group rows.
[Version 2.0.0](CHANGELOG.md#200---2027-01-01) shares one browsing interface
between MO2 and Magelight and introduces local WebEngine support preparation
for the two supported MO2 releases.

## Finding a conflict

1. Press **Ctrl+F** and enter `key:d` for D with any modifiers, or
   `key:d modifier:none` for D alone. Try `action:"open map"` or use
   **Add filter → [Keys](docs/design/key-filtering.md#keys)** to browse.
   Valid queries apply as you type and show a removable filter chip.
2. Use **Add filter → Scope** to pick a context or mod. Global rows can still
   appear because they can conflict with that mod. Select a summary count or
   add a Device, Source or Set in filter to narrow further. Check one or more
   devices to include their bindings. With no devices checked, all rows are eligible.
   Active filter chips let you remove each choice. **Reset** restores the visible results.
3. Open **Visibility** to hide contexts or mods and recalculate conflicts.
   Browsing filters leave summary counts intact.
4. Select a row to compare its winning source and any overridden copies.
   For supported character-specific controls, [choose a save](#checking-a-saved-key)
   before interpreting the results.

**Source** filters the kind of winning data (such as `MCM hotkey`, `SKSE plugin`
or `Skyrim save`). **Set in** filters where that active value came from (such as
`Mod default`, `Overwrite` or `Save game`). Choose `File/Disk` to include all
file-backed values, including external Papyrus JSON keymaps. A saved explicit
clear still counts as Save game provenance even when the row is unbound.
Each picker supports multiple choices and shows counts for the current other
filters, including supported choices with zero matches. You can also type
`source:"MCM hotkey"` or `setin:"Save game"` directly in search for an exact
source kind or provenance.

## Why it exists

Skyrim keybinds are scattered across many places: each mod's MCM menu, MCM
Helper JSON and INI files, `controlmap.txt`, SKSE plugin configs, and the ENB
and ReShade INIs. Nothing lists them together, so a clash between two mods
(or between a mod and a vanilla control) stays hidden until a key does the
wrong thing in game. Keybind Manager reads all of those sources, normalizes
them to one key table, and shows where the same key is claimed twice.

## Install

Version 2.0.0 uses the shared WebView and supports official MO2 2.5.0 and
2.5.2 on 64-bit Windows. Prepare the matching local WebEngine support with
Python 3.11 or newer. Download the ZIPs you need from
[Releases](https://github.com/glitchwerks/mo2-keybind-manager/releases).

1. **WebEngine support** — Close MO2 and extract `keybind-manager-support-2.0.0.zip`
   outside its installation. Follow the [support setup guide](docs/webview-support-setup.md)
   to run the source-only preparation tool for your MO2 version. It downloads
   pinned vendor inputs and verifies their SHA-256 hashes locally.
2. **MO2 plugin** — Extract `keybind-manager-2.0.0.zip` into MO2's `plugins/`
   folder. Check that `plugins/keybind_manager/__init__.py` exists. Start MO2,
   set `webview_support` in **Settings → Plugins → Keybind Manager** to the
   absolute prepared support directory, then restart MO2 and open
   **Tools → Keybind Manager**.
3. **Optional in-game viewer** — With Magelight UI 1.12.0 or newer installed,
   install `keybind-viewer-magelight-0.4.0.zip` as a mod and enable it in your
   profile. The MO2 plugin already includes the exporter. See
   [viewer setup](#optional-in-game-viewer) to check the shortcut before launch.

## How it compares with alternatives

Without this plugin, finding keybind conflicts means one of:

- **Opening each mod's MCM in game** and reading its hotkey page. This misses
  mods that keep keys in files rather than an MCM, and it shows one mod at a
  time, so you compare by memory.
- **Reading config files by hand or with grep.** For file-based keys,
  you have to know which files hold keys, translate key codes yourself, and
  work out which copy wins in a modded load order.
- **Finding conflicts by trial in game**, when a key does two things or nothing.
  This is slow and cannot tell you which mods are involved.

Keybind Manager does the file reading and code translation for you, honors
MO2's virtual file system (winning copy, Overwrite, Root Builder `Root/`
folders), and reports conflicts with source details where available. Select a Skyrim
save to check supported MCM controls and Extended Hotkey System assignments.

## Browsing contexts

In **Add filter → Scope**, toggle contexts and their indented mods, including
Global. Multiple choices include all matching bindings. Choose **All** to
clear the selection. Rescanning the same profile and save retains the available
scope choices.

On wide layouts, choose **Pin scope** to keep the scope list beside the table.
The same scope choices apply in both positions.

**Visibility → Mods** lists each mod once. Clear its checkbox to hide its bindings
from the table, search, Keys picker and scope tree across all contexts.
Counts and conflicts update immediately. Check the box again to restore the
mod in visible contexts. With the mod focused, **Space** or **X** toggles it.
**Visibility → Contexts** lets you do the same for an entire context.
Use **Restore all** to include all hidden contexts and mods again.

MO2 remembers hidden mods. Reopen **Visibility** to see or restore them.
Changing visibility keeps your other browsing filters. If you hide the last
selected mod, Scope returns to **All**. The viewer shortcut check uses the
full scan, and the launch export applies saved mod and context visibility.

On wide layouts, drag table column headers to change their order, or focus a
header and press **Alt+Left** or **Alt+Right**. Click a column header to sort by
its values. Use **Group by** to group bindings by any table column, or choose
**None** for an ungrouped table. The compact layout continues to show Key and
Binding together.

**Group by Key** shows the base key once per header, with
a device icon and binding count. Each binding row shows its
modifier chips (or **No modifiers**) alongside the mod and action. Conflict
groups have a severity icon and accent. Hover over a header for its full device
name and conflict details. Unpaired and unbound rows retain their status, and
the inspector shows the selected binding's complete chord and code.
Other grouping choices and **None** show complete chords and codes in every row.

Click a group header to collapse or expand its rows, or focus it and use
**Space** or **Enter**. Filter changes and new scan generations reopen the groups.
Collapsing a group leaves its bindings in the totals and conflict checks.
Jumping to a binding from the details pane opens its group automatically.

## Opening files

The inspector groups binding, findings, context, source and overridden sources.
Drag the divider beside the inspector on wide layouts to adjust its width,
or focus the divider and press **Left** or **Right**. Collapse the inspector
to give the table more room, then reopen it to return to the selected binding.
MO2 remembers the column order and inspector width.

**Open source file** opens a text source in VS Code at the recorded line
when available. To use another editor, set
Settings > Plugins > Keybind Manager > `editor_command` to its command line, with
`{path}` and `{line}` where the file and line go:

| Editor | `editor_command` |
|---|---|
| Notepad++ | `"C:\Program Files\Notepad++\notepad++.exe" -n{line} "{path}"` |
| Sublime Text | `"C:\Program Files\Sublime Text\subl.exe" "{path}:{line}"` |

If the editor cannot start, the plugin asks Windows to open the file in its
default app and shows the setting and line when available. Check the path
before editing. It points to the physical file, which may belong to a patch,
Overwrite or the plugin itself.

## What it reads

| Source | Files | Notes |
|---|---|---|
| MCM Helper hotkeys | `MCM/Config/<Mod>/keybinds.json` + `MCM/Settings/keybinds.json` | the winning user file may come from Overwrite or a mod |
| MCM Helper keymaps | `MCM/Config/<Mod>/config.json` + `settings.ini` + `MCM/Settings/<Mod>.ini` | user value replaces default; modifiers paired |
| Vanilla controls | winning `Interface/Controls/PC/controlmap.txt`, else the bundled vanilla table, with supported text remaps applied | contexts from block order and headers; `!0,Event` references resolved |
| SKSE plugins | INI, JSON and supported flat YAML files named in the [plugin rules](keybind_manager/rules/skse_keybinds.json) | modifiers as a second setting, a value table, on/off flags or combo values like `0x2A+0x2F` |
| ENB | `enblocal.ini` `[INPUT]` in the game folder or a Root Builder `Root/` folder | VK codes; `KeyCombination` held with the keys ENB documents as combinations; Global |
| ReShade | `ReShade.ini` `[INPUT]`, same folders | `vk,ctrl,shift,alt`; Global |
| Plugin default | Enabled ESP, ESM and ESL quest records | OBody NG's Presets list key, including changes from patches |
| Save game | Selected Skyrim SE/AE `.ess` | OBody NG's Presets list key for the selected character |
| Extended Hotkey System (EHS) | Matching `.skse` co-save beside the selected `.ess` | Saved keyboard and mouse Favorites for normal and vampire forms |
| Papyrus MCM keymaps | Winning loose or archived `.pex`, selected `.ess`, and verified `JsonUtil` stores | named keymaps with a uniquely resolved current integer value |
| MCM Helper saved keymaps | `config.json`, selected `.ess` and winning script metadata | exact saved globals and verified integer auto-properties |
| Can't read | Remaining plain SkyUI MCMs and unsupported save-bound keymaps | partially read mods retain their unresolved coverage warning |

**Vanilla controls** appear under the provider of the winning `controlmap.txt`.
Each copy replaces the whole map. A value of `0xff` leaves that device unbound,
even if another copy assigns a key. If no loose file wins, the controls appear
under **Vanilla**. The [bundled fallback](keybind_manager/assets/README.md#vanilla-controls)
is a consensus of ten mod-supplied maps. Verify uncertain assignments in game.

**In-game remaps** have limited support. The plugin looks for
`ControlMap_Custom.txt` in the game's Documents directory, then in the game
folder. It overlays readable control-map text by context, event and device.
A binary file containing null bytes or a file with no readable entries
produces a warning and leaves the base map in place. Check remaps in game
if the displayed key differs.

### Checking a saved key

Open **Browse saves…** beside **Rescan**. The browser lists the current MO2
profile's local saves, or shared saves when local saves are off, newest first.
Search by character, location, save name or date, or filter by character or
save type. Highlight a save to see its screenshot, level, playtime, save time
and whether its matching SKSE co-save is available. Browsing reads only save
headers and the selected thumbnail.

Choose **Use save** to scan the selected file. **Cancel** keeps the existing
selection, **Clear selection** returns to the profile-only scan, and
**Refresh** reloads the list. Hover over the selected save button for its full
path. **Rescan** reads the selected file again if it is still in the profile.
Closing Keybind Manager clears the selection.

**Viewer key…** checks the shortcut against the selected save's bindings.
With the save-aware viewer, choose **Tools → Publish selected save
to viewer** after a successful scan to include supported save and co-save keys.
The viewer identifies the published snapshot and its coverage. Skyrim's loaded
save is unknown to the viewer. The earlier 1.7.0 plugin and 0.2.0 viewer used
profile-only launch scans.

Search for **OBody**. A **Save game** row shows the saved key and participates
in conflict checks. An explicit clear shows **Unbound**. The details pane
shows the profile, save and any plugin default for the same control. Changes
made after that save are outside the scan.

The scanner opens saves read-only. It supports version 12 Skyrim SE/AE saves
with form version 77 or 78, uncompressed or compressed with zlib or LZ4.
The file and decompressed body are each limited to 128 MiB. If the saved
value is missing, ambiguous or unsupported, check **Warnings**. A plugin
default may still be available.

**Plugin default** shows the initial key from the winning quest record.
For example, OBody NG 5.2.0 ships with **O**. Your character may use a different
key. Enable **Include assumed** to check for possible conflicts and
overlaps when no save is selected or the save cannot confirm a key. For
example, OBody's default **O** may overlap Open Animation Replacer's
**LShift + O**. Select either row for details. The count beside the checkbox
is separate from confirmed totals. Save warnings remain visible.

The setting starts off and is remembered when you close the dialog. A saved
key always takes precedence, even when it matches the default. **Unbound**
suppresses the default entirely.
The mod can still appear under **Known limits** when the saved key is unknown.

Selecting a save also discovers named SkyUI keymap controls from compiled
Papyrus scripts and reads their uniquely identified saved integer values,
globals or exact declared JSON stores. MCM Helper's saved global and integer
auto-property controls use their declared locator. These rows show their
source and declaration in the details pane. Mods with further possible
controls remain under **Known limits** as partially read. Script conditions,
modifiers, ambiguous attachments and custom computed values can require
in-game verification. No native companion is required.

Select the row to see the declaring plugin, quest, script property and winning
file. You can show a binary plugin or save in its folder or copy its path.
Opening either in the text editor is disabled.

### Checking Favorites hotkeys

When the active profile supplies `SKSE/Plugins/ExtendedHotkeySystem.dll`, the
scanner treats keyboard and mouse mappings for Gameplay **Hotkey1–8** as
conditional. These rows retain the winning control map and source line.
Gamepad controls, the Favorites assignment modifier and other mods' uses of
the same keys still count.

Select a save to check its matching SKSE co-save. For example, picking
`Hero.ess` reads `Hero.skse` in the same folder. With a readable EHS record,
the original slots show **Replaced**. For these slots, conflict checks and
**Viewer key…** use only saved EHS assignments. Assigning **1** leaves
**Num 1** independent.
The details show the save, profile and saved item slot or spell/shout FormID.
The scanner cannot verify that the target still exists in game.

An empty list means the save has no EHS hotkeys. Without a selection, the
original slots show **Unconfirmed** and the picker warns that assignments are
unknown. A missing or invalid co-save also produces a warning. Support covers
[EHS 1.1.0 serialization version 2](https://github.com/Vermunds/ExtendedHotkeySystem-SE/blob/9bb41a90024ac7f6c1cab8a98e779b1197f18090/src/Serialization.cpp)
in SKSE format 1 files up to 128 MiB. DLL presence indicates profile setup.
Check the SKSE log to confirm the plugin loaded.

## Conflict levels

Global bindings are checked against every visible context. Left and right
modifiers count separately.

Select a summary count for conflicts, overlap warnings, modifier warnings,
unbound keys or unpaired modifiers to filter the table. Use **Tab** and
**Space** for keyboard access. Select the same count again to clear it.
Other filters stay in effect, so the table may show fewer rows than the total.
The adjacent Binds and Sources counts are informational.

| Level | Rule |
|---|---|
| Conflict | same key, same modifiers, same context, different mods |
| Same mod | one owner for every bind in a conflict, overlap or modifier warning |
| Overlap | same key and context, bare vs with modifiers (G vs LShift + G) |
| Modifier warning | a bare key that another bind uses as its modifier |
| Assumed | possible conflict or overlap involving a plugin default when **Include assumed** is on |
| Unpaired | a modifier setting with no key to pair with |

## Setting a context yourself

Use the inspector's **Edit context** for a single binding. Open
**Tools → Context rules** for a mod-wide default that includes new bindings.
Individual choices take precedence. **Use detected/mod setting** removes the
individual choice, so a mod-wide setting can still apply. Choose **Detected**
on the mod row to remove that setting too.

[Context overrides](docs/design/context-overrides.md) take effect immediately
and are shared across profiles in the same MO2 instance. They change where
an eligible key is checked. A context change alone cannot confirm a plugin default.

## Shared browsing interface

Version 2.0.0 uses the same browsing application in MO2 and
Magelight. Search, filters, grouping, findings and the binding inspector use
the shared components. The desktop host supplies native scan, save selection,
source and settings actions. The game reads the published snapshot.
The v1.8 external browser tools have been retired. A synthetic browser preview
remains available for development and verification.

## Optional in-game viewer

After [installation](#install), check that the mod's `Magelight/KeybindManager/`
folder appears under Data in MO2. Press **F11** by default in Skyrim to browse by mod,
search actions or chords, filter by scope, keys, device, source and findings, and
inspect published binding details. The viewer remembers browsing choices per
profile when local storage is available. **Reset** shows all visible bindings.

With the companion enabled, **Tools → Viewer key…** in Keybind Manager checks the shortcut
against the full profile, including hidden contexts and modified chords. Type a
key name to narrow the list or click **Capture key** and press a key. **Esc**
cancels capture. [Magelight's viewer shortcuts](https://github.com/Severause/MagelightUI/blob/main/docs/TROUBLESHOOTING.md#magelightjson)
accept one key. A modifier combination leaves the previous choice intact.

**In use** marks keys with known assignments. Select one to see the mods,
actions and contexts before choosing **Save anyway**. **Reserved** keys
cannot be saved. Choose **Launcher only** to disable the shortcut.
Saving updates Magelight settings for every profile
using the same file. Launching `skse64_loader.exe`
or `NolvusLauncher.exe` through MO2 refreshes
the paired `viewer.json` and `projection.json` files in
`Overwrite/SKSE/Plugins/KeybindManager/` with context overrides applied.
**Refresh** in game rereads the publication. Relaunch through MO2 to scan again.
The shared viewer can also read an older exporter with reduced analysis and a
clear legacy notice.

Explicit save publication was introduced in viewer 0.3.0 and the 1.8.0
exporter. Launch rescans the published save
if its file and optional co-save are still unchanged in the active profile.
Choosing a different save or clearing the selection invalidates the published
save snapshot. Choose **Tools → Publish profile-only snapshot to viewer** with
no save selected to publish the profile instead. Missing or changed published
saves fall back to profile-only data with a notice. Hidden contexts and mods
are excluded. Coverage reports confirmed active rows, explicit clears,
other rows, recovered save-backed rows and unread or partial sources.

Run `python tools/package_viewer.py` to build the viewer mod, a copy of the
plugin stamped with the viewer version, and a standalone development browser
preview in `dist/`. The preview uses synthetic data and works without Skyrim. See the
[viewer guide](docs/design/in-game-keybind-viewer.md) for testing these builds.
The [testing guide](docs/CONTRIBUTING.md#testing) covers the automated viewer tests.

## Adding an SKSE plugin

Add an entry to `keybind_manager/rules/skse_keybinds.json` (the format is in
its `_comment`) and a case to `tests/test_skse_rules.py` shaped like the real
file.

SkyrimNet's native hotkeys use Windows virtual-key codes stored in
`SKSE/Plugins/SkyrimNet/config/Hotkey.yaml`. The selected save's mode flag
determines whether the native configuration or the Papyrus MCM hotkeys are
active. Without a verified mode, assignment evidence is unconfirmed.

## Adding a mod behavior handler

Use a handler when a mod changes how the game interprets existing bindings.
Register its module in `keybind_manager/handlers/__init__.py`. Follow
`keybind_manager/handlers/extended_hotkeys.py` for the module name, DLL path
and save support flag. The worker passes immutable parsed rows, the winning
DLL owner, the selected save path and the profile to `apply`. Return a
`ParseResult` with the full replacement list and any warnings. Preserve
unaffected rows and source details. The scanner applies framework exclusions
and context rules to the resulting rows before user overrides and conflict
checks. Add synthetic cases to `tests/test_hotkey_handlers.py`.

For SKSE co-saves, use `iter_records` in `keybind_manager/parsers/skse_cosave.py`.
Pass the plugin ID in on-disk byte order, a label for diagnostics and an exact
record count when the source has a fixed count. Consume the entire iterator
before reporting bindings.
The reader checks container boundaries and skips other plugins. Keep record
tags, supported versions and payload validation in the mod handler.

## Adding a plugin default

Copy the OBody NG entry in `keybind_manager/rules/plugin_defaults.json`.
Set `plugin` to the declaring filename, `local` to its local FormID (one to
six hexadecimal digits without a load-order prefix), and `editor_id` to the
quest's Editor ID. Set `script` and `prop` to the attached script and integer
auto-property. Give the control a unique `action` label within its mod.

Verify that the script uses the integer as a single Papyrus key code and
add a synthetic record to `tests/test_plugin_defaults.py`. The scanner reads
the key from the winning plugin record. The same mapping identifies saved
values and explicit clears. Rescan after editing. Invalid entries produce
warnings and leave other mappings available.

## Development

See the [architecture overview](docs/design/README.md) for the scan pipeline,
source ownership, dialog and viewer. Start with the
[contribution guide](docs/CONTRIBUTING.md) for issue templates,
coding conventions, test commands, branches, commits, pull requests and releases.
Use its [issue planning and triage](docs/CONTRIBUTING.md#planning-work) and
[draft PR workflow](docs/CONTRIBUTING.md#draft-pr-workflow) for contributions.

The core uses the Python standard library. The dialog uses PyQt6 and the
locally prepared WebEngine support for MO2 2.5.0 or 2.5.2.
Follow the [testing instructions](docs/CONTRIBUTING.md#testing) to run the
Python and viewer suites with the same settings as CI.
Install the pinned Ruff development tool with
`uv pip install -r requirements-dev.txt`, then run
`python -m ruff check .` and `python -m ruff format --check .` before pushing.
See the [Python standards](docs/CONTRIBUTING.md#python-standards) for conventions
and the testing instructions for automatic fixes.

### Embedded MO2 WebView qualification (#139)

The opt-in `python -m tools.probe_mo2_webview --help` command tests the
existing viewer in a temporary MO2 Qt WebEngine host. See the
[prototype guide](docs/design/mo2-webview-prototype.md) for the pinned
binding requirements, local report and verification procedure. Prepare local
support archives for the qualified MO2 2.5.0 and 2.5.2 runtimes with
`python -m tools.webview_dependencies --help`. The probe can reuse a verified
local renderer cache assembled from the installed MO2 files.

### Shared viewer data contract (#140)

The [shared projection design](docs/design/shared-ui-projection.md) describes
schema 3, compatibility with legacy viewer exports and the synthetic v1.8
parity corpus. Run `python -m unittest tests.test_projection_publication`
to check the corpus and paired publication. The existing Node viewer suite
also tests the version compatibility contract.

### Shared browsing UI (#141)

Run `node --test tests/browse-model.test.cjs tests/shared-browse-dom.test.cjs`
with Node.js 22+ and a local Chromium browser to verify the unified frontend.
The [shared browsing verification guide](docs/design/shared-browsing.md)
describes the portable synthetic host review and the MO2/Magelight checks.

### Shared desktop integration (#142)

To use the shared interface inside a supported MO2 2.5.0 or 2.5.2 installation,
follow the [local support setup guide](docs/webview-support-setup.md). Build the
source-only preparation ZIP with `python -m tools.package_support`, or run the
preparation tool from the checkout. Its `--vendor-cache` mode downloads the
exact pinned upstream archives and `--offline` uses existing verified inputs.
In MO2's Keybind Manager plugin settings, set `webview_support` to the absolute
prepared directory and restart MO2. Open Keybind Manager from Tools. The shared viewer is the
desktop interface. If support is unavailable, Keybind Manager reports the
configuration problem. A renderer failure after opening offers Retry and Close.

Run `python -m tools.live_shared_mo2 --help` for the temporary installed-host
verification, using a representative profile and explicit save. It exercises
the production tool entry with local support and restores the previous plugin,
profile and viewer publication. Keep the reports and publication evidence local.
Run `node --test tests/mo2-adapter.test.cjs` to check the desktop bridge.

### Shared Magelight integration (#143, #149)

Run `python -m tools.live_magelight --help` for the interactive installed-host
qualification of the exact companion package and both published snapshot files.
It stages the candidate with MO2 closed, waits for the in-game input checks,
then restores the original profile, publications and temporary installation.
Use `node --test tests/viewer.test.cjs tests/shared-browse-dom.test.cjs` for
the file-read adapter contract and packaged shared browsing behavior. Set
`KEYBIND_PYTHON` to the project interpreter when the active `python` command is
not the project environment.

### v2.0 cutover qualification (#144)

Run `python -m tools.cutover_baseline --output dist/cutover-baseline.json`
with Node.js available. The report compares the frozen v1.8 parity corpus
against the Python analysis and shared JavaScript browse model, measures
specific synthetic scan, projection and browse operations, and records
publication sizes. Use a new output file for each run. The report is a
synthetic baseline; installed-host renderer and physical input measurements
are tracked separately in #144.

### Offline keybind discovery (#103)

Run `python -m tools.probe_cosave_records --help` to inventory all co-save
record metadata, `python -m tools.probe_key_registrations --help` to inspect
saved key and control subscriptions against a local MO2 profile, and
`python -m tools.probe_discovery_coverage --help` to summarize existing local
registration and MCM observation reports. Use
`python -m tools.probe_pex_calls --help` to inspect typed calls in candidate
loose Papyrus scripts, and `python -m tools.probe_pex_saved_values --help`
to resolve typed member, reference and indexed array candidates against selected saves.
`python -m tools.probe_pex_coverage --help` compares candidate-level results.
`python -m tools.probe_jsonutil_keymaps --help` measures typed external JSON controls.
The PEX diagnostic also accepts a profile archive list and actual game Data
folder for unique BSA script lookup. `python -m tools.probe_global_keymaps --help`
resolves typed Papyrus globals from the selected saves, and
`python -m tools.probe_papyrus_gap_coverage --help` combines the scoped offline
evidence, including unresolved controls and named saved key values.
The [offline discovery guide](docs/design/generic-key-discovery.md) covers
the commands, evidence limits and private diagnostic reports.

### SKSE runtime keybind research (#101)

For a Skyrim SE 1.5.97
runtime experiment, build the optional KeybindDiscovery SKSE DLL with CMake
and CommonLibSSE. `python -m tools.probe_passive_keybinds --help` describes
the opt-in passive registration observer and report validation. Stage the matching
request before launch; the experimental 0.3.3 DLL requires exact SKSE 2.0.20
compatibility and controlled live verification. `python -m tools.probe_registry_snapshot --help`
compares direct runtime subscriptions with the selected co-save and previous passive report.
`python -m tools.probe_runtime_capture --help` compares engine control mappings,
sampled Papyrus input queries and native listener ownership hints.
`python -m tools.probe_mcm_keymaps --help` covers the
earlier laboratory automatic capture of registered SkyUI MCM pages and keymaps.
See the [runtime research guide](docs/design/skse-key-discovery-research.md) for the bounded experimental workflow.

### Testing dialog interactions

Run `REQUIRE_QT=1 QT_QPA_PLATFORM=offscreen python -m unittest tests.test_native_controls tests.test_shared_dialog -v`
in Bash to exercise the dialog against synthetic profiles without launching MO2.
The same tests run under normal test discovery. Shared browsing interactions run
in `tests/shared-browse-dom.test.cjs` against the canonical renderer.

For shortcuts, start with focus on another control and check where focus lands.
Use PyQt6 `QTest` to type and click visible widgets. Check the resulting rows,
selection or detail text. Calling a handler directly can hide a disconnected
signal. For example, the Ctrl+F test waits for typing to update the table
through the filter timer. Use a bounded wait that processes Qt events for
asynchronous changes. Derive click positions from widget geometry and the
active Qt style. Mock external effects such as clipboard writes and file
manager launches at the OS boundary.

### Release UI checks

From the repository root with PyQt6, Node.js and Chromium installed, run
`python -m tools.release_checks`. The [runner](tools/release_checks.py) uses
offscreen Qt native controls and the shared browser suites with synthetic
profiles. It writes `dist/ui-release.md` for the GitHub Actions summary.

The report maps [#79](https://github.com/glitchwerks/mo2-keybind-manager/issues/79)
to named tests. A scenario may cover multiple IDs. Each ID requires all
its scenarios to pass. Missing, skipped and failed scripts make the command
fail. A failed assertion counts as exercised. Missing and skipped checks
do not. Checks 05 and 06 verify complete key cells and the responsive layout
with the inspector expanded and collapsed (#81).
Check 12 also verifies the rendered gap between mod names and checkboxes
at 140 px and 290 px list widths (#85). The Python 3.11 CI job uses
PyQt6 and Qt 6.7.1 to reproduce the MO2 layout. The other jobs use current
PyQt6 releases.
Additional 1.4 checks cover the context tree and viewer shortcut picker.
Additional #113 checks cover the unified filter chooser, pinned scope,
visibility, Reset and the inspector.

Before each release, [review UI automation candidates](docs/CONTRIBUTING.md#review-ui-automation-candidates).
Compare new interactions and manual test results with existing coverage,
then record the outcome in the release tracker or PR.

### Live MO2 release checks

Run the installed-plugin checks from a Windows terminal with MO2 closed and
the qualified support bundle available:

```bash
python -m tools.live_shared_mo2 --mo2-dir "C:/Modding/MO2" \
  --instance-dir "C:/Modding/MO2" --profile "Test" \
  --overwrite "C:/Modding/MO2/overwrite" --save "C:/Modding/Saves/Test.ess" \
  --support "C:/Modding/WebViewSupport" --renderer-cache "C:/Modding/WebViewCache" \
  --report dist/live-shared-ui.json --classic-retired
```

Use `--instance` for a named instance and `--instance-dir` for its actual
base directory. The command requires a pre-existing profile and exact local
save path, and checks both profile-only and save-aware results.

The [runner](tools/live_shared_mo2.py) temporarily installs the candidate and
starts the actual shared tool in the requested profile. It exercises the
rendered results, native actions, publication and reopened dialog state,
then restores the installation, settings, profile and publication. An existing
MO2 session blocks the command.

Pass `--plugin-zip` with the built candidate ZIP to verify and install the
exact archive. Use `--restart-persistence` with that option on an isolated
portable MO2 installation to check stored browsing preferences across two
additional process launches and restore the starting INI.

The report and supporting evidence are written to the requested local output.
`--timeout` sets the maximum seconds per launch (default 600). Review blockers
and restoration results, and keep the evidence private. Follow the
[release evidence checklist](docs/CONTRIBUTING.md#check-release-evidence)
for interactive host checks and sign-off.

### Fixtures and packaging

The golden scan (`tests/test_golden.py`) reproduces the mockup's 19 binds and
summary counts; after an intended change, regenerate `golden_scan.json` with
`UPDATE_GOLDEN=1 python -m unittest tests.test_golden` and review the diff.

See [plugin assets](keybind_manager/assets/README.md) for the vanilla table.
Run `python tools/build_vanilla_table.py "path/to/controlmap.txt"` to rebuild
it from a local file. Additional input paths enable consensus mode.

Build the release plugin ZIP with `python tools/package_plugin.py`, the
Magelight viewer with `python tools/package_viewer.py`, and the source-only
support preparation ZIP with `python -m tools.package_support`.

### Deploying to MO2

To test a working copy in MO2 without building a zip, copy `.env.example` to `.env`
and set `MO2_DIR` to the MO2 install folder (the one that contains `plugins/`), then run:

```bash
python tools/deploy.py --dry-run  # preview only
python tools/deploy.py            # replace plugins/keybind_manager
```

Deployment replaces the entire `plugins/keybind_manager/` folder in each
target. Back up any local changes first. A failed copy can leave a partial
install. Fix the reported problem and rerun deployment before restarting MO2.

To deploy to several MO2 installs at once, separate the folders with `;`
(for example `MO2_DIR=C:/Modding/MO2;D:/Test/MO2`). Every folder is checked first and
nothing is copied if any is invalid. If a copy to one folder fails, the others are still
deployed and the script exits 1. `--dry-run` previews every target.

Deploy also writes a `BUILD` stamp into the installed folder: the git short SHA of the
working copy, with `-dirty` appended if tracked files have uncommitted changes. The
dialog title shows it (for example `Keybind Manager 2.0.0.0 · abc1234-dirty`), so you can
tell which build MO2 is running. Release zips have no `BUILD` file, so their title shows
only the version.

### Checking in MO2

Use the installed release or the deployed working copy. Restart MO2 and
confirm the version and any build stamp before testing.

1. Tools > Keybind Manager opens a scanning page with the current profile.
   Confirm that the populated interface appears together after the first scan,
   then review any warnings. A failed initial scan offers a retry.
2. Select a Skyrim save and check OBody NG's Presets list key against the MCM
   for that save. Clear the selection to check the plugin default again.
3. For patched MCM and SKSE settings, the original mod stays listed and the
   path points to the winning copy. For `controlmap.txt`, the sidebar, Mod
   column and details show the winning provider. Earlier files appear under
   Overridden copies.
4. For a text source, check that **Open source file** opens the configured
   editor at the recorded line. For a save, check that editing is disabled.
   **Show in folder** and **Copy path** should use the physical path.
5. Closing and reopening keeps the window size and Group by choice.
6. MO2's own windows keep their theme after the dialog closes.
7. With EHS enabled, compare a save with no assignments against a separate
   save with a favorite assigned to **1**. Check the picker for **1** and
   **Num 1**, then clear the selection and check for **Unconfirmed**.

## License

GPL-3.0, see [LICENSE](LICENSE).
