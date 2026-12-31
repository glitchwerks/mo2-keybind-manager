# Embedded MO2 WebView prototype

Issue [#139](https://github.com/glitchwerks/mo2-keybind-manager/issues/139)
qualifies a temporary Qt WebEngine host for the existing viewer. It is a
development tool outside the released plugin package.

## Requirements

- An idle 64-bit Windows MO2 2.5.2 installation with its own Qt 6.7.1
  WebEngine runtime and the reviewed v1.8.0 Keybind Manager release.
- The official PyQt6-WebEngine 6.7.0 Windows ABI3 wheel, extracted into a
  separate local directory. The prototype pins the two extension hashes in
  `tools/probe_mo2_webview.py` and copies only QtWebEngineCore.pyd and
  QtWebEngineWidgets.pyd. The other wheel contents are unnecessary for the
  probe, including its bundled Qt runtime.
- The official CPython 3.12.3 Windows x64 embeddable archive's `python3.dll`,
  the stable-ABI forwarder imported by the two extensions. The runner pins
  its SHA-256 and stages only that DLL. MO2's installed `python312.dll` supplies
  its Python implementation.
- A repository checkout and Python environment with the standard development
  dependencies. No WebEngine packages need to be installed into that
  environment.

The pinned wheel is
`PyQt6_WebEngine-6.7.0-cp38-abi3-win_amd64.whl` (SHA-256
`e79191e626303b11ae9a3ee98e70160f50bc90a9c4df92df17bade8290e139e8`).
Obtain it from the [PyPI release](https://pypi.org/project/PyQt6-WebEngine/6.7.0/).
Obtain the forwarder from the [CPython 3.12.3 Windows embeddable archive](https://www.python.org/ftp/python/3.12.3/python-3.12.3-embed-amd64.zip)
(archive SHA-256 `38b265fc0612027a126ae54d2485101f041b61893e41ef4f421dee6ac618a99e`,
`python3.dll` SHA-256 `d2e348e615a5d3b08b0bac29b91f79b32f0c1d0be48976450042462466b51123`).
The native Qt runtime and its compatibility with the extensions are
qualification criteria for the installed host.

## Run

From the repository root, use the project interpreter and pass the exact
installation, instance base, profile, extracted wheel's PyQt6 directory and a
new local report destination. The working configuration for the official
portable MO2 2.5.2 host uses both renderer staging options.

```text
python -m tools.probe_mo2_webview --mo2-dir <install> --instance-dir <base> --profile <profile> --bindings-dir <wheel/PyQt6> --python-forwarder <python3.dll> --stage-renderer --stage-renderer-resources --report <local/report.json>
```

Add `--instance <name>` for a named MO2 instance. The default is portable.
`--expected-build <id>` supports a specifically stamped installation matching
the reviewed source. `--live-scan` explicitly selects a read-only profile scan
instead of the synthetic scanner fixture. Start with the default synthetic
probe; it captures a local screenshot alongside the JSON if the Qt widget can
be grabbed. Live probe screenshots are disabled.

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

## Remaining host qualification

Use the successful host layout for future shared UI work. Finish #139 by
checking the supported MO2 version matrix, agreeing on a practical local native
runtime cache or deployment layout, and reviewing license and redistribution
requirements for the PyQt WebEngine extensions and CPython forwarder. The
successful renderer test was confined to a disposable official host. Qualify
the real installed profile and Magelight as part of a staged acceptance test.
WebView2 remains a viable fallback, with Evergreen runtime and a small WinForms
host available on the test workstation; implementation was paused after the
successful Qt qualification.
