# Embedded MO2 WebView prototype

Issue [#139](https://github.com/glitchwerks/mo2-keybind-manager/issues/139)
qualifies a temporary Qt WebEngine host for the existing viewer. It is a
development tool outside the released plugin package.

The shared v1.8.0 renderer passed in official MO2 2.5.0 and 2.5.2,
and the same published selected-save snapshot passed across modded MO2,
Magelight and a standalone offline browser (#139, PR #145). The latter
rendered all 81 active rows out of 157 and verified search, filter facets,
reset, refresh and local JSON import/recovery with zero external requests
and zero uncaught JavaScript exceptions.

## Requirements

- An idle 64-bit Windows MO2 2.5-series installation with its own Qt
  WebEngine runtime and the reviewed v1.8.0 Keybind Manager release.
- The matching official PyQt6-WebEngine Windows ABI3 wheel, extracted into a
  separate local directory. The prototype pins the two extension hashes in
  `tools/webview_dependencies.py` and copies only QtWebEngineCore.pyd and
  QtWebEngineWidgets.pyd. The pinned wheels contain the bindings and metadata;
  they declare the native Qt runtime as a separate dependency. The prototype
  uses MO2's installed native runtime. [PyQt6-WebEngine 6.5.0](https://pypi.org/project/PyQt6-WebEngine/6.5.0/)
  and [6.7.0](https://pypi.org/project/PyQt6-WebEngine/6.7.0/), retrieved 2027-01-01.
- The matching official CPython Windows x64 embeddable archive's `python3.dll`,
  the stable-ABI forwarder imported by the two extensions. The runner pins
  its SHA-256 and stages only that DLL. MO2's installed versioned Python DLL supplies
  its Python implementation.
- A repository checkout and Python environment with the standard development
  dependencies. No WebEngine packages need to be installed into that
  environment.

For MO2 2.5.2 the pinned wheel is
`PyQt6_WebEngine-6.7.0-cp38-abi3-win_amd64.whl` (SHA-256
`e79191e626303b11ae9a3ee98e70160f50bc90a9c4df92df17bade8290e139e8`).
Obtain it from the [PyPI release](https://pypi.org/project/PyQt6-WebEngine/6.7.0/).
Obtain the forwarder from the [CPython 3.12.3 Windows embeddable archive](https://www.python.org/ftp/python/3.12.3/python-3.12.3-embed-amd64.zip)
(archive SHA-256 `38b265fc0612027a126ae54d2485101f041b61893e41ef4f421dee6ac618a99e`,
`python3.dll` SHA-256 `d2e348e615a5d3b08b0bac29b91f79b32f0c1d0be48976450042462466b51123`).
The native Qt runtime and its compatibility with the extensions are
qualification criteria for the installed host. The runtime selection and all
approved binary/source artifact hashes and download URLs are in
`tools/webview_dependencies.py`.

## Supported runtime matrix and local support bundles

The official stable releases in the supported 2.5 series are
[2.5.0](https://github.com/ModOrganizer2/modorganizer/releases/tag/v2.5.0) and
[2.5.2](https://github.com/ModOrganizer2/modorganizer/releases/tag/v2.5.2).
The [official release listing](https://github.com/ModOrganizer2/modorganizer/releases)
was checked on 2026-12-31. The 2.5.1 releases are prerelease candidates.

| MO2 release | Embedded Python | Qt | Actual PyQt | PyQt WebEngine wheel | Additional V8 file |
| --- | --- | --- | --- | --- | --- |
| 2.5.0 | 3.11.5 | 6.5.0 | 6.5.3.dev2309101249 | 6.5.0 ABI3 x64 | Absent |
| 2.5.2 | 3.12.3 | 6.7.1 | 6.7.1 | 6.7.0 ABI3 x64 | Present |

The exact embedded versions were reported by the live plugin on both official
portable installations (#139, PR #145). The runner verifies the selected
Python, Qt compile/runtime and PyQt strings before loading the binding DLLs.
Other runtime combinations fail qualification instead of using an unmatched
binary. The older host uses the matching official CPython 3.11.5 Windows
embeddable archive and PyQt6-WebEngine 6.5.0 wheel from PyPI.

Both variants can build a small local support artifact from downloaded vendor
inputs, without installing extra Qt packages in MO2. The exact URLs and
hashes are in `keybind_manager/webview_dependencies.py`. Use the
[local preparation tool](../webview-support-setup.md) to obtain those archives
directly from their pinned URLs and prepare the support directory. The
explicit archive path mode used in prototype verification remains available:

```text
python -m tools.webview_dependencies --mo2-version <2.5.0 or 2.5.2> --wheel <vendor.whl> --sdist <vendor.tar.gz> --python-zip <CPython-embed.zip> --output <new-local-directory> --archive-output <new-local.zip>
```

The local ZIP contains exactly two PyQt WebEngine extensions, `python3.dll`,
the matching PyQt source archive, its GPL license, the CPython license and a
provenance manifest. The verified local artifacts compressed to 195,995 bytes
for MO2 2.5.0 and 207,831 bytes for MO2 2.5.2. Neither contains Qt or a separate
Python interpreter. It is possible to prepare these artifacts using the
vendor downloads locally. Public binary redistribution needs a final review
of corresponding source and build-source availability under the GPLv3, and
retention of the CPython license and notices. The source distributions are
included as verified inputs; exact reproduction of vendor binaries is not
established. See [Riverbank PyQt WebEngine licensing](https://riverbankcomputing.com/software/pyqtwebengine/intro),
[GPLv3 section 6](https://www.gnu.org/licenses/gpl-3.0.html),
[CPython 3.11.5 license](https://github.com/python/cpython/blob/v3.11.5/LICENSE)
and [Qt WebEngine licensing](https://doc.qt.io/qt-6.5/qtwebengine-licensing.html)
(retrieved 2026-12-31).

## Run

From the repository root, use the project interpreter and pass the exact
installation, instance base, profile, extracted wheel's PyQt6 directory and a
new local report destination. The working configuration for the official
portable MO2 2.5.2 host uses both renderer staging options.

```text
python -m tools.probe_mo2_webview --mo2-dir <install> --instance-dir <base> --profile <profile> --bindings-dir <wheel/PyQt6> --python-forwarder <python3.dll> --stage-renderer --stage-renderer-resources --report <local/report.json>
```

Add `--instance <name>` for a named MO2 instance. The default is portable.
Pass `--mo2-version 2.5.0` for the older runtime and use the corresponding
support bundle's `PyQt6/` and `python3.dll` paths. The default variant is 2.5.2.
`--expected-build <id>` supports a specifically stamped installation matching
the reviewed source. `--live-scan` explicitly selects a read-only profile scan
instead of the synthetic scanner fixture. `--snapshot <viewer.json>` reads an
explicit exported snapshot for identical cross-host inputs. Start with the default synthetic
probe; it captures a local screenshot alongside the JSON if the Qt widget can
be grabbed. Live and supplied-snapshot screenshots are disabled, and the
report contains a canonical binding digest for equality checks.

`--stage-renderer` is an opt-in experiment for hosts where the Chromium
subprocess fails to resolve Qt DLLs. The runner copies the installed
`QtWebEngineProcess.exe` and its identified Qt DLL dependency closure into
the temporary probe folder and compares SHA-256 hashes with their originals.
`--stage-renderer-resources` additionally co-locates the installed ICU,
Chromium resource and V8 snapshot files, and locale pack files in matching
subdirectories. The runner sets the owned process's resource and locale paths
to the staged locations and leaves Chromium sandboxing enabled. The copied
files are removed after MO2 exits. On the qualified host the copied renderer,
DLLs and resources total 205,731,645 bytes (about 196 MiB).

For reusable local packaging, `--renderer-cache <local-cache-directory>`
stages the complete matching layout on first use and then reuses the
content-addressed directory, checked against the exact current installed
native file hashes. The cache is outside the MO2 install and instance. It
rejects unexpected files, unsafe links and changed or mismatched contents;
the verified directory is published atomically. An installation update
produces a different cache identity. This avoids repeatedly copying the
large native runtime and avoids rehosting it in the support ZIP. See
`keybind_manager/webview_renderer_cache.py` and its targeted tests.

`--configure-in-plugin` tests setting the renderer executable and resource
paths during the opt-in temporary plugin's initialization. The default
qualification path sets them in the owned MO2 process before startup.

The runner launches and closes the selected MO2, copies a temporary helper
only after verifying that the helper does not already exist, and checks
the loaded target inside MO2. It removes its own helper after MO2 exits.
It validates the active profile identity and verifies the original persisted
profile entry and Keybind Manager settings after exit.

## Qualification

The helper opens an ephemeral QWebEngineProfile and a QWebEngineView hosted
in a Qt dialog, using a QWebChannel slot with one allowed logical file path.
The snapshot is held in memory. The JavaScript host adapter translates the
existing viewer's file-read request to the slot. The probe copies the
unmodified viewer JavaScript, CSS and fonts to its temporary page directory.
The HTML gains the adapter, QWebChannel script and a restrictive content
security policy. An exact URL allowlist and a navigation override constrain
WebEngine resources and navigation.

The report records the installed Python, Qt and PyQt versions, runtime module
locations, shared OpenGL context state, coverage, rendered rows, filters,
keyboard focus transitions via Qt key events, reset, refresh through the
WebChannel, an invalid file request, blocked navigation and a denied local
script load, and view reopening.
A missing or incomplete report fails the runner. Keep local installation
details, report files and screenshots private.

## Initial installed-host results

The Windows MO2 2.5.2 host reported embedded Python 3.12.3, PyQt 6.7.1 and
Qt 6.7.1. Importing the two PyQt WebEngine extensions initially failed with a
missing DLL. Their PE import tables both reference `python3.dll`; supplying
the pinned stable-ABI forwarder and using the host-native Qt DLL directories
allowed both imports and a QWebEngineView to initialize. WebEngine reported
version 6.7.1 and Chromium 118.0.5993.220.

The renderer terminated with `0xC0000135` (missing DLL) before the local
viewer document finished loading. Staging the original renderer executable
beside its identical native Qt dependencies advanced the renderer failure to
`0xC0000409`, followed by an access violation in the MO2 process during the
failed view's teardown. The probe defers synchronous view destruction on
failed loads or reported renderer terminations.

## Isolated official host results

On 2026-12-31, qualification used the official [MO2 2.5.2 portable archive](https://github.com/ModOrganizer2/modorganizer/releases/download/v2.5.2/Mod.Organizer-2.5.2.7z)
(149,660,212 bytes, observed SHA-256
`e6376efd87fd5ddd95aee959405e8f067afa526ea6c2c0c5aa03c5108bf4a815`).
The release metadata did not provide a publisher hash. Its renderer executable,
Qt6Core and Qt6WebEngineCore DLLs matched the initially tested host by hash.
The portable command omits the `--instance` option. The stock implementation
interprets an explicitly empty value as an instance-info query and exits
before opening its interface ([MO2 command line source](https://github.com/ModOrganizer2/modorganizer/blob/v2.5.2/src/commandline.cpp)).

The disposable installation used an empty `portable.txt` lock, local data paths,
MO2 offline mode and the committed `tests/fixtures/golden/` fixture. It used a
scratch-only BasicIniGame definition with a zero-byte executable validity marker,
an empty Data, Documents and Saves tree and a synthetic profile. No real game
installation, account or saved game was needed. Its release plugin files matched
the published v1.8.0 archive by hash. To reproduce the layout, extract the
official archive into a new scratch `install/` directory and create separate
`game/` and `instance/` directories beside it. In `game/`, create empty
`Data`, `Documents`, and `Saves` directories and an empty `ProbeGame.exe`
validity marker. Never launch the marker. In `install/plugins/basic_games/games/`,
create `game_kbm_synthetic.ini` with the following contents, resolving the
placeholder paths inside the new scratch tree.

```ini
[DEFAULT]
Name=KBM Synthetic Game Support
Author=Keybind Manager prototype
Version=1.0.0
GameName=KBM Synthetic Game
GameShortName=kbmsyntheticgame
GameBinary=ProbeGame.exe
GameDataPath=Data
GameDocumentsDirectory=<scratch game/Documents>
GameSavesDirectory=<scratch game/Saves>
```

Create the empty portable lock in `install/` and configure its new
`ModOrganizer.ini` as follows.

```ini
[General]
gameName=KBM Synthetic Game
gamePath=@ByteArray(<absolute scratch game path>)
selected_profile=@ByteArray(Synthetic)
first_start=false
version=2.5.2
[Settings]
base_directory=<absolute scratch instance path>
offline_mode=true
check_for_updates=false
hide_api_counter=true
```

Copy the golden fixture's `mods/` and `overwrite/` into `instance/`.
Create `instance/profiles/Synthetic/` with a `modlist.txt` containing
one `+<mod directory name>` line for each fixture mod, `plugins.txt` and
`loadorder.txt` containing only a comment, and `settings.ini` with
`local_saves=true` and `local_settings=true` under `[General]`. Unpack the
published v1.8.0 plugin ZIP into `install/plugins/`. Run the command above
against these scratch directories with `--profile Synthetic`.
Raw local reports are kept private; the aggregate observations are recorded
in #139 and PR #145.

| Configuration | Observed outcome |
| --- | --- |
| Original native renderer layout, staged Python extensions and forwarder | Both shared OpenGL context checks true; renderer exits `0xC0000135` |
| Co-located executable and ten Qt DLLs, resources at original paths | Renderer exits `0xC0000409` |
| Co-located executable, DLLs, six resource files and locale pack | Viewer loads, bridge works, close and reopen succeeds |

Both failed isolated runs exited MO2 normally with deferred teardown. The
co-located resource variant passed five independent launches. Four used the
final 11-check harness: three synthetic snapshot runs and one live MO2 VFS scan
of the synthetic profile. Every final run rendered 17 active bindings out of 19,
loaded both fresh views, recorded three successful bridge reads and one denied
request, and blocked an attempted local script outside the allowlist. No renderer
termination was recorded and the original profile and Keybind Manager settings
were verified after exit. The proof validator explicitly rejects incomplete
page loads, renderer terminations and deferred view cleanup; the last run
passed with that stricter gate.

The result qualifies Qt WebEngine as the preferred renderer on the tested
official MO2 2.5.2 runtime. The local resource bundle is required by the proven
configuration. The two previous failure codes establish an observed dependency
and resource-layout sensitivity, while the specific internal fatal condition was
not independently extracted. Qt documents its deployment layout and resource
lookup rules in [Qt WebEngine deployment](https://doc.qt.io/archives/qt-6.7/qtwebengine-deploying.html)
and the [6.7.1 resource resolver source](https://github.com/qt/qtwebengine/blob/v6.7.1/src/core/web_engine_library_info.cpp)
(retrieved 2026-12-31).

## Final packaged-runtime and shared-viewer qualification

Both official stable MO2 2.5-series releases pass the same 11-check harness.
The exact PyQt development version observed in 2.5.0 is required by its runtime
selection. Its initial version guard rejected the release-note shorthand before
loading a binding. The older renderer reported Chromium 108.0.5359.220 and
uses five resource files plus the locale pack. The newer one reported Chromium
118.0.5993.220 and uses the additional V8 file.

| Actual host and input | Verified cache | Active/total | Outcome |
| --- | --- | --- | --- |
| Official 2.5.0, synthetic snapshot | New, 186,349,635 bytes | 17/19 | 11/11 |
| Official 2.5.0, live synthetic VFS scan | Reused | 17/19 | 11/11 |
| Official 2.5.2, live synthetic VFS scan | Reused, 205,731,645 bytes | 17/19 | 11/11 |
| Modded 2.5.2, live profile scan before visibility overrides | Temporary layout | 294/350 | 11/11 |
| Modded 2.5.2, exact published selected-save snapshot | Reused | 81/157 | 11/11 |

The four packaged-host runs used the extracted support ZIPs and configured the
renderer paths in the temporary Python plugin's `init()` callback, before
creating a WebEngine view. The earlier live-profile run used a temporary layout.
All packaged runs completed two page loads with no renderer termination and
clean teardown. The final modded host reused the byte-identical cache prepared
from official 2.5.2. Its full row digest, displayed source and set-in details, profile and
selected-save captions, notice and all coverage counts matched the exact
snapshot read by the real in-game viewer.

After the review fixes, both official hosts and the modded host repeated the
warm-cache packaged probe successfully (all 11 checks each). The helper was
removed and profile and settings restoration verified in all three runs.
Focused regression tests cover incomplete helper write/close, exclusive
creation races, and profile restoration despite a missing or changed helper.

In the real Magelight session, the selected-save caption, generation timestamp,
81/157 active coverage and a representative one-row search result were visually
verified against the publication. Escape returned control to gameplay and the
test exited without saving. Simulated mouse clicks did not activate the refresh
or reset controls in this session. The identical released Magelight assets
had already passed the in-game refresh test for v1.8.0. The final Qt run
independently verified search, reset, refresh, keyboard navigation, all filter
facets, rejected requests and close/reopen with the same selected-save data.
The exact same publication was also exported into a standalone HTML document
and rendered in offline Chromium 159. All 81 active rows, 63 saved bindings,
displayed assignments, captions and coverage matched the embedded payload;
fonts, search, all filter facets, clear, reset, refresh, invalid JSON rejection
and valid JSON recovery passed with zero external requests and zero uncaught
JavaScript exceptions. The prior released standalone browser test and 16
shared renderer tests also passed. The release installation, profile,
publication, viewer settings and all ten save and co-save fingerprints were
verified after restoration. These
are anonymized measurements recorded in #139 and PR #145; raw reports, profile
identifiers, binding digests and screenshots remain local.

## Host decision and remaining release integration

Qt WebEngine is qualified as the preferred embedded MO2 renderer for the
official 2.5.0 and 2.5.2 runtimes. Use the shared local web assets, small matched
support bundle, verified native-renderer cache and early plugin initialization.
Magelight remains the in-game host. WebView2 is the fallback if a later runtime
fails qualification. The initial WebView2 research identified an available
Evergreen runtime and a WinForms host; implementation was paused when Qt
qualification succeeded.

The prototype does not install a production UI route. Phase #142 must integrate
runtime setup and validated host operations into the normal MO2 tool entry,
including behavior if MO2's other native web views are already initialized.
Phase #144 must complete the v2.0 distribution, corresponding-source and
license review and final release verification. The support ZIPs generated for
this prototype are local qualification artifacts.

### Cutover support-bundle audit (#144)

The two pinned local qualification ZIPs were rebuilt from their verified vendor
inputs and matched byte-for-byte on 2027-01-01. Their seven-member archive
boundary excludes native Qt, renderer resources and a Python interpreter.
The extracted support directory may also contain a host-generated native cache;
use the builder's ZIP output for package qualification. The wheel-generated
binding metadata and version-specific build-tool information are available for
the provenance/notice review. The v2.0 distribution decision is to ship the
source-only preparation tool, which fetches vendor artifacts at the pinned
upstream locations and retains their source and notices locally. The full vendor
build-source review would be needed before any public delivery of prebuilt
support binaries. [Sources: `tools/webview_dependencies.py`,
`keybind_manager/webview_dependencies.py`, #139, PR #145, #144;
[Riverbank licensing](https://www.riverbankcomputing.com/software/pyqtwebengine/intro),
[PyQt-builder](https://pyqt-builder.readthedocs.io/en/stable/introduction.html),
retrieved 2027-01-01.]

## Local support for the integrated MO2 tool

For the integrated tool, prepare the matching local support bundle with the
[source-only preparation tool](../webview-support-setup.md) and keep it outside
the MO2 installation. Set
`webview_support` in Keybind Manager's MO2 plugin settings to the absolute
extracted bundle directory containing `manifest.json`, `PyQt6/` and
`python3.dll`. Restart MO2 so Keybind Manager can configure the renderer
during plugin initialization. The controlled local test runner may set
`KEYBIND_WEBVIEW_SUPPORT` instead of changing persistent plugin settings.
`KEYBIND_WEBVIEW_CACHE` optionally selects an absolute external cache
directory, including a previously verified prototype renderer cache. The
default cache is the `cache/` directory beneath the extracted bundle.

The plugin validates the actual embedded Python, Qt runtime and PyQt versions
against the pinned variants and independently rehashes the required `.pyd`
files and forwarder. It prepares or validates the content-addressed native
renderer using only the corresponding installed MO2 Qt files and resources.
The PyQt imports occur when opening the shared view, after the native shared
OpenGL context is available. Missing, mismatched or unsupported local support
produces a native diagnostic with configuration and restart guidance. Renderer
failure after opening offers Retry and Close. The temporary comparison route
was retired in PR #152 after live parity verification. Dependency fetching and
installation remain local support preparation steps.

The shared view uses an off-the-record Qt profile and a new local document
session. Its exact packaged scripts, fonts, stylesheet and WebChannel script
are URL-allowlisted. The native bridge receives bounded JSON requests from
the connected desktop document. Its controller validates all privileged
commands against the active profile, scan generation and opaque handles.
