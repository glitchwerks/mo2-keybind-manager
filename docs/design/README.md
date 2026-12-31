# Keybind Manager architecture

This guide covers the MO2 plugin and the optional Magelight viewer, including
the save-aware snapshot contract (#107) and standalone browser viewer (#108).
For installation see the [README](../../README.md#install). For tests
and releases see [Contributing](../CONTRIBUTING.md). Version sources are
`keybind_manager/plugin_tools.py:L9-L9` and `Magelight/KeybindManager/manifest.json:L1-L6`.

## Two ways to scan

| Entry point | Inputs and timing | Result |
| --- | --- | --- |
| **Tools → Keybind Manager** | MO2 lists saves and captures the active profile on the UI thread. A worker reads files, optionally including the selected save. | A modeless dialog with sources, warnings and conflicts. Changing a context reuses the parsed rows. |
| **Launch through MO2** | With the companion enabled, the launch callback takes a fresh snapshot for `skse64_loader.exe` or `NolvusLauncher.exe`. It resolves and validates the active profile's explicitly published save choice when present. | A filtered JSON export in Overwrite for the [in-game viewer](in-game-keybind-viewer.md). The callback allows launch even if export fails. |
| **Tools → Publish snapshot to viewer** | The user explicitly publishes the successful dialog scan, with or without a selected save. | The same export format, with the save choice remembered separately for the active profile. |

See `keybind_manager/plugin_tools.py:L25-L164` and `L208-L245`,
`keybind_manager/ui/dialog.py:L964-L1050`, and
`keybind_manager/viewer.py:L125-L220`.

The dialog starts on a dedicated scanning page with the profile and a close
action. The first successful scan applies the restored settings, counts,
warnings and filtered rows before presenting the main page. Initial capture
or worker failures expose a retry on the scanning page. Subsequent rescans
display the scan status in the table while retaining the surrounding controls
and choices (#93).

### Capture and file priority

[OrganizerVfs](../../keybind_manager/vfs.py) sorts Data file origins with
Overwrite first, then mods by descending priority, then game Data. ENB and
ReShade use a separate search through Overwrite's Root folder, active Root
Builder mods and the game directory. For quest defaults, the declaring plugin
and later patches that list it as a master are ordered by plugin load order.
A winning file copy and a winning quest record are separate decisions.
See `keybind_manager/vfs.py:L235-L256` and `L266-L325`.

[Capture](../../keybind_manager/snapshot.py) records paths, origins, directory
listings and plugin candidates. It leaves file contents for the readers. This
lets the dialog worker use a `SnapshotVfs` without calling MO2. The scanner
warns about uncaptured lookups. Tests use `DirVfs` over synthetic profiles
(`keybind_manager/snapshot.py:L1-L13` and `L101-L131`,
`keybind_manager/scanner.py:L95-L99`, `keybind_manager/vfs.py:L126-L165`).

### From a source to a row

The [parser registry](../../keybind_manager/parsers/__init__.py) covers file
sources, supported plugin defaults and detection of save-bound MCMs.
[The scanner](../../keybind_manager/scanner.py) adds the save reader only
when a save is selected. A parser failure becomes a warning so other sources
can still contribute (`keybind_manager/scanner.py:L60-L83`).

A row's **owner** determines the mod label and same-mod comparisons. Its
**source** records where the displayed value came from. Layers retain
superseded values or copies when available. For example, patching a keymap
can change the source without changing the owner
(`keybind_manager/model.py:L69-L113`, `keybind_manager/conflicts.py:L44-L51`).

| Source | Resolution | Evidence |
| --- | --- | --- |
| MCM Helper | The original declaration identifies the owner. A user INI value takes precedence over the default. Hotkey definitions without a matching registration show **No key yet**. | `keybind_manager/parsers/mcm_common.py:L110-L125`, `keybind_manager/parsers/mcm_keymaps.py:L31-L60`, `keybind_manager/parsers/mcm_hotkeys.py:L80-L108` |
| SKSE settings | Explicit rules supply config paths and setting names. Later files in a rule can override individual settings. The first available config's original provider owns the bind. | `keybind_manager/parsers/skse_rules.py:L162-L210` |
| ENB and ReShade | Read the winning INI's input section. Lower copies can supply layers for the same key. The earliest matching origin determines the owner, with the INI type used for game-root or Overwrite origins. These keys start in Global. | `keybind_manager/parsers/game_root.py:L15-L41` and `L57-L65` |
| Game controls | One winning loose map owns the entire table. Without a loose map, Vanilla owns the fallback. Readable custom text changes matching context, event and device entries. | `keybind_manager/parsers/controlmap.py:L212-L283`, `tests/test_controlmap.py:L99-L122` |
| Quest defaults and saves | The [quest rules](../../keybind_manager/rules/plugin_defaults.json) map a plugin, quest and script property to an action. Both the plugin and save readers use these mappings. The reader checks the latest matching record first. A saved value or explicit clear replaces the matching default and retains its source as a layer. | `keybind_manager/parsers/plugin_defaults.py:L36-L114`, `keybind_manager/parsers/save_keys.py:L129-L175`, `keybind_manager/scanner.py:L102-L118` |

### What a save can establish

The dialog enumerates local profile saves if enabled, otherwise the game's
shared saves. The [save browser](../../keybind_manager/ui/save_browser.py)
uses the [bounded header reader](../../keybind_manager/save_browser.py) to
list and filter metadata, and reads the highlighted screenshot on demand.
The browser commits one exact path or an empty selection when accepted.
Highlighting, filtering, refreshing and canceling do not invoke the scanner.
The main dialog remembers the selection by path across rescans, clears a
missing selection and reports the reason. The ESS reader and SKSE co-save
handler can contribute independently. A valid saved key or explicit clear
supersedes the OBody quest default. A missing or ambiguous value cannot
confirm a key (`keybind_manager/vfs.py:L204-L222`,
`keybind_manager/ui/dialog.py:L498-L524`, `tests/test_save_keys.py:L78-L128`,
`tests/test_plugin_defaults.py:L284-L311`, `tests/test_hotkey_handlers.py:L201-L215`).

The save-bound MCM detector identifies candidate owners. The selected-save
worker analyzes winning compiled scripts, including uniquely attributable
active archive entries, for named SkyUI keymaps. Current values require a
verified typed saved member, saved global or exact JSON store. MCM Helper
saved globals and integer auto-properties use their config locator and exact
attachment. Existing explicit sources retain priority. Plain MCMs with
recovered controls keep a partial coverage limitation. Helper limitations
track unresolved declared controls. See [offline key discovery](generic-key-discovery.md)
and issue [#103](https://github.com/glitchwerks/mo2-keybind-manager/issues/103).

### Behavior handlers and conflict checks

1. [Handlers](../../keybind_manager/handlers/__init__.py) detect the winning DLL
   and transform parsed rows before framework exclusions and context rules.
   When its DLL is present, Extended Hotkey System keeps keyboard and mouse
   Gameplay Hotkey1–8 as evidence. They are **Unconfirmed** until the
   handler validates the co-save's assignment records, then
   **Replaced**, even for an empty assignment list. Saved assignments contribute
   their own rows. Gamepad slots keep their ordinary behavior
   (`keybind_manager/handlers/extended_hotkeys.py:L37-L103`,
   `tests/test_hotkey_handlers.py:L69-L93`).
2. The scanner excludes library mods, applies context rules and merges defaults.
   `reapply` resolves [context overrides](context-overrides.md), numbers rows
   and rebuilds findings. Numeric IDs belong to one result. Stored overrides
   use owner and setting (`keybind_manager/scanner.py:L84-L138` and `L173-L179`,
   `keybind_manager/model.py:L106-L113`).
3. Confirmed exact matches, overlaps and modifier warnings require a chord with status
   `DEFAULT` or `SET_IN_GAME`. A quest's `PLUGIN_DEFAULT` is only a starting
   value. Global participates across contexts. A group with one owner becomes
   a **Same mod** note. A separate pass reports unpaired modifiers even though
   they lack a chord (`keybind_manager/model.py:L29-L45` and `L111-L113`,
   `keybind_manager/conflicts.py:L28-L110`).
4. With **Include assumed** enabled, the dialog checks included mods again
   with plugin defaults included. It adds only conflicts and overlaps involving
   those defaults, with a separate count. Saved keys and explicit clears still
   take precedence (#50, `keybind_manager/view.py:L271-L300`,
   `keybind_manager/ui/dialog.py:L655-L676`, `tests/test_dialog.py:L1171-L1224`).

### Which rows does each view use?

| View | Scope |
| --- | --- |
| [Visibility](context-sidebar.md) and summary | Hiding a context removes its bindings. Hiding a mod removes its bindings across contexts before both conflict passes. The Visibility dialog uses the full scan so hidden mods remain available for restoration (#77, #113). |
| [Table and Add filter](key-filtering.md) | Selecting scope, keys, device, a finding, source kind or winning provenance narrows the rows alongside the search query. The summary and conflict calculation stay intact. Filter chips expose and clear browsing state (#66, #113, #114). |
| Context rules and Viewer key | Both use the full dialog scan, including hidden contexts and mods. Shortcut checks consider eligible keys and modifiers, including supported saved keys. |
| In-game viewer | Uses confirmed active chords from the launch scan or explicitly published dialog scan after applying overrides and excluding hidden contexts and mods. The snapshot includes supported saved assignments when explicitly selected. Table filters remain browsing state. |
| Offline browser viewer | Opens or exports the current successful dialog scan with the same viewer assets, visibility rules, save selection and coverage. A standalone HTML document embeds the snapshot and supports importing compatible local viewer JSON. |

Table groups use their key code or mod name as an identity within the
selected grouping mode. The dialog records collapsed identities for the
session and restores them after rebuilding the filtered group model.
Grouping and collapsing leave the scan and its totals intact. A detail-pane
jump expands the target group before selecting the binding (#94).
For numeric key groups, the header shows the base key with its device icon. The
row delegate shows modifiers only, keeping the full chord and code in model data
and the inspector.
Special unpaired and unbound groups, Mod grouping and ungrouped rows retain the
full key/status presentation. The automatic Key column width is measured from
the full scan for the current grouping; a user-sized column survives grouping
changes and rescans (#118).

See `keybind_manager/ui/dialog.py:L526-L535`, `L612-L616`, `L641-L676`,
`L700-L710` and `L729-L766`, `keybind_manager/viewer_key.py:L31-L36` and
`keybind_manager/viewer.py:L125-L173`.

## Release boundaries

[The 1.5.0 tracker](https://github.com/glitchwerks/mo2-keybind-manager/issues/69)
covers summary filters (#66), mod exclusions (#68), readable selected
counts (#72) and sizing the Key column for long chords (#73).
[Live input monitoring](https://github.com/glitchwerks/mo2-keybind-manager/issues/37)
is a separate proposal.

## Background

The [earlier design index](https://github.com/glitchwerks/mo2-keybind-manager/blob/1891d24c6f2d66af22285e23a1cdc5df7ce6f7dd/docs/design/README.md)
preserves the original technical plan and storage research links. This guide
uses the implementation and tests in the repository.
