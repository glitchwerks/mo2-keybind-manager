# Prepare Keybind Manager's local WebEngine support

The shared MO2 viewer supports official Mod Organizer 2 versions **2.5.0** and
**2.5.2** on 64-bit Windows. Prepare the support for your exact MO2 version once,
using Python 3.11 or newer (standard library only). The release's
`keybind-manager-support-<version>.zip` contains this guide, the preparation
tool, its pinned input manifest in source and Keybind Manager's license.

1. Close MO2. Extract the support preparation ZIP to a convenient directory
   outside MO2's installation.
2. Open a Windows terminal in that extracted directory. Choose `2.5.0` or
   `2.5.2` to match your installed MO2 version. For example, using 2.5.2:

   ```text
   py -3 -m tools.webview_dependencies --mo2-version 2.5.2 --vendor-cache vendor-cache --output support-2.5.2
   ```

   Use `python` in place of `py -3` if that is your Python 3.11+ command.
   The tool downloads the three verified upstream inputs directly to
   `vendor-cache` and creates a new `support-2.5.2` directory. It checks
   SHA-256 pins before accepting any archive or required binary member. It
   reuses matching cached archives and refuses to replace existing cache
   inputs or support directories. Select a new output directory when
   preparing the other MO2 version. A cached source mismatch is reported
   as an error.
3. Install the matching Keybind Manager plugin ZIP in MO2's `plugins/`
   directory. Start MO2, open **Settings → Plugins → Keybind Manager**, and
   set `webview_support` to the absolute path of `support-2.5.2` (or
   `support-2.5.0`). Restart MO2 and open **Tools → Keybind Manager**.

MO2 supplies its own native Qt runtime. Keybind Manager copies the matched
native renderer files into a verified, local cache under the support directory
on first initialization. Leave the preparation and support directories outside
MO2's installation. The tool uses no network access during normal plugin use.

## Preparing from retained vendor archives

Use `--offline` with a populated vendor cache to prepare another bundle
without network access:

```text
py -3 -m tools.webview_dependencies --mo2-version 2.5.2 --vendor-cache vendor-cache --offline --output support-2.5.2-copy
```

Alternatively pass `--wheel`, `--sdist` and `--python-zip` with the three
downloaded paths. Both modes use the same pinned inputs and local bundle
builder. Run `py -3 -m tools.webview_dependencies --help` for all options.

## Upstream inputs and notices

The preparation tool downloads the exact PyQt6-WebEngine wheel and matching
source distribution from [PyPI](https://pypi.org/project/PyQt6-WebEngine/) and
the matching CPython embeddable archive from
[Python.org](https://www.python.org/downloads/windows/). The pinned URLs and
SHA-256 hashes for MO2 2.5.0 and 2.5.2 are in
`keybind_manager/webview_dependencies.py` in the extracted tool.

The generated local directory retains the two required PyQt WebEngine bindings,
the CPython `python3.dll` ABI forwarder, the original PyQt source distribution,
both vendor license notices, and `manifest.json` recording the exact vendor
sources, hashes and build-source notes. The installed MO2 supplies Qt,
Chromium and the versioned Python runtime. The release distributes the
preparation tool's source and license. Vendor artifacts are downloaded and
prepared on each user's machine.
