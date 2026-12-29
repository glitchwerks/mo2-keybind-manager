# Generic offline key discovery

[Production integration #103](https://github.com/glitchwerks/mo2-keybind-manager/issues/103)
delivers the reusable typed Papyrus and save-file extraction from the broader
[discovery research #101](https://github.com/glitchwerks/mo2-keybind-manager/issues/101).
The offline readers retain source identities, unresolved values, and explicit
scope so that verified named controls can be integrated with existing scanner
precedence and conflict rules.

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

## Selected-save production scanner

The production path runs only when the dialog has a selected ESS. The UI
captures active physical Data layers and the archive manifest. The worker
then resolves winning PEX declarations and current typed values, including
exact saved globals, saved integer members and verified JSON stores.
Archive-only plain MCM discovery checks unique winning archived PEX names
that occur in the selected ESS definitions, within a bounded payload budget.
Saved ancestry and static attachments with incomplete class definitions also
identify likely indirect SkyUI descendants; exact winning loose or archived
parent chains must verify the inheritance before recovering such controls.
For a replaced active BSA, lower copies supply declaring-owner associations
for members present in the winner. The winning archive supplies the actual
script; unreadable lower copies leave affected ownership unconfirmed.
Owners discovered this way retain a coverage limitation when their values
cannot be resolved. Archive-only menus absent from the selected definitions
remain outside discovery, and scans without a selected save continue to use
the loose-marker MCM detector (`keybind_manager/parsers/pex_inventory.py`,
`keybind_manager/parsers/save_bound.py`, `keybind_manager/vfs.py`).
Explicit parser results take precedence. An explicit clear yields an
unbound row. A plain MCM with recovered controls keeps its partial coverage
limitation because other pages and computed values may remain unresolved.
MCM Helper limitations track unresolved declared saved controls. See
`keybind_manager/parsers/generic_saved.py`, `keybind_manager/parsers/mcm_saved.py`,
`keybind_manager/scanner.py` and [#103](https://github.com/glitchwerks/mo2-keybind-manager/issues/103).

The 2026-12-27 read-only NAC Save4 measurement used the production scanner
with a physical profile approximation (3,896 Data layers, 590 active BSA
archives). It recovered the following additional rows, as recorded in PR
[#104](https://github.com/glitchwerks/mo2-keybind-manager/pull/104).

| Source | Assigned | Unbound | Owners |
| --- | ---: | ---: | ---: |
| Papyrus keymap | 35 | 33 | 20 |
| Papyrus JSON keymap | 1 | 4 | 1 |
| MCM Helper saved keymap | 1 | 0 | 1 |
| Total | 37 | 37 | 22 |

The production worker scan took 27.01 seconds. The snapshot reported no
missing paths and six candidate scripts were unreadable or unsupported.
Twenty-one owners remained partially read. The selected ESS and SKSE co-save
hashes were unchanged. The profile approximation is separate evidence from
the actual MO2 dialog live verification tracked in #103.
