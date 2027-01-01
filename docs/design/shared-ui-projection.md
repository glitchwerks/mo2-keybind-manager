# Shared viewer data contract

Phase [#140](https://github.com/glitchwerks/mo2-keybind-manager/issues/140)
defines the data model for the shared frontend before phase #141 implements
the browsing application. The qualified desktop host is Qt WebEngine
([#139](https://github.com/glitchwerks/mo2-keybind-manager/issues/139), PR #145).

## Projection

`keybind_manager/projection.py` derives schema 3 from an existing `ScanResult`.
The scanner and conflict engine remain authoritative. Apply visibility and
the optional assumed-default analysis using the existing Python view helpers.
The portable representation contains the visible rows, including inactive
rows, along with numeric chord identity, presentation labels, source and
layer descriptions, finding membership and row marks, summary membership,
filter catalogs, scopes and grouping. The row ID is valid only for the scan
generation; `scanner.reapply` renumbers rows when it rebuilds analysis.

The profile and selected save are captions. The generation is a nonnegative
integer. The UTC timestamp describes when the snapshot was generated; it does
not assert which save is currently loaded in Skyrim. Keep numeric key codes
even when keyboard and gamepad labels coincide. Maintain the Python-derived
query fields and modifier normalization so the new frontend can implement the
v1.8 query grammar and filtering without guessing source provenance or key
device from the label.

Portable data excludes hidden rows, physical and virtual source paths, raw
source values, source settings and native action handles. The winning source
and layers expose only descriptive provenance. Do not serialize `SourceRef`
or the native inspector indiscriminately. In particular, the existing
unpaired-modifier finding interpolates a source setting, so its portable
summary uses a safe generic description. Native behavior notes may include
co-save filenames; the portable inspector uses the status and provenance
instead of copying those notes. Desktop inspection can retrieve the native
details through the validated host operation. These decisions follow
`keybind_manager/model.py:L73-L119`, `keybind_manager/scanner.py:L242-L306`,
`keybind_manager/view.py:L328-L398,L577-L773,L841-L893`, and
`keybind_manager/conflicts.py:L55-L118`, and
`keybind_manager/handlers/extended_hotkeys.py:L102-L123`.

## Desktop action identity

Native requests carry the current session, profile, selected save revision,
scan generation and request ID. `keybind_manager/projection_host.py` provides
the session-bound lookup of opaque row/source handles against trusted
visible analysis rows. A host integrates the validated object with the
existing native operation, such as opening a source. A new generation or
closed session invalidates old requests and handles. A portable file never
grants native operations. Actual MO2 dispatch, worker cancellation and
source/file-dialog lifecycle are implemented in phase #142.

## Independent exporter and companion upgrades

`keybind_manager/projection_publication.py` prepares two snapshots from the
same analysis. The existing `SKSE/Plugins/KeybindManager/viewer.json` remains
schema 2. The new `SKSE/Plugins/KeybindManager/projection.json` uses schema 3.
Both carry the same optional random `publicationId`, profile, generation
timestamp and snapshot metadata. The old viewer ignores the additional
schema 2 field. The new file is replaced first, then `viewer.json` is replaced
as the commit marker using the existing atomic single-file writer.
The released reader accepts schemas 1 and 2 and reads only the legacy path
(`v1.8.0:keybind_manager/assets/viewer/viewer.js:L20-L93`); the writer already stages
and replaces one file (`keybind_manager/viewer.py:L124-L188`).

| Exporter | Consumer | Expected behavior |
| --- | --- | --- |
| v1.8 (schema 1/2) | v1.8 | Existing active-only viewer |
| v1.8 (schema 1/2) | New | Legacy snapshot with reduced capabilities |
| Paired schema 2/3 | v1.8 | Existing schema 2 viewer ignores pairing marker |
| Paired schema 2/3 | New | Full projection when both files match |
| New file missing, malformed or marker differs | New | Valid committed legacy snapshot with explicit reduced-capability notice |
| Missing or invalid legacy commit marker file | New | Report unavailable; do not trust an orphaned projection |
| Exporter downgraded to v1.8 | New | Legacy snapshot; stale projection is ineligible |
| Synthetic browser preview | New | Validate the embedded synthetic projection independently |

The new reader checks the pair's marker, profile, generation timestamp and
coverage before choosing schema 3. If writing the new file succeeds and the
legacy write fails, the previous legacy snapshot remains the committed
representation. A previous projection cannot be reused under a new legacy
marker. Phase #143 integrates the paired publication into launch refresh and
explicit save publication. Phase #149 retires MO2's external browser tools.
The schema 2 commit marker keeps the v1.8 companion compatible during migration.

## Parity corpus and verification

`tests/fixtures/shared_projection.json` combines the committed synthetic
golden scan with synthetic edge rows. It freezes Python v1.8 query and facet
results, row labels, summary membership and numeric grouping along with one
valid paired publication. It includes Unicode casefold, left/right modifier
aliases and keyboard/gamepad rows sharing a display label. Pin the US
fallback key labels in the fixture generator so a workstation keyboard layout
does not change committed expectations. To regenerate an intentional change,
run the `tests.test_projection_publication` test module with
`UPDATE_PROJECTION_FIXTURE=1` and review the fixture diff. The Python projection
and request tests verify domain parity, redaction, identities and publication
failure behavior; the Node viewer suite verifies old/new pairing and import
compatibility. Phase #141 will use the frozen cases for the common query,
faceting, grouping and DOM behavioral suite.

See [unified UI migration](unified-ui-v2.md) and the existing
[viewer lifecycle](in-game-keybind-viewer.md) for the host-specific rollout.
