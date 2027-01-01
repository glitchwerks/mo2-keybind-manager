"""Build the optional Magelight mod and a standalone, synthetic browser preview."""

import json
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZIP_DEFLATED, ZipFile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

# Direct script execution requires the repository on sys.path first.
from keybind_manager.browser_viewer import ASSETS, FACES, FONTS, SHARED_ASSETS, render_html  # noqa: E402
from keybind_manager.projection import payload  # noqa: E402
from keybind_manager.scanner import scan  # noqa: E402
from keybind_manager.vfs import DirVfs  # noqa: E402
from keybind_manager.viewer import MANIFEST  # noqa: E402
from tools.package_plugin import build_zip  # noqa: E402

SOURCE = (ROOT / MANIFEST).parent
VERSION = json.loads((ROOT / MANIFEST).read_bytes())["version"]
GAME_ASSETS = (*SHARED_ASSETS, "legacy-snapshot.js", "magelight-adapter.js")


def game_entry() -> str:
    """Use the canonical shared document, with only the local game bootstrap added."""
    html = (ASSETS / "unified.html").read_text(encoding="utf-8")
    anchor = '<script src="unified.js"></script>'
    if html.count(anchor) != 1:
        raise ValueError("Unexpected canonical shared viewer document")
    return html.replace(
        anchor,
        anchor + '\n<script src="legacy-snapshot.js"></script>\n'
        '<script src="magelight-adapter.js"></script>',
        1,
    )


def build(dist=ROOT / "dist"):
    dist.mkdir(parents=True, exist_ok=True)
    archive = dist / f"keybind-viewer-magelight-{VERSION}.zip"
    prefix = SOURCE.relative_to(ROOT).as_posix()
    with ZipFile(archive, "w", ZIP_DEFLATED) as out:
        out.write(SOURCE / "manifest.json", f"{prefix}/manifest.json")
        out.writestr(f"{prefix}/index.html", game_entry())
        for name in GAME_ASSETS:
            out.write(ASSETS / name, f"{prefix}/{name}")
        for name in (*FACES, "OFL-Cinzel.txt", "OFL-BarlowSemiCondensed.txt"):
            out.write(FONTS / name, f"{prefix}/fonts/{name}")
        out.write(ROOT / "LICENSE", f"{prefix}/LICENSE")

    # The browser demo never enters the game package or queries a live profile.
    demo = payload(scan(DirVfs(ROOT / "tests/fixtures/golden")), "Preview · sample profile", 1)
    preview = dist / "keybind-viewer-preview.html"
    preview.write_text(render_html(demo), encoding="utf-8")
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
