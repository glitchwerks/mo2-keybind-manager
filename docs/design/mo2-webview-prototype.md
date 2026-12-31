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
new local report destination. For example:

```text
python -m tools.probe_mo2_webview --mo2-dir <install> --instance-dir <base> --profile <profile> --bindings-dir <wheel/PyQt6> --python-forwarder <python3.dll> --report <local/report.json>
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
It points only the owned process to that executable and retains the standard
Chromium sandbox. The copied files are removed after MO2 exits.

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
locations, coverage, rendered rows, filters, reset, refresh through the
WebChannel, an invalid file request, blocked navigation and view reopening.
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
failed view's teardown. No successful WebChannel or DOM verification was
obtained. The probe now defers synchronous view destruction on failed loads
or reported renderer terminations. That failure-path change still needs
verification in a disposable host.

Further qualification requires a clean, isolated MO2 installation. Keep the
renderer sandbox enabled and evaluate the native host compatibility before
running these experiments again in a normal modded installation. Issue #139
remains open pending that qualification.
