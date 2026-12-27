"""Package the Keybind Manager MO2 plugin.

Builds dist/keybind-manager-<version>.zip containing the keybind_manager/
folder, ready to unzip into MO2's plugins/, with the GPL text as
keybind_manager/LICENSE. Tests and fixtures live outside the package, so only
caches need excluding.
"""

import os
import re
import zipfile

TOOLS_DIR = os.path.dirname(os.path.abspath(__file__))
REPO_ROOT = os.path.dirname(TOOLS_DIR)
PLUGIN_DIR = os.path.join(REPO_ROOT, "keybind_manager")
DEFAULT_DIST_DIR = os.path.join(REPO_ROOT, "dist")


def plugin_version():
    """Read a.b.c from the VersionInfo(...) call in plugin_tools.py."""
    with open(os.path.join(PLUGIN_DIR, "plugin_tools.py"), encoding="utf-8") as f:
        match = re.search(r"VersionInfo\((\d+),\s*(\d+),\s*(\d+)", f.read())
    if not match:
        raise RuntimeError("No VersionInfo(a, b, c) found in plugin_tools.py")
    return ".".join(match.groups())


def build_zip(dist_dir=DEFAULT_DIST_DIR):
    """Zip the plugin folder, skipping caches."""
    os.makedirs(dist_dir, exist_ok=True)
    zip_path = os.path.join(dist_dir, f"keybind-manager-{plugin_version()}.zip")
    with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as zf:
        for root, dirs, files in os.walk(PLUGIN_DIR):
            dirs[:] = sorted(d for d in dirs if d != "__pycache__")
            for fn in sorted(files):
                if fn.endswith((".pyc", ".pyo")):
                    continue
                full = os.path.join(root, fn)
                rel = os.path.relpath(full, REPO_ROOT)
                zf.write(full, rel.replace(os.sep, "/"))
        zf.write(os.path.join(REPO_ROOT, "LICENSE"), "keybind_manager/LICENSE")
    return zip_path


def main():
    print(f"Built {build_zip()}")


if __name__ == "__main__":
    main()
