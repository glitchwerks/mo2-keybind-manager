# Generic key discovery

The [#101 prototype](https://github.com/glitchwerks/mo2-keybind-manager/issues/101)
measures how much of the unsupported plain SkyUI MCM inventory can be discovered
from generic SKSE event registrations and rendered MCM keymaps. It pairs an
offline co-save reader with an optional Skyrim SE 1.5.97 native SKSE companion
for recipient resolution and automatic MCM capture. The tools produce private
diagnostic evidence for evaluating future binding sources.

## Evidence available from the co-save

SKSE stores the registered key and control event listeners by recipient VM
handle. The shared registration tables contain one record per subscribed key
or control and a set of recipient handles. The saved plugin table supplies the
full and light plugin indices used to map those handles on load.
See [SKSE core serialization](https://github.com/ianpatt/skse64/blob/master/skse64/InternalSerialization.cpp)
and [the registration format](https://github.com/ianpatt/skse64/blob/master/skse64/PapyrusEvents.h)
(fetched 2026-12-27).

The [prototype reader](../../keybind_manager/parsers/skse_registration.py)
consumes the SKSE core block (UID 0), requires the `PLGN` version 0 table and
complete `KEYR` and `CTLR` version 1 sections, and handles the on-disk FourCC byte
order. It validates the enclosing container, rejects malformed or ambiguous
registrations, and preserves raw key values including sentinels.

Each observation contains a key or control name, a saved recipient handle
and a provisional form plugin hint. Dynamic handles and unknown plugin indices
may lack a hint. The declaring plugin of the recipient form can differ from
the owner of the code attached to it. A recipient may execute several scripts
and may interpret a subscription conditionally. A control name refers to a
game control whose physical input can depend on the control map. The reader
therefore measures subscriptions and attribution candidates. Human-readable
action names, modifier combinations, contexts, activation conditions, and
effective binding ownership require further evidence.
See `keybind_manager/parsers/skse_registration.py:L17-L131` and
`tools/probe_key_registrations.py:L190-L249`.

## Run the offline measurement

Use the project Python environment, a local `.skse` file paired with the save
under study, its profile's `modlist.txt`, and the MO2 instance's `mods` directory.
Prepare an inventory JSON file with the names of the provisional plain SkyUI
MCM candidate mods. For example, a synthetic inventory can contain
`{"plain_skyui_mcm_candidate_mods": ["Example Mod"]}`.

From the repository root in Bash, substitute the local paths in the command.

```bash
mkdir -p dist/discovery
python -m tools.probe_key_registrations \
  '/path/to/selected-save.skse' \
  --modlist '/path/to/profile/modlist.txt' \
  --mods '/path/to/mods' \
  --inventory '/path/to/candidate-inventory.json' \
  --output dist/discovery/registrations.json \
  --request dist/discovery/request.txt \
  --source-markers
```

The tool prints aggregate measurements and writes a row per recipient
subscription to `registrations.json`. Keep the reports and request files in
the ignored `dist/` directory or other private storage. Use only sanitized
counts and synthetic fixtures in Git and GitHub.

`--request` is optional. It writes a `KBM1` request with the selected co-save's
SHA-256 digest, save stem and sorted distinct 64-bit handles in hexadecimal.
The request accepts up to 4,096 distinct handles.

`--source-markers` adds the candidate PEX string-marker audit to the report.
It searches enabled inventory candidates' loose script directories for exact
length-prefixed names of keymap, registration, input polling, and key event
functions. It skips unreadable files and files larger than 16 MiB. Each marker
count measures distinct candidate mods containing that name, providing leads
for source-family investigation. See `tools/probe_key_registrations.py:L15-L34`
and `L80-L132`.

### Measurement terms

| Field | Meaning |
| --- | --- |
| `registration_count` | Saved key and control subscription records, counted per recipient. |
| `valid_key_registrations` | Subscriptions whose numeric codes fall within the supported Papyrus keyboard, mouse or gamepad ranges. |
| `control_registrations` | Subscriptions for named game controls. |
| `distinct_recipients` | Unique saved handles across the key and control tables. |
| `valid_key_form_providers` | Distinct lowest-priority enabled loose providers of the form plugin for a valid-key subscription. |
| `candidate_matches` | Provisional inventory names that occur among those loose providers. |
| `valid_key_script_providers` | Distinct lowest-priority enabled loose script providers of attached script types for valid-key subscriptions. |
| `runtime_script_candidate_matches` | Provisional inventory names that occur among those attached script providers. |
| `runtime_resolved_recipients` | Distinct recipients with at least one attached script name in the supplied runtime report. |
| `source_markers.scanned_candidates` | Enabled inventory candidates with a loose script directory. |
| `source_markers.skipped_pex_files` | Unreadable or oversized loose scripts skipped by the marker audit. |
| `source_markers.marker_candidate_counts` | Number of candidate mods containing each marker. |
| `source_markers.keymap_candidates` | Distinct candidates containing at least one SkyUI keymap marker. |
| `source_markers.keymap_candidates_without_form_hint` | Keymap-marker candidates lacking a valid-key form-provider match. |
| `source_markers.candidate_markers` | Marker names found in each scanned candidate, recorded in the private JSON report. |

The loose-provider probe looks for the plugin at the root of each enabled mod
directory, in highest-priority-first `modlist.txt` order. When several enabled
mod folders supply it, the lowest-priority match provides the provisional form
origin. This is a filesystem approximation of attribution. MO2's live VFS,
script overrides, plugin records and runtime behavior remain relevant to
confirming binding ownership.

When a runtime report supplies attached script names, the probe also searches
the enabled mods' loose `Scripts/` directories for matching `.pex` filenames.
Each subscription row records `runtime_script_providers`, the priority-ordered
provider list for each attached script, and `candidate_script_providers`, their
distinct lowest-priority providers. The aggregate script-provider counts and
inventory matches are independent of the form-provider counts. Both are
provisional attribution evidence for the same subscriptions. Keep them separate
when assessing coverage. See `tools/probe_key_registrations.py:L43-L77`,
`L190-L249` and `L275-L290`.

## Build the runtime resolver

The native DLL is an experimental Windows x64 target for Skyrim SE runtime
1.5.97. Build it with CMake 3.21 or newer, a C++23-capable MSVC toolchain, and
a compatible CommonLibSSE package that exports `CommonLibSSE::CommonLibSSE`.
The local debug build used CommonLibSSE NG 3.6.0. The game requires SKSE64
and the SE Address Library. See the [native CMake target](../../skse/KeybindDiscovery/CMakeLists.txt)
and [plugin declaration](../../skse/KeybindDiscovery/src/plugin.cpp).

From Bash with the Visual Studio toolchain available at the repository root, use an installed
CommonLibSSE CMake package and set `CommonLibSSE_DIR` to its package configuration
directory. If its dependencies use a separate installed prefix, pass that prefix
to CMake as well. Select the generator for your installed Visual Studio version.

```bash
cmake -S skse/KeybindDiscovery -B dist/skse-discovery-build \
  -G 'Visual Studio 18 2026' -A x64 \
  -DCommonLibSSE_DIR='/path/to/lib/cmake/CommonLibSSE' \
  -DCMAKE_PREFIX_PATH='/path/to/dependency/prefix'
cmake --build dist/skse-discovery-build --config Debug --parallel 4
```

With the Visual Studio generator, the DLL is at
`dist/skse-discovery-build/Debug/KeybindDiscovery.dll`. Use a build configuration
that agrees with the supplied CommonLibSSE library and dependencies.

### Resolve the request in Skyrim

1. Prepare a temporary MO2 mod containing `SKSE/Plugins/KeybindDiscovery.dll`
   and `SKSE/Plugins/KeybindDiscovery/request.txt` at its root. Use the request
   created for the selected co-save and retain the initial profile selection.
2. Enable the temporary mod in the matching profile and launch Skyrim through
   SKSE in MO2. Load the exact save that produced the request.
3. After the successful load, collect
   `SKSE/Plugins/KeybindDiscovery/runtime.json` from virtual Data. MO2 may
   place a newly created report in Overwrite. Use a fresh report for each run.
4. Repeat the offline command with the same inputs and append
   `--runtime-json '/path/to/runtime.json'`. Choose a new `--output` path to
   retain both measurements. The output includes the runtime evidence for each
   requested recipient.
5. Exit Skyrim without making a new save, preserve the private reports, and
   remove the temporary diagnostic files and mod. Restore the initial profile
   selection if it changed.

The resolver reads the request when SKSE sends `kPreLoadGame`, matches the
requested save stem, and runs after a successful `kPostLoadGame`. It remaps
each saved handle through SKSE's serialization interface and reads the Papyrus
VM attached-script map under its lock. The VM access is read-only. The report
contains the runtime version, request digest, save name and one row per
requested handle with its remapped handle (or `null`) and script type names.
See `skse/KeybindDiscovery/src/plugin.cpp:L40-L99` and `L128-L202`.

The Python reader validates the echoed digest, save name and complete handle
set against the selected co-save. The check establishes an exact match of the
request metadata only. The DLL echoes the supplied digest and checks the save
stem. The verifier must establish independently which save was loaded, using
the intended MO2 profile and recorded load provenance. An empty script list
means the VM lookup returned no valid attached script names. A returned name
is evidence of an attached script and requires further verification to identify
which script registered or handles the particular key. See
`tools/probe_key_registrations.py:L147-L187`.

## Initial NAC measurement

On 2026-12-27 the local measurement for one NAC co-save produced the following
sanitized counts. The sample and ongoing runtime verification are tracked in
[#101](https://github.com/glitchwerks/mo2-keybind-manager/issues/101).

| Observation | Count |
| --- | ---: |
| Saved subscriptions | 49 |
| Raw key subscriptions | 45 |
| Valid Papyrus key subscriptions | 41 |
| Invalid or sentinel key subscriptions | 4 |
| Control subscriptions (3 distinct control names) | 4 |
| Distinct saved recipient handles across both tables | 31 |
| Loose form providers of valid-key subscriptions | 23 |
| Provisional plain SkyUI MCM candidate mods | 82 |
| Candidate mods matched by a valid-key form-provider hint | 9 |

Across all four NAC co-saves, newest to oldest, valid key subscriptions were
41, 41, 39 and 39, with 31, 31, 30 and 31 distinct recipients respectively.
Each save matched the same nine candidates by form-provider hint (#101).

The live Keybind Manager 1.6.0 dialog in NAC, with no save selected, listed 82
plain SkyUI MCM mods and one EHS limitation requiring a save selection under
Details. It also reported 20 skipped MCM Helper library binds. With Save2
selected, the footer reported 81 mods that could not be read and 20 skipped
library binds. The individual reasons for the Save2 count await detailed
verification (#101).

The separate loose PEX string-marker audit of the 82 candidates found 34 with
SkyUI keymap-related markers, 28 with `RegisterForKey`, and 2 with polling
markers. Of the 34 keymap-marker candidates, 25 lacked a valid-key form-provider
match. The `--source-markers` flag repeats this audit method. These counts can
overlap. A marker indicates the presence of a named
string in a script and requires inspection to establish a call, a real control
or its active value. Archived and overridden scripts may differ from those
observed in the loose inventory (#101).

## Automated MCM capture experiment

SkyUI assembles rendered MCM option entries with text, numeric value, type and
flags. MCM Replacer provides a reference for reading the keymap descriptors
(`optionType` 7), including their actual displayed labels and configured
keycodes. See [SkyUI option data](https://github.com/schlangster/skyui/blob/835428728e2305865e220fdfc99d791434955eb1/src/ModConfigPanel/ConfigPanel.as#L345-L378)
and [MCM Replacer](https://github.com/IvarsLegacy/MCMReplacer/blob/main/src/mcm.cpp#L971-L1030)
(fetched 2026-12-27).

The approved goal in #101 is a single automatic dump of registered MCMs and
their pages. A page snapshot contains its registration slot, actual menu script
and plugin identity, page index and name, keymap label, configured numeric
value, option index, state name when available and flags. The option type comes from the
low byte of the flags buffer; SkyUI defines keymap as type 7. The high byte
holds option flags. See [option type and flags](https://github.com/schlangster/skyui/blob/835428728e2305865e220fdfc99d791434955eb1/src/ModConfigPanel/OptionsListEntry.as#L10-L22)
and [SkyUI page and option lifecycle](https://github.com/schlangster/skyui/blob/835428728e2305865e220fdfc99d791434955eb1/dist/Data/Scripts/Source/SKI_ConfigBase.psc#L728-L769)
(fetched 2026-12-27).

The user initiates one scan by providing an explicit request associated with
the selected saved game. The runtime waits for menu registration and
dispatches each menu and page in sequence, collecting output after its
Papyrus callback completes. Each page and menu retains a completion status.
An interrupted or timed-out traversal produces a partial diagnostic. The
prototype invokes menu-opening and page callbacks, which can run mod-specific
Papyrus behavior. Use a controlled load of an existing save and exit the game
without saving after the test. It never invokes option selection, remap or
default-reset methods. The native code uses a 15-second initial delay, a
15-second stable registration window, a 60-second readiness bound, a
20-second callback bound and a 15-minute overall bound. It compares the
registration snapshot again after traversal. After a stalled dispatch the
prototype blocks further dispatch for that game process. See
[`mcm_capture.cpp`](../../skse/KeybindDiscovery/src/mcm_capture.cpp).

An initial NAC runtime test on 2026-12-27 successfully loaded the 0.2.0 DLL
and the requested saved game, then produced a matching incomplete report.
The registry's classic arrays were unavailable to the capture code, and no
menus were traversed. NAC's winning `SKI_ConfigManager.pex` is supplied by
Menu Maid 2. Its installed 2.2.3 script source registers menus with a native
registry and can return a successful registration ID beyond the classic
128-entry arrays. See also [Menu Maid 2's feature description](https://www.nexusmods.com/skyrimspecialedition/mods/67556)
(fetched 2026-12-27). The selected ESS contains 160 `SKI_ConfigBase`-derived
script instances, including 46 with strict matching registration evidence and
111 additional initialized instances containing nonempty menu names. Both
classic manager arrays are present in that ESS with 128 slots and a recorded
configuration count of 46 (#101). This motivates the fallback that inspects each attached
`SKI_ConfigBase` object's initialized state, registered manager and
nonnegative registration ID. The fallback uses separate synthetic row indices
and preserves the observed registration ID. Its report is incomplete because
an external native registry may contain additional menus. The private runtime
reports and verified unchanged save fingerprints remain local (#101).

The 0.2.1 retry reached the matching save and reported that the manager stayed
in its `BUSY` state for the full readiness window. Menu Maid 2's manager
defines a `BUSY` state with an empty cleanup implementation and rejects new
registrations in that state. The 0.2.2 prototype can inspect a `BUSY` manager
after its registration evidence and state remain stable. This classification
retains incomplete roster status and records the observed manager state.
See the [native registry reader](../../skse/KeybindDiscovery/src/mcm_capture.cpp)
and the local NAC test observations in #101.

The first 0.2.2 traversal dispatched the page callbacks but rejected populated
option buffers. CommonLibSSE-NG 3.6.0's `RE::BSScript::Array::empty()`
implementation returns `size() > 0`. Version 0.2.3 uses explicit bounded
array lengths, checks aligned buffer types and lengths, and logs each completed
menu. See the [native buffer reader](../../skse/KeybindDiscovery/src/mcm_capture.cpp)
and the local NAC verification recorded in #101.

The 0.2.3 live NAC verification on 2026-12-27 completed all 46 validated
registrations and 237 page snapshots automatically. The report contained 59
keymap observations across 19 menus, including 30 visible, enabled, valid
keycodes across 13 menus and 29 unbound controls. All values were representable.
Counts are control observations and include repeated controls on the default
and named pages. Six of the 82 unsupported candidate mods had a loose menu
provider match, and one had valid-key observations (Fill Her Up - OStim
Edition v0.5.4), which also appeared in the earlier co-save registration
measurement. The replacement manager's full roster remains unverified:
160 attached scripts were observed, and 46 registrations were validated.
Menu Maid 2's expanded registry is the next coverage gap. The original ESS
and co-save fingerprints matched after the controlled exit, with four save
files present before and after the trial (#101).

### Request and collect a bulk dump

Use the same local build and temporary mod procedure as the runtime resolver.
Generate a unique request for the selected co-save.

```bash
python -m tools.probe_mcm_keymaps request '/path/to/selected-save.skse' \
  --output dist/discovery/mcm-request.txt
```

1. Copy the request to `SKSE/Plugins/KeybindDiscovery/mcm-request.txt` in the
   temporary MO2 mod, alongside the same DLL used for recipient resolution.
   Retain a private copy of the original request.
2. Launch Skyrim through SKSE in the matching profile and load the selected
   save. Acknowledge any startup notifications so the game can run with the
   Journal closed. The traversal opens each registered configuration
   programmatically. If a notification blocks the readiness window, create
   a fresh request and reload the same save after preserving the diagnostic.
3. Collect `SKSE/Plugins/KeybindDiscovery/mcm-runtime.json` from virtual Data.
   MO2 may write the report to Overwrite. Exit without saving and remove the
   temporary files after collecting evidence.
4. Validate the report against the original request and co-save.

```bash
python -m tools.probe_mcm_keymaps report '/path/to/selected-save.skse' \
  --request dist/discovery/mcm-request.txt \
  --runtime-json '/path/to/mcm-runtime.json' \
  --output dist/discovery/mcm-analysis.json
```

Supply `--modlist`, `--mods` and `--inventory` together to compare provisional
script and form providers against the existing candidate inventory. The
request ID distinguishes reports from separate runs of the same save. The
DLL echoes the co-save digest, so the operator verifies the actual save load.

The report preserves raw key codes, sentinel values, option flags and state
names, including the default page at index `-1`. Labels can be untranslated
localization tokens. A menu may populate controls through custom Flash UI or
set a key value afterwards via `SetKeyMapOptionValue`, which only updates the
Flash UI in stock SkyUI. A callback can also wait for a visible message dialog.
The capture measures the descriptors produced in the Papyrus page buffers.
The prototype polls the VM on SKSE's main-thread task queue following a
successful-load notification. It assumes serialized save-load notifications
and an otherwise quiescent menu during each buffer read. Concurrent
mod-specific refresh logic can change the observed controls.
See [SkyUI's configuration base](https://github.com/schlangster/skyui/blob/835428728e2305865e220fdfc99d791434955eb1/dist/Data/Scripts/Source/SKI_ConfigBase.psc)
and [SKSE's UI invocation implementation](https://github.com/ianpatt/skse64/blob/master/skse64/PapyrusUI.cpp#L47-L63)
(fetched 2026-12-27).

The previous source-family measurement identified 25 keymap-marker candidates
with no valid-key form-provider match. Compare collected keymap descriptors
against rendered menu controls and co-save registration evidence before
introducing them into the scanner. A displayed label and keycode establish the
configured control. Recipient ownership, actual event handling, chords and
context may still require corroboration. The bulk-dump requirements and live
verification are tracked in #101.

## Verification scope

The synthetic cases in [test_skse_registration.py](../../tests/test_skse_registration.py),
[test_registration_probe.py](../../tests/test_registration_probe.py) and
[test_mcm_keymap_probe.py](../../tests/test_mcm_keymap_probe.py) cover
format boundaries, malformed data, full/light/dynamic handles, independent
loose provider attribution for form and script names, runtime response matching,
PEX source-marker counts, MCM capture evidence and partial report handling.
Run them from the repository root. The native protocol test checks request
parsing, keymap type and flag decoding, numeric values and JSON serialization.

```bash
python -m unittest tests.test_skse_registration tests.test_registration_probe tests.test_mcm_keymap_probe -v
ctest --test-dir dist/skse-discovery-build -C Debug --output-on-failure
```

The native debug DLL compiled locally. Live verification and its measured
coverage remain tracked under #101. Use the diagnostic outputs to evaluate
candidate integrations with the main scanner and conflict engine.
