# Keybind Manager 2.0 — unified user interface

Approved architecture and migration roadmap, tracked by the [v2.0.0 milestone](https://github.com/glitchwerks/mo2-keybind-manager/milestone/8) and parent [#138](https://github.com/glitchwerks/mo2-keybind-manager/issues/138). The baseline is the released v1.8.0 tree at `b4ef9c1`. The desktop host uses the qualified Qt WebEngine integration (#139).

## Goal

Maintain one user-interface application for MO2 and Magelight in Skyrim, with a synthetic browser preview for development and verification. Use the compact v1.8.0 desktop layout as the functional baseline, with shared responsive components and controller-friendly progressive disclosure in game. Preserve the existing analysis, detailed evidence and saved-game support. Consolidate the behavioral UI tests so new filters, grouping, navigation and display features have one implementation and one primary test suite. [#149](https://github.com/glitchwerks/mo2-keybind-manager/issues/149) retires the external browser tools and revises the original offline export scope.

## v1.8 architecture baseline

| Component | v1.8 baseline | 2.0 direction |
| --- | --- | --- |
| Scanner and analysis | Python parsers, normalized keys, source precedence, overrides, conflict findings and save extraction | Preserve as authoritative domain backend |
| MO2 interface | PyQt6 dialog, models, delegates, filters, save and shortcut pickers | Replace the custom presentation layer with the shared web application |
| Magelight viewer | Local HTML/CSS/JS, simplified active-binding browsing | Render the same shared application with game capabilities |
| Development browser preview | Identical viewer assets embedded in a local HTML document | Synthetic offline test harness (#149) |

The v1.8 desktop UI used roughly 5,400 lines of custom Qt UI code across `keybind_manager/ui/`. The v1.8 browser and Magelight shared the roughly 400-line `v1.8.0:keybind_manager/assets/viewer/viewer.js` renderer. Their filtering and state handling duplicated a subset of `view.py` and `query.py`. Schema 2 exported active eligible bindings, display labels and aggregate coverage. This baseline established the shared application's need for inactive rows, numeric chord identity, findings and source layers. [Architecture baseline, `v1.8.0:keybind_manager/ui/dialog.py:L106-L139`, `v1.8.0:keybind_manager/ui/bind_model.py:L69-L176`, `v1.8.0:keybind_manager/view.py:L604-L773`, `v1.8.0:keybind_manager/viewer.py:L124-L171`, `v1.8.0:keybind_manager/assets/viewer/viewer.js:L95-L168`, `v1.8.0:keybind_manager/browser_viewer.py:L13-L44`.]

## Proposed architecture

```mermaid
flowchart TB
  S[Python scanner and save readers] --> A[Python precedence and conflict analysis]
  A --> P[Versioned UI projection and analysis summary]
  P --> M[MO2 adapter]
  P --> G[Magelight snapshot adapter]
  P --> B[Synthetic browser preview adapter]
  M --> U[Shared HTML CSS JavaScript application]
  G --> U
  B --> U
  U --> V[Shared browse state, queries, facets, grouping, inspector]
  V --> T[One frontend behavioral test suite]
  M --> H[Validated Python host actions]
  H --> S
```

The shared application owns table rendering, summary presentation, query parsing, facet selection and marginal counts, filtering, grouping, sorting, inspector presentation, keyboard navigation and the common component styles. Keep the Python analysis authoritative. Visibility and assumed-default options can change the actual findings, so those operations go through the Python backend. The frontend uses the returned analysis population, finding identities and summary counts while applying browsing filters locally. This preserves the distinction between browsing and analysis already present in Python. [Sources: `keybind_manager/view.py:L328-L359`, `L577-L773`, `L841-L893`, `keybind_manager/scanner.py:L242-L306`, `keybind_manager/query.py:L30-L76`, `L90-L231`.]

Start with the existing local static HTML/CSS/JS assets and the same typography and visual system in every host. Introduce a build step or frontend framework only if the prototype establishes a concrete need. Magelight's embedded renderer is WebKit-based and has a more constrained web feature set than Chromium. Keep scripts/resources local, test the chosen CSS and JavaScript features at the supported minimum host, and avoid relying on modern browser-only APIs. [Magelight troubleshooting](https://github.com/Severause/MagelightUI/blob/main/docs/TROUBLESHOOTING.md#blank-page), [Ultralight supported web features](https://github.com/ultralight-ux/Ultralight/wiki/Supported-Web-Features), retrieved 2026-12-31.

### Host selection

| Option | Fit | Qualification |
| --- | --- | --- |
| Embedded Qt WebEngine + QWebChannel | Preferred. Retain the MO2 Tools entry and a native MO2-owned window | Both installed MO2 2.5.2 builds ship Qt 6.7.1 native WebEngine DLLs, process/resources and Python WebChannel. The Python WebEngine bindings are absent. Prototype matching binding interoperability, dependencies, redistribution, lifecycle and supported MO2 versions |
| WebView2 desktop helper | Fallback if native embedding cannot be supported reliably | Use a separate desktop window with bounded, session-scoped IPC into the MO2 plugin. Verify the WebView2 runtime, offline packaging and window/focus lifecycle |
| Local desktop browser | Fastest bridge/projection prototype or fallback | Requires an authenticated session-scoped loopback service because the host browser does not access MO2 APIs directly. A local read-only export already works |
| Magelight | Existing in-game host | Retain local file reads and configured input mapping. Verify the shared application on the real host |

The embedded Qt WebEngine host is qualified on both official stable MO2 2.5-series releases, 2.5.0 and 2.5.2, with matched local support bundles, a verified native-renderer cache and renderer path configuration during the temporary plugin's initialization. The same selected-save snapshot passed the modded MO2 and actual Magelight comparison, establishing the primary host strategy. Phase #142 integrates this runtime setup into the normal tool entry. Phase #144 completes public redistribution and release qualification. [Prototype qualification](mo2-webview-prototype.md), [#139](https://github.com/glitchwerks/mo2-keybind-manager/issues/139), [PR #145](https://github.com/glitchwerks/mo2-keybind-manager/pull/145). External references: [MO2 2.5.0](https://github.com/ModOrganizer2/modorganizer/releases/tag/v2.5.0), [MO2 2.5.2](https://github.com/ModOrganizer2/modorganizer/releases/tag/v2.5.2), [Qt WebEngine deployment](https://doc.qt.io/qt-6/qtwebengine-deploying.html), [QWebEngineView](https://doc.qt.io/archives/qt-6.7/qwebengineview.html), [Qt WebChannel JavaScript API](https://doc.qt.io/qt-6/qtwebchannel-javascript.html), [PyQt-WebEngine distribution](https://www.riverbankcomputing.com/software/pyqtwebengine/intro), [WebView2 distribution](https://learn.microsoft.com/en-us/microsoft-edge/webview2/concepts/distribution), [WebView2 messaging](https://learn.microsoft.com/en-us/microsoft-edge/webview2/how-to/communicate-btwn-web-native), retrieved 2026-12-31.

### Shared data contract and host capabilities

See [shared viewer data contract](shared-ui-projection.md) for the phase #140
schema, publication compatibility, host request identity and parity corpus.

Evolve the snapshot into a versioned, renderer-oriented projection. Reuse the existing immutable Python model and analysis outputs. The minimum projection contains snapshot generation, mode, caption, freshness and coverage, stable-in-generation row IDs, numeric chord/device identity and display labels, source and provenance, status and context, analyzed finding groups with row membership, summary counts, and safe inspector details. The contract also carries supported facet option catalogs, including zero-count choices, derived File/Disk and modifier/key-group classifications, scope and category row memberships, and canonical normalized query fields. Python produces domain-derived classifications and labels, and the shared frontend applies query and browsing state. Preserve legacy schema 1/2 import behavior with explicit unavailable capabilities for missing data. `reapply` renumbers bindings on each result, so bridge actions identify the session, profile, scan generation and row/source ID. Persistent overrides continue to use existing stable setting identities internally. [Sources: `keybind_manager/model.py:L61-L154`, `keybind_manager/scanner.py:L242-L306`, `keybind_manager/view.py:L273-L296`, `L577-L773`, `keybind_manager/viewer.py:L124-L171`, `v1.8.0:keybind_manager/ui/dialog.py:L1677-L1711`.]

Use an allowlisted portable projection for game and the synthetic development preview, excluding hidden rows, physical paths and raw values with potentially sensitive contents. Supply safe winning-source and layer descriptions in the portable inspector. Retrieve additional desktop inspector details and perform native actions through a validated host command and opaque row/source handles. Test that portable publications contain only the approved fields, and render snapshot strings as text. [Sources: `keybind_manager/model.py`, `keybind_manager/projection.py`, `keybind_manager/browser_viewer.py`.]

Version the new projection separately during migration. The v1.8 exporter and companion are independently installed, and the existing 0.3 viewer reads `viewer.json` using legacy schemas. During coexistence, publish the new projection at a distinct compatible path and preserve the schema 2 export for legacy hosts. The new renderer can use a legacy snapshot with a reduced-capability notice. Qualify old exporter/new companion, new exporter/old companion, synchronized upgrade, missing/stale export and downgrade. After compatibility is proven, the legacy serializer can remain a small compatibility adapter while the presentation code converges. [Sources: `keybind_manager/viewer.py:L23-L26`, `L174-L188`, `v1.8.0:keybind_manager/assets/viewer/viewer.js:L38-L93`, `keybind_manager/plugin_tools.py:L32-L132`.]

| Capability | MO2 | Magelight | Development browser preview |
| --- | --- | --- | --- |
| Same search, facets, groups, summary and inspector | Yes | Yes, for published data | Yes, for snapshot data |
| Profile/save identity and coverage | Live selected scan | Published snapshot | Embedded synthetic snapshot |
| Refresh | Rescan live MO2 VFS | Reread local publication | Synthetic test callback |
| Save browser, analysis changes and publication | Typed host operations | Read-only snapshot | Read-only snapshot |
| Open source, clipboard/file picker, shortcut settings | Native host actions | Evidence display | Evidence display |
| Interaction state | MO2 preferences | Profile-scoped local state | Local snapshot state |

An in-game snapshot reflects the published visibility and analysis choices. The game can browse, filter and inspect them, and it continues to identify the currently loaded save as unknown. Keep Magelight's existing file-only manifest and use capabilities to present the appropriate Tools actions. Current Magelight documentation specifies async read access to declared folders (8 MB per read in current documentation). Qualify limits on the supported installed host. Use compact projections and measure real payload size before deciding whether partitioning is needed. During gameplay, Magelight consumes the published snapshot independently of the MO2 process. [Sources: `Magelight/KeybindManager/manifest.json:L1-L21`, `v1.8.0:keybind_manager/assets/viewer/viewer.js:L72-L93`, `v1.8.0:keybind_manager/assets/viewer/viewer.js:L296-L333`, `v1.8.0:docs/design/in-game-keybind-viewer.md:L42-L87`, [Magelight file access](https://github.com/Severause/MagelightUI/blob/main/docs/MANIFEST.md#reading-files), [Magelight SDK](https://github.com/Severause/MagelightUI/blob/main/docs/SDK.md), retrieved 2026-12-31.]

Desktop RPC should allow a small set of explicit actions such as rescan, browse/select/clear save, apply context/visibility changes, open a source by validated handle, publish and shortcut selection. Requests and responses carry the session, request ID, profile, save identity and scan generation where applicable. Cancel or discard stale work on profile changes, disconnect or close, serialize analysis mutations and reject mismatched responses. Keep MO2 VFS capture on its UI thread and parsing on the worker. Restrict privileged bridges to packaged local content with origin/session isolation, validated commands and recoverable unsupported-host behavior. [Sources: `keybind_manager/plugin_tools.py`, `v1.8.0:keybind_manager/ui/dialog.py`, `keybind_manager/ui/shared_dialog.py`, [MO2 IPluginTool API](https://www.modorganizer.org/python-plugins-doc/autoapi/mobase/index.html#mobase.IPluginTool), retrieved 2026-12-31.]

## Implementation sequence

| Phase | Work package | Effort / dependency | Exit gate |
| --- | --- | --- | --- |
| 1 | [Host feasibility prototype #139](https://github.com/glitchwerks/mo2-keybind-manager/issues/139) | Medium–high, first | Same actual viewer bundle loads in MO2 and Magelight; desktop requests a real or synthetic scan through an isolated typed bridge; input/focus/close and disconnect/restart work, runtime compatibility and redistribution measured; choose host strategy |
| 2 | [Common UI projection and parity fixtures #140](https://github.com/glitchwerks/mo2-keybind-manager/issues/140) | High, after 1 | Versioned projection, profile/save/session and generation guards, redacted exports, legacy compatibility, exact fixture parity for findings, row membership, labels, option catalogs and counts, including Unicode/casefold, modifier aliases and same-label device collisions |
| 3 | [Unified browsing/components #141](https://github.com/glitchwerks/mo2-keybind-manager/issues/141) | High, after 2 | Implement the v1.8 layout and candidate responsive/controller UX once; one search grammar, facets, grouping, sorting, inspector and state model; shared DOM tests pass |
| 4 | [MO2 host integration and full parity #142](https://github.com/glitchwerks/mo2-keybind-manager/issues/142) | High, after 1–3 | Preserve real scan/retry, save browsing, overrides, visibility, source actions, publication/export and settings. Native file/OS dialogs remain host actions. Use existing Python save and shortcut data logic while migrating custom UI. Live desktop parity and rollback verified |
| 5 | [Magelight convergence #143](https://github.com/glitchwerks/mo2-keybind-manager/issues/143), [browser tool retirement #149](https://github.com/glitchwerks/mo2-keybind-manager/issues/149) | Medium–high, after 2–3 | Shared application assets match across packages; synthetic offline preview, real in-game render/controller/refresh/close, paired snapshot coverage and removal of user-facing browser tools verified |
| 6 | [Cutover, simplify and release #144](https://github.com/glitchwerks/mo2-keybind-manager/issues/144) | High, after 4–5 | Compare v1.8 and v2 results using fixtures and representative live scan; remove legacy Qt UI route and redundant browse logic after parity; validate package and release candidate |

During coexistence, freeze new feature development in the old Qt presentation and use its behavior as a regression oracle. Retire redundant Python presentation functions once all production callers transition. Keep Python scanner, conflict, source and save tests. This makes the temporary compatibility route removable, rather than turning the migration into a permanent second UI. [Sources: `keybind_manager/view.py:L604-L773`, `L841-L893`, `v1.8.0:keybind_manager/ui/dialog.py:L1390-L1560`, `tests/test_view.py`, `tests/test_view_key_filter.py`, `v1.8.0:tests/test_dialog.py`, `.github/workflows/test.yml:L30-L63`.]

### Cutover qualification (#144)

PR #152 carries the shared-only native host and the classic UI retirement.
The installed comparison found identical semantic digests for profile-only,
selected-save, assumed-default and publication states. The shared renderer
also passed the in-game selected-save checks, including refresh, inspector
navigation and close/reopen. Raw setup-specific evidence is kept locally.

- Establish the semantic and timing baseline on the frozen synthetic parity corpus. Record the operation measured, row and finding parity, serialized publication sizes and repeated timing samples. The installed-host verification remains a separate measurement of actual WebEngine open, scan, input and lifecycle behavior. [Sources: `tests/fixtures/shared_projection.json`, `tests/test_projection_publication.py`, `tests/browse-model.test.cjs`, `tests/shared-browse-dom.test.cjs`, #144.]
- The extracted native lifecycle covers scan/state transitions, save revision checks, worker cancellation, native dialogs and publication. [Sources: `keybind_manager/ui/native_host.py`, `keybind_manager/ui/shared_dialog.py`, `tests/test_native_controls.py`, `tests/test_shared_dialog.py`, PR #152.]
- The classic table, filters, sidebar and comparison route are retired. Native controls, authoritative projection helpers, the paired legacy schema 2 commit marker and WebEngine recovery remain. [Sources: `keybind_manager/projection.py`, `keybind_manager/projection_publication.py`, `keybind_manager/plugin_tools.py`, PR #152.]
- Qualify matched local support bundles for the supported MO2 hosts, verify the candidate packages and rollback, and record outstanding hardware checks before publishing 2.0. Distribute the source-only preparation tool; users fetch the pinned vendor archives from their upstream sources and prepare support locally. [Sources: `tools/webview_dependencies.py`, `tools/package_support.py`, `tools/package_plugin.py`, `tools/package_viewer.py`, [prototype qualification](mo2-webview-prototype.md), #144.]

## Testing and release qualification

| Test layer | Coverage |
| --- | --- |
| Python unit/golden suite | Parsers, precedence, conflicts, revision checks, analysis changes, projection and native command validation |
| Shared frontend domain suite | One query/filter/grouping/sort/state implementation, matching v1.8 fixture expectations including zero-count facets and inactive rows |
| Shared real-browser DOM suite | One component suite for desktop and game responsive layouts, keyboard and controller-key simulation, inspector, errors, synthetic preview and refresh |
| Thin adapter contract suites | MO2 async requests/replies and native actions, Magelight file interface mock and close events, synthetic preview. Assert packaged bundle identity |
| Actual host qualification | MO2 plugin load and host bridge, representative live profile/save and restoration, Magelight real launch/refresh/controller/return to gameplay, synthetic browser preview. Test supported embedded engines and narrow/large layouts |

The v1.8 CI baseline ran the PyQt offscreen Python suite across Python 3.11–3.13 and a separate Node viewer suite. Preserve the engine checks and progressively transfer UI behavior verification into the common suite. Measure initial open/scan, serialized data size, filter latency and game focus/frame responsiveness on v1.8 and the prototype before fixing regression budgets. [Sources: `v1.8.0:.github/workflows/test.yml:L30-L63`, `v1.8.0:tests/test_query.py`, `v1.8.0:tests/test_source_filters.py`, `v1.8.0:tests/test_dialog.py:L414-L502`, `v1.8.0:tests/test_browser_viewer.py:L83-L133`, `v1.8.0:tests/viewer.test.cjs`, `v1.8.0:tools/kbm_live_checks.py:L386-L485`.]

Expected implementation areas are the existing UI modules, `view.py` and `query.py` browse logic, `viewer.py` schema/publication, `browser_viewer.py`, common assets, `plugin_tools.py` host lifecycle, preferences and both package builders. Update Python/Node CI, the release UI checklist and live harnesses alongside migration. Scanner, parser and conflict behavior continue to use their existing tests.

## Backlog alignment and release acceptance

The v2.0.0 milestone groups these six independently verifiable delivery issues under unified UI feature parent #138 with native dependency links. Existing closed work #107/#108/#113/#114 supplies the baseline. #134 (consistent padding) is shared layout feedback and #109 (conflict explorer) is related inspector work. Keep #110, #111, #112, #117 and #135 as separate follow-up features; they can reuse the common UI foundation. The keycode reference sheet #135 should consume the canonical key mapping in a shared Tools component when scheduled. Runtime input/coverage work #37/#99/#101 retains its own tracking. These existing issues were checked on 2026-12-31.

Release 2.0 when MO2's v1.8 functional browsing and analysis parity, game read-only parity, shared component accessibility, host-specific lifecycle verification, package parity, regression coverage and rollback are satisfied. The release should ship one shared frontend, with host adapters and necessary operating-system controls specific to their platforms. The approved first phase is tracked by #139; its feasibility findings determine the desktop host strategy.
