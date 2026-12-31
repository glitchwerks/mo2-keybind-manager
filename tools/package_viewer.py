"""Build the optional Magelight mod and a standalone, synthetic browser preview."""

import json
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZIP_DEFLATED, ZipFile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

# Direct script execution requires the repository on sys.path first.
from keybind_manager.browser_viewer import ASSETS, FACES, FONTS, export_html  # noqa: E402
from keybind_manager.scanner import scan  # noqa: E402
from keybind_manager.vfs import DirVfs  # noqa: E402
from keybind_manager.viewer import MANIFEST, payload  # noqa: E402
from tools.package_plugin import build_zip  # noqa: E402

SOURCE = (ROOT / MANIFEST).parent
VERSION = json.loads((ROOT / MANIFEST).read_bytes())["version"]


def build(dist=ROOT / "dist"):
    dist.mkdir(parents=True, exist_ok=True)
    archive = dist / f"keybind-viewer-magelight-{VERSION}.zip"
    prefix = SOURCE.relative_to(ROOT).as_posix()
    with ZipFile(archive, "w", ZIP_DEFLATED) as out:
        out.write(SOURCE / "manifest.json", f"{prefix}/manifest.json")
        for name in ["index.html", "viewer.js", "viewer.css"]:
            out.write(ASSETS / name, f"{prefix}/{name}")
        for name in (*FACES, "OFL-Cinzel.txt", "OFL-BarlowSemiCondensed.txt"):
            out.write(FONTS / name, f"{prefix}/fonts/{name}")
        out.write(ROOT / "LICENSE", f"{prefix}/LICENSE")

    # The browser demo never enters the game package or queries a live profile.
    demo = payload(scan(DirVfs(ROOT / "tests/fixtures/golden")), "Preview · sample profile")
    preview = dist / "keybind-viewer-preview.html"
    export_html(preview, demo, preview=True)
    return archive, preview


def build_exporter(dist=ROOT / "dist"):
    """Identify the matching viewer build without overwriting the regular plugin zip."""
    dist.mkdir(parents=True, exist_ok=True)
    target = dist / f"keybind-manager-exporter-{VERSION}.zip"
    with TemporaryDirectory(dir=dist) as temp:
        archive = Path(build_zip(temp))
        with ZipFile(archive, "a") as out:
            out.writestr("keybind_manager/BUILD", f"magelight-{VERSION}\n")
        archive.replace(target)
    return target


if __name__ == "__main__":
    print(build_exporter())
    for artifact in build():
        print(artifact)
