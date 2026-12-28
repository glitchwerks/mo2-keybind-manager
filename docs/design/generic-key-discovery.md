# Generic key discovery

The [#101 prototype](https://github.com/glitchwerks/mo2-keybind-manager/issues/101)
measures generic keybind coverage from offline save and script analysis and an
optional passive Skyrim SE 1.5.97 SKSE companion. The previously verified bulk
MCM experiment remains a controlled diagnostic reference. The companion's
passive development path is designed to observe naturally executed registration
and menu events, with exact runtime compatibility and test gates. Diagnostic evidence
retains source identities and unresolved observations for future binding
integration.

## Offline evidence and co-save inventory

The [diagnostic evidence model](../../keybind_manager/discovery.py) associates
observations only after an independently resolved action identity and a verified
snapshot scope are established. Registration receipts and displayed MCM labels
remain candidates. A verified configured value (including an explicit clear)
supersedes its declaration only for the same action and scope. Contradictory
current values remain unresolved. The production conflict calculation is
unchanged.

The [co-save inventory](../../tools/probe_cosave_records.py) enumerates each
structurally validated plugin record's UID, tag, version, offset and length.
It identifies core registration records and Extended Hotkey System records
when the existing typed readers accept their schemas. Other payloads stay
uninterpreted. Run the diagnostic tools with local paths in ignored storage:

```bash
python -m tools.probe_cosave_records '/path/to/selected-save.skse' \
  --output dist/discovery/cosave-inventory.json
python -m tools.probe_discovery_coverage \
  '/path/to/registration-report.json' '/path/to/mcm-analysis.json' \
  --inventory '/path/to/candidate-inventory.json' \
  --output dist/discovery/evidence-summary.json
```

The second command adapts previously produced diagnostic JSON and prints only
aggregate coverage. In the selected NAC baseline, it reproduces 49 subscription
observations (41 valid keycodes and four named controls) and 59 MCM displays
(30 valid visible/enabled keycodes and 29 unbound controls). There are nine
distinct candidate providers across the two reports, all still provisional
owner/action associations. See [#101](https://github.com/glitchwerks/mo2-keybind-manager/issues/101).

On 2026-12-27 the four NAC co-saves, newest to oldest, contained the following
validated record headers. The known classification covers the current core/EHS
schemas; unclassified records may belong to other documented or unknown
serialization formats and do not establish keybind counts.

| Save ordinal | Total records | Known schema | Unclassified | Valid key subscriptions |
| --- | ---: | ---: | ---: | ---: |
| 1 | 879 | 50 | 829 | 41 |
| 2 | 816 | 50 | 766 | 41 |
| 3 | 696 | 49 | 647 | 39 |
| 4 | 695 | 50 | 645 | 39 |

The same four saves were read-only inputs. The private inventory contains
record metadata and no payload, recipient handle or save identity. These
measurements are tracked in #101. The repeating on-disk UID `EP3P` agrees with
the [Papyrus Extender serialization UID](https://github.com/powerof3/PapyrusExtenderSSE/blob/14b76e10f56e56812ec1ec559377c1a242ad5b1c/include/Serialization/Manager.h#L10-L12),
and UID bytes `A2104542` agree with the [PapyrusUtil UID](https://github.com/eeveelo/PapyrusUtil/blob/ff854180db67d330da34371781bcf9e6443b53c3/main.cpp#L113)
(fetched 2026-12-27). Their record payloads remain unclassified pending
versioned format verification. The initial typed ESS member reader expands
the existing resolver to batched exact script/form/declaring-class integer
member queries, including inherited fields. The production OBody rule remains
its compatibility adapter. On the four real NAC saves, its value matched the
previous implementation for every save. Other unresolved instance and value
types stay explicit. See [`save_keys.py`](../../keybind_manager/parsers/save_keys.py)
and [its tests](../../tests/test_papyrus_members.py).

The typed MCM Helper declaration reader now retains `PropertyValueInt` and
other save-backed source types, form/script/property locators and reset values,
including controls without an explicit ID. The corrected loose NAC inventory
read 45 winning configuration JSON files and 73 keymaps, with one previously
unrecognized typed saved-property control. This was Quick Light's Settings
Loader `LightKey` declaration. Its implicit configuration attachment was
independently corroborated by the QuickLight.esp quest `aaaQLMCMQuest`
(local FormID `00387C`) and the winning `aaaQLMCMScript.pex` auto-property
`LightKey`, backed by `::LightKey_var` of type Int. A targeted generic member
query returned keycode 38 in all four NAC saves. This is verified offline
value evidence with a manually corroborated locator; automatic attachment
discovery and production integration are subsequent steps. The earlier zero
save-backed Helper count used the old source classification (#101). The
[typed Helper resolver](../../keybind_manager/parsers/mcm_saved.py) accepts
independently proven attachment and auto-property identity, validates any
explicit form/script/property reference, and returns a typed unresolved reason
for malformed, ambiguous or unsupported declarations. It preserves the reset
value separately from the current saved value.

## Typed loose PEX pilot

The [bounded PEX reader](../../keybind_manager/parsers/pex.py) parses Skyrim
3.2 PEX instructions and typed operands. The [keymap call-site analyzer](../../keybind_manager/parsers/pex_keymaps.py)
identifies actual supported call sites and conservative integer expressions.
The diagnostic CLI `python -m tools.probe_pex_calls --help` describes the
inventory inputs and private report format.

To reproduce these measurements, use the local profile and candidate inventory:

```bash
python -m tools.probe_pex_calls --modlist '/path/to/modlist.txt' \
  --mods '/path/to/mods' --inventory '/path/to/candidate-inventory.json' \
  --registrations-report '/path/to/registration-report.json' \
  --output dist/discovery/pex-calls.json
python -m tools.probe_pex_saved_values --pex-report dist/discovery/pex-calls.json \
  '/path/to/selected-save.ess' --output dist/discovery/pex-values.json
```

Using NAC's active-mod priority as a provisional loose-file winner order
(excluding Overwrite, unmanaged/game files and archives), the pilot parsed 953 of 959 scripts
and reported six unsupported object-size layouts. It observed 97 keymap calls,
161 keymap updates, 122 registration calls and 13 polling calls. Of the 97
keymap call sites, 14 had integer-member locators, one a literal expression,
and 82 remained unresolved. The keymap calls were in files supplied by 27
winning candidate mods, of which 20 lacked a prior valid-key form-provider
hint. Eight winning candidate mods had typed member locators; four lacked that
hint. Original loose-provider associations and winning providers remain
distinct. These are declaration/call-site measurements and do not imply that
the associated menu runs or the key is active.

A separate offline diagnostic joined those 14 typed member locators against
matching static script instance headers in each of four existing NAC ESS
files. Each locator had one static instance and a typed signed integer value
in every inspected save. Four were valid keycodes, four were `0` or `-1`, and
six were `888`, a value outside the supported key ranges that requires source
semantics before any classification. The associations remain provisional
until exact action, owner, context and persistence are substantiated. Compare
these values by known controls before integration. The bounded static instance
index and [reproducible query tool](../../tools/probe_pex_saved_values.py)
retain unique, ambiguous and unresolved candidate status. Records of the
read-only pilot and sanitized counts belong to #101.

### Expanded typed ESS and external JSON pilot

The next offline increment resolves exact serialized Papyrus object references
to their target script instance and reads typed auto-property members on that
instance. Exact integer-array indices can also be resolved from saved array
records. The reader retains ambiguous, unresolved and malformed references,
and supports String queries without changing serialized value case. See
[`save_keys.py`](../../keybind_manager/parsers/save_keys.py),
[`pex_keymaps.py`](../../keybind_manager/parsers/pex_keymaps.py) and
[`probe_pex_saved_values.py`](../../tools/probe_pex_saved_values.py).

The subsequent read-only NAC pilot identified 101 typed keymap call sites
and 40 saved integer locators, comprising 14 direct members, 20 referenced
members and six array elements. Every locator returned a raw integer in each
of four existing saves. Per save, 14 values are valid keycodes, 20 are `0` or
`-1` and six are `888` with unresolved semantics. Thirteen candidate providers
have typed locators. This expands the earlier 14-site measurement, while
dynamic page state, provider identity and action ownership remain provisional.
The [candidate coverage comparison](../../tools/probe_pex_coverage.py) matches
the same four ESS fingerprints and PEX call-site identities. Within the 82
candidate inventory it found 13 named valid-value sites across eight winning
candidate providers, compared with four sites across four providers in the
earlier pilot. The additional valid value outside that inventory belongs to a
winning patch. OBody is also already covered by the production explicit rule.

The [JsonUtil keymap analyzer](../../keybind_manager/parsers/jsonutil_keymaps.py)
recognizes an exact typed native `GetIntValue` call directly feeding a supported
MCM declaration. It requires a literal file path or a typed String member,
a literal key and an integer default. The [diagnostic query](../../tools/probe_jsonutil_keymaps.py)
recovers a String member from the selected save, resolves the winning loose
Data file and reads only its explicit typed integer. The native library's
[file path handling](https://github.com/eeveelo/PapyrusUtil/blob/master/External.h)
and [lowercased integer lookup](https://github.com/eeveelo/PapyrusUtil/blob/master/External.cpp)
were checked on 2026-12-27. Paths are confined to virtual Data; absent or
coerced values remain unresolved. The winning loose JsonUtil PEX declaration
is checked for the exact global/native Int signature.

The NAC pilot located five such sites in Swiftly Order Squad. All four
ESS files contained the exact `fileName` member referencing `Quick Follower
Commands.json`, which the active mod supplied. The explicit `dxcode` value
was 22 (U) and the other four controls were `-1`. The private report retains
the matching PEX, JSON, save and profile fingerprints. This diagnostic does
not infer settings from file names or activate MCM pages.
Combined, the two offline pilots provide named, valid-value site evidence
for nine of the 82 candidate providers. This is a provisional provider
coverage measure, including previously supported bindings.

```bash
python -m tools.probe_jsonutil_keymaps --help
```

The same four PapyrusUtil co-save INTV records were also checked against
the [version 1 stream schema](https://github.com/eeveelo/PapyrusUtil/blob/master/Serialize.cpp)
and [typed value storage implementation](https://github.com/eeveelo/PapyrusUtil/blob/master/Data.cpp)
(fetched 2026-12-27). They contained 733, 727, 471 and 471 scalar integers,
respectively. No direct StorageUtil integer read was found among the initial
unresolved typed MCM declarations, so these payloads remain a research lead.

### Scoped generic Papyrus extraction

The next #101 experiment froze 61 NAC targets from the 71 candidate providers
without prior key-value evidence. Twenty-eight had identified shared Papyrus or
MCM call paths; 33 had loose scripts and no native DLL in their own mod folder.
This is a discovery scope; some listed mods may have no configurable bindings.

The [typed PEX analyzer](../../keybind_manager/parsers/pex_keymaps.py) now
recognizes small, side-effect-free custom property getters with bounded local
data flow, including an exact `GlobalVariable.GetValueInt` or a proven
`GetValue`/integer cast. Separate member and referenced-member expressions
preserve the declared receiver identity. The [BSA script reader](../../keybind_manager/parsers/bsa_scripts.py)
indexes direct `Scripts/*.pex` members in named Skyrim v104/v105 archives and
performs bounded reads without extracting files. Its supported compression
forms are explicit. With the profile archive list and game Data folder, the
diagnostic applies loose-file precedence and admits archived script identities
only from a complete inventory with a unique archived name. Duplicate archived
names remain unresolved. The BSA directory layout is cross-checked against
[the BSA format documentation](https://fileformats.org/data/archive/bsa/) and
[the LZ4 frame specification](https://github.com/lz4/lz4/blob/dev/doc/lz4_Frame_format.md)
(fetched 2026-12-27).

The [ESS reader](../../keybind_manager/parsers/ess.py) resolves direct default
RefIDs only when the verified save plugin table puts Skyrim.esm in full slot
zero. The optional GlobalData type 3 table supplies exact static FormID/Float
values. Its record layout and count encoding follow the independently reviewed
[GlobalData](https://github.com/mdfairch/FallrimTools/blob/main/src/main/java/resaver/ess/GlobalData.java),
[GlobalVariable](https://github.com/mdfairch/FallrimTools/blob/main/src/main/java/resaver/ess/GlobalVariable.java)
and [VSVal](https://github.com/mdfairch/FallrimTools/blob/main/src/main/java/resaver/ess/VSVal.java)
implementations (fetched 2026-12-27). The diagnostic resolves a typed saved
object reference to a unique global form, then reads an integral finite saved
value. It retains missing, nonintegral and invalid values as unresolved.

The [saved value probe](../../tools/probe_pex_saved_values.py) separately
retains confirmed call signatures with registration, individual-key polling,
MCM update and literal declaration arguments. An update or registration site
can belong to a reset, optional branch or remap; current named declaration
values and other call evidence are distinct. The
[scope comparison](../../tools/probe_papyrus_gap_coverage.py) checks the
fingerprinted PEX report, selected ESS and the matching four-save evidence
before grouping by winning provider and source. A named saved site still
requires independent action/context integration before a released conflict row.

```bash
python -m tools.probe_pex_calls --help
python -m tools.probe_global_keymaps --help
python -m tools.probe_papyrus_gap_coverage --help
```

Generic parsing recognizes only verified file formats, VM types, and shared
engine/framework contracts. An opaque native settings getter creates an
explicit unresolved site including its class and method, so an independently
verified mod-specific configuration adapter can address the storage later.
Mod-specific invalid-value and clear conventions require separate evidence.
Existing [plugin-default rules](../../keybind_manager/rules/plugin_defaults.json)
and [SKSE configuration rules](../../keybind_manager/rules/skse_keybinds.json)
illustrate the declarative rule boundary. No native settings API names or
mod-specific sentinel mappings are embedded in the generic analyzer.

#### NAC 61-target result

The final offline experiment read all 564 associated winning candidate PEX
files, indexed all 590 declared active BSA archives and completed with zero
script parse, analysis or ancestor errors. It left 2,330 ambiguous archive
script names unresolved. Twenty-four of the 61 target providers had typed
winning call sites. The other 37 had no typed winning site; 35 of those had
no matching raw input call names in their associated scripts. Absence of a
matching call does not demonstrate that a mod exposes a configurable key.

| Evidence | Selected NAC save | Across four saves |
| --- | ---: | --- |
| Named MCM controls with assigned saved globals | 16 | Same values and identities |
| Named MCM controls with assigned saved referenced Int members | 6 | Same values and identities |
| Named MCM controls with saved clear values | 27 | Values inspected in each save |
| Valid value arguments to MCM update or poll calls | 35 | Provisional call evidence |
| Unknown raw-value sites | 24 | Six distinct fields, repeated occurrences |

The 22 assigned controls have distinct stateful MCM identities across two
providers and 17 distinct keycodes. All 22 values agree across the four
existing saves. Six controls share a key but resolve to six distinct saved
form/member pairs through archived metadata. The prior 11 of 82 candidate
provider value-hint union gains two providers with named saved key values.
The weaker argument evidence also includes two further providers, but does
not demonstrate two additional configured actions. No game launch is
required for the offline experiment.

The separate private review inventories six opaque native getter contracts
across five target providers and one provider with an unknown raw sentinel
and special remap semantics. The opaque native declarations have no Papyrus
body and require an independently verified storage or API contract. The
sentinel's value is outside the supported physical key range; its exact clear
semantics require separate knowledge. Ordinary parameter forwarding and
dynamic array indexing in other providers remain viable generic follow-up
analysis. All eight existing save/co-save hashes and the three other profile
input hashes match the preceding NAC baseline. The initial scan used the
baseline modlist fingerprint; the modlist changed after that scan. Re-running
the full analysis against the current modlist produced identical call sites
and coverage, and its final modlist and archive fingerprints match the
current profile. The raw control and provider reports are private #101 evidence.

## Native compatibility boundary

NAC uses Skyrim 1.5.97 and SKSE 2.0.20. The official 2.0.20 distribution
was downloaded from [SKSE](https://skse.silverlock.org/) on 2026-12-27 for
reference only. Its `skse64_1_5_97.dll` SHA-256
`20627F8F5A16F868A0B59DF5639C5D9A7BA25D1C0AAE14B979B5A832C5BA1044`
matches the installed NAC DLL exactly. Its matching source is available for
local ABI research. Hook installation still requires validation of targeted
descriptors, existing hooks, arguments, caller identity, original-call
forwarding and a disposable fixture on the actual runtime. The passive
companion is being developed independently of the laboratory MCM traversal.

The 0.3.0 native diagnostic scaffold introduced the independent `KBM-PASSIVE1`
request and report contract. It validates the selected ESS/co-save fingerprints
and request metadata, consumes a request ID once per process, bounds event
storage and separates successful load generations. A present passive request
suspends active MCM traversal for that load, including malformed or previously
consumed requests. Report capability statuses are explicit and the Python
validator accepts only the supported producer contract. The originating
request fingerprints do not independently establish which file the game loaded.

The request helper requires precomputed profile, load-order and source
fingerprints in addition to the matching save files. To inspect the contract:

```bash
python -m tools.probe_passive_keybinds --help
python -m tools.probe_passive_keybinds request --help
python -m tools.probe_passive_keybinds analyze --help
```

The optional request belongs at `SKSE/Plugins/KeybindDiscovery/passive-request.txt`;
the native report path is `SKSE/Plugins/KeybindDiscovery/passive-runtime.json`.
The 0.3.1 registration observer installs only when a valid passive request
is present before Skyrim starts. It independently matches the released
SKSE DLL hash, exact native descriptors, callback pointers, vtable slots and
code signatures before atomically replacing per-descriptor callback pointers.
The callback slot at offset `0x50` and short-signature flag at offset `0x58`
were verified in the 18 registration constructors of the matching binary.
It forwards the original exactly once and records bounded copied parameters,
including numeric key bits, control names, a FormID or alias ID when available,
and whether the invocation occurred during the selected load. It cannot infer
the calling script, VM handle, or whether the registration mutation succeeded.
The dedicated reporter publishes debounced, atomic snapshots of copied events;
`observed` means all 18 hooks are installed with no dropped events at the time
of publication. It does not imply a complete list of current keybindings.

The raw recipient and control-map snapshots remain unavailable until engine
thread confinement is substantiated. SKSE's 2.0.20 NewGame notification is sent
after the engine reset, so the controlled trial must load the requested save
once without switching saves or starting a new game. Existing saved registrations
remain available through the offline co-save reader. Natural MCM observations
need an independently validated hook; the registration observer dispatches
no menu callbacks.
See [`passive_capture.cpp`](../../skse/KeybindDiscovery/src/passive_capture.cpp),
[`passive_protocol.h`](../../skse/KeybindDiscovery/src/passive_protocol.h) and
[`registration_hooks.cpp`](../../skse/KeybindDiscovery/src/registration_hooks.cpp),
[`probe_passive_keybinds.py`](../../tools/probe_passive_keybinds.py).
The native and Python protocol tests exercise the 0.3.1 observer contract.
For live verification, stage the DLL and matching request, launch the selected
profile, load the selected ESS, wait through a controlled passive interval,
preserve the final runtime report and SKSE log, then exit without saving.
Validate the preserved request and report with `probe_passive_keybinds analyze`
and compare the original ESS/co-save hashes. A successful live trial still
requires an independent check of original-call behavior and attribution.

An independent ABI audit also located a possible natural SkyUI observer
at the original SKSE `UIInvokeDelegate::Run` boundary. The matching 2.0.20
source and binary describe a serialized UI queue that invokes the original
command and deletes it afterward. The NAC archived `SKI_ConfigBase.pex`
was verified to write option flags, label buffers and numeric value buffers
followed by a bounded flush of at most 128 options. Page and menu titles
are separate commands, so a future observer must correlate only complete
sequences and preserve ambiguous ownership. This is a follow-on feasibility
finding, with no UI hook installed in 0.3.1. See #101 for the sanitized audit
checkpoint.

The 0.3.1 local Debug build, two native protocol tests, 1,051 offscreen
Python tests, eleven viewer tests and an independent static review passed.
The registration DLL and request were retained for the controlled NAC test.

### Live NAC registration measurement

On 2026-12-27 the exact reviewed 0.3.1 Debug DLL was temporarily staged in
NAC's MO2 Overwrite and loaded by the configured portable-instance SKSE
shortcut. All 18 guarded registration callback descriptors installed
successfully. The newest existing NAC save loaded once, and the matching
generation-one report was captured 152 seconds after its first publication.
The final report had 18 validated descriptor records and 111 forwarded
registration operations, with zero dropped events. All operations occurred
after the successful load. The final report bytes matched the earlier
snapshot published once the callbacks settled.

| Live operation | Count |
| --- | ---: |
| RegisterForKey | 43 |
| UnregisterForKey | 12 |
| UnregisterForAllKeys | 49 |
| RegisterForControl | 3 |
| UnregisterForControl | 2 |
| UnregisterForAllControls | 2 |

Of the 43 key-registration attempts, 31 had valid keycodes (20 Form and
11 Alias calls), covering 26 distinct codes (18 keyboard and eight gamepad).
The other 12 used `0xffffffff` or `888`, six calls each. There were 19 distinct
known FormID/key pairs across 15 FormIDs. Seventeen pairs overlapped prior
co-save low-32-bit recipient/key hints. Two absent pairs were Complete
Crafting Overhaul Remastered `F` and Additional Attack `LAlt`, using static
plugin-origin hints. `LAlt` was also absent from the saved set of 37 distinct
valid codes. The three named-control registrations covered Activate and Jump.

Five of the 82 candidate mods had provisional static form-origin matches in
valid registration calls. All five had already appeared in the offline
co-save recipient hints. Two live FormID/value pairs also matched the typed
PEX/ESS value evidence exactly (Fill Her Up and OCum Settings Loader).
The union of prior saved origin hints and offline named valid-value providers
remains 11 of 82 candidates. Forwarded callback observations do not establish
successful registration mutation, caller-script identity or a complete
configured-action inventory. Persistent saved subscriptions may not invoke
registration natives during a normal load, and Alias receiver IDs are scoped
to an unresolved quest. The passive MCM, recipient and control-map capabilities
remain unavailable, with `complete=false` and echoed expected save identity.

The selected report passed independent Python validation and coverage audit.
Skyrim exited without saving, the temporary DLL/request/report were removed
after archiving the evidence, and all eight save-file and four fingerprinted
profile-input hashes matched the before manifest. The NAC profile and Nolvus
launcher selection were restored. See #101 and draft PR #102 for the sanitized
live checkpoint; the request, runtime JSON, log and audit remain private.

### Direct runtime subscription snapshot (0.3.2)

SKSE's `RegisterForKey` and `RegisterForControl` implementations share two
native registration tables across Form, Alias and ActiveMagicEffect. The
exact 2.0.20 DLL identified above references the key registry at module RVA
`0x134FA0` and the control registry at `0x134FB8`. The released binary's
KEYR/CTLR serializer calls at `0x19400` and `0x19421` independently identify
the same tables. Each holder has a native `SimpleLock` and an ordered map
of key/control to a set of VM handles. The source `BSFixedString` comparator
orders interned string pointers, matching the native control dispatcher.

The 0.3.2 companion samples each table under its existing nonblocking lock,
with bounded tree traversal, checked memory reads, a time limit, and copied
scalar memberships. It invokes no input events or Papyrus callbacks and reads
no VM or ControlMap objects. The report worker replaces the previous snapshot
on the next callback-driven publication or at the scheduled 5-, 20- and
45-second refreshes after successful load. Each table is sampled separately.
An unavailable or partial table retains its status and cannot establish absence.
The `registration_snapshot` capability and `subscription` events contain
current raw VM handles and either a raw numeric key or a named control.

Compare a private runtime report against the same selected ESS/co-save, prior
passive request/report and candidate inventory with:

```bash
python -m tools.probe_registry_snapshot --help
```

The comparison separates exact raw membership overlap, provisional low-32-bit
FormID/key overlap, distinct key codes, and candidate form-origin hints. The
selected save's plugin-slot table is used only for provisional attribution;
actual caller/attached-script identity and configured action semantics remain
unverified. A complete table snapshot identifies current subscriptions. Each
subscription still needs action attribution before it can count as a binding.

See [`registration_snapshot.cpp`](../../skse/KeybindDiscovery/src/registration_snapshot.cpp),
[`registration_snapshot_reader.h`](../../skse/KeybindDiscovery/src/registration_snapshot_reader.h),
[`probe_registry_snapshot.py`](../../tools/probe_registry_snapshot.py), and
[SKSE event registration](https://github.com/ianpatt/skse64/blob/master/skse64/PapyrusEvents.h).

#### Live NAC result (2026-12-27)

The exact 0.3.2 Debug DLL ran in the existing NAC profile. The same four
save pairs and four profile inputs matched the earlier 0.3.1 trial before
launch. All 18 registration hooks installed, the newest save loaded once,
and both registration tables were fully observed. The samples at 20.367
and 45 seconds after successful load contain identical event records.

| Measure | Selected co-save | Live registry |
| --- | ---: | ---: |
| Raw numeric key memberships | 45 | 45 |
| Valid numeric key memberships | 41 | 41 |
| Named-control memberships | 4 | 4 |
| Distinct recipient handles | 31 | 31 |
| Distinct valid numeric keys | 37 | 36 |
| Provisional candidate form-origin providers | 9 | 9 |

Forty-seven of 49 raw memberships overlapped, including 39 of 41 valid
numeric key memberships. Two saved valid memberships were absent from the
runtime sample and two current memberships were absent from the co-save.
The latter matched the two prior hook hints, Complete Crafting Overhaul
Remastered `F` and Additional Attack `LAlt`. All 19 prior FormID/key
registration-attempt pairs had matching current low-32-bit membership
hints. The report had 111 forwarded registration operations and no dropped
events. Those checks establish a stronger current-subscription measurement.

The snapshot added four candidate origin hints compared with the five from
the passive hook report alone. All nine snapshot hints were already in the
co-save inventory. The combined discovery evidence stayed at 11 of 82
candidate mods, with zero new candidate providers beyond existing offline
and passive-hook evidence. These are provisional provider hints, with unique
configured action coverage still subject to script/action attribution.

The archived request and 45-second report passed the new comparator. The
native build passed three CTest targets, the Python suite passed 1,058 tests,
the viewer passed eleven tests, and Ruff lint and format passed. The game
exited without a new save, and a subsequent launch was closed at its main
menu. The test DLL, request and report were removed from MO2 after
preserving the evidence. All eight save-file and four profile-input hashes
matched the before manifest, and NAC remained selected. The raw reports
and associated provider names remain private.

### Engine map, Papyrus queries and native listeners (0.3.3)

Three independent read-only or observational paths complement the shared SKSE
subscription tables. A selected successful load schedules an SKSE task. The
task verifies Skyrim's exact SE `Main` singleton and two vtable pointers,
checks its stored thread against the game window's owning thread/process, and
confirms the generation and exact SKSE module align. The NAC trials established
that queued tasks can execute on different worker threads from each other and
the game window. Each snapshot therefore uses its own copy protections.
It rejects reset, shutdown and unstable Main identities. It copies the two engine
snapshots and schedules a report. A second task is queued at the 20-second
refresh, with the same checks. The worker publishes the latest owned snapshot,
with no borrowed engine pointers. SKSE 2.0.20 `Hooks_Threads.cpp` dispatches the
queued task after releasing its queue lock. This remains a controlled
single-existing-save experiment.

* The `control_map_raw` capability copies all valid raw rows from the 17 SE
  contexts and three device arrays. Matching SKSE source and DLL disassembly
  identify Skyrim's singleton RVA `0x02EC5BD0`, also resolved by Address
  Library ID 514705. The reader performs two full bounded read-only passes and
  compares each device's array header, raw data and copied names. It
  rejects unstable state, bounds its time and row count, and preserves raw
  keys, modifiers, context/device identities and mapping flags. Linked target,
  active context stack, enabled flags and gamepad family remain unverified.
* The `native_listener_snapshot` capability copies the active input event sink
  list under the engine's native nonblocking lock. Address Library ID 516574
  and the matching SDK identify input device manager RVA `0x02F257A8`.
  Direct lock access requires the dispatcher to reside in writable committed
  image memory belonging to SkyrimSE.exe, verified on the live NAC process.
  Listener vtable/handler addresses are used only during attribution. The
  report retains the listener index, sanitized module basename when known,
  and owner-evidence status. An input listener is evidence of input handling
  capability. Each accepted key still requires a separate value source.
* The `input_query` capability observes the exact SKSE 2.0.20 static Input
  natives `IsKeyPressed`, `GetMappedKey` and `GetMappedControl`. At bootstrap,
  a bounded nonblocking lookup of the existing VM type table can locate an
  unlinked Input class without forcing it to link. The SDK
  descriptors' short callbacks are validated and each original forwards once.
  A per-descriptor native Run shadow preserves the original vtable entries
  and RTTI locator and records synchronous executing-frame context using
  thread-local storage. Caller attribution requires the matching native
  descriptor, stack top and ID, and same-stack previous ScriptFunction frame.
  Missing or invalid callers remain unresolved. The sampler deduplicates up
  to 512 observations per load and admits at most 128 samples/second/API,
  reporting throttled, contended and unavailable values separately. Numeric
  key arguments/results supply query evidence. Action meaning requires
  additional attribution.

The Python evidence readers understand the 0.3.3 version while preserving
the three earlier producer contracts. The comparison tool uses the released
controlmap parser and the active loose MO2 file providers. It counts base-key
matches per named context, action and device, compares caller-attributed
numeric query hints against the existing candidate union, and counts native
listener owner hints separately. Gamepad normalization uses XInput-mask
candidates, and raw linked/modifier values are retained for later comparison.
The comparison also reports whether apparent runtime-only mappings already
have the same action, device and key in another offline context.

```bash
python -m tools.probe_runtime_capture --help
```

See [`control_map_snapshot.cpp`](../../skse/KeybindDiscovery/src/control_map_snapshot.cpp),
[`native_listener_snapshot.cpp`](../../skse/KeybindDiscovery/src/native_listener_snapshot.cpp),
[`input_query_hooks.cpp`](../../skse/KeybindDiscovery/src/input_query_hooks.cpp),
[`passive_capture.cpp`](../../skse/KeybindDiscovery/src/passive_capture.cpp), and
[`probe_runtime_capture.py`](../../tools/probe_runtime_capture.py).

#### Controlled NAC result

The third 0.3.3 trial (Skyrim SE 1.5.97, SKSE 2.0.20, same selected save
as the 0.3.2 baseline) reached the 45-second refresh with all three new
capabilities observed, 18 registration callbacks and three query callbacks
installed, 110 registration attempts, 49 registry memberships and zero
dropped events. Two earlier trials stopped the engine snapshots at the
thread identity gate and found the Input class unavailable. The final build
uses the independently validated window identity, read/lock protections
and existing unlinked type lookup described above.

| Capture | Live measurement | Incremental key evidence |
| --- | --- | --- |
| Engine map | 332 raw rows; 254 distinct valid named mappings; 62 linked rows | 229 context/action/device/key matches with 257 offline mappings. The remaining 25 live mappings all match offline action/device/key values in another context. |
| Papyrus Input | Two valid `GetMappedKey` results; both caller-attributed | Two engine control lookups; zero new candidate providers with key-value evidence. |
| Native listeners | 48 active sinks, 42 distinct modules, 39 active loose mod provider hints | Four previously unaccounted-for candidate providers have listener ownership hints. Their key values remain unknown. |

The engine difference is concentrated in context index 16. The winning text
file includes an AE Creations Menu block before Favor; SE exposes the former
block's values under its Favor index. All 25 apparent additions share their
action/device/key with the offline Creations Menu entries. This is a
context-label/layout discrepancy and establishes zero additional base-key
values. The three remaining offline rows in that context have no valid
matching live mapping. Context interpretation, linked values and gamepad
normalization still require care. The comparator uses the released
[`SE_CONTEXTS`](../../keybind_manager/parsers/controlmap.py) ordering.

The existing candidate-provider value-evidence union remained 11 of 82
(13.4%). The four separate native capability hints bring the known
provider evidence of either kind to 15 of 82 (18.3%) for this trial. The
live report does not establish four new configured hotkeys. No MCM pages
were driven. All eight save/co-save hashes and four profile input hashes
matched their before manifests after exit. The diagnostic DLL and request
were removed, and NAC remained active. The raw evidence and provider names
remain local.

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

The original controlled #101 experiment requested a single automatic dump of
registered MCMs and their pages. A page snapshot contains its registration slot, actual menu script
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
