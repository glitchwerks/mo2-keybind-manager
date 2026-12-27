"""Build the optional Magelight mod and a standalone, synthetic browser preview."""

import base64
import json
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZIP_DEFLATED, ZipFile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

# Direct script execution requires the repository on sys.path first.
from keybind_manager.scanner import scan  # noqa: E402
from keybind_manager.vfs import DirVfs  # noqa: E402
from keybind_manager.viewer import MANIFEST, payload  # noqa: E402
from tools.package_plugin import build_zip  # noqa: E402

SOURCE = (ROOT / MANIFEST).parent
VERSION = json.loads((ROOT / MANIFEST).read_bytes())["version"]
FONTS = ROOT / "keybind_manager/assets/fonts"
FACES = ["Cinzel-Medium.ttf", "BarlowSemiCondensed-Medium.ttf"]


def build(dist=ROOT / "dist"):
    dist.mkdir(parents=True, exist_ok=True)
    archive = dist / f"keybind-viewer-magelight-{VERSION}.zip"
    prefix = SOURCE.relative_to(ROOT).as_posix()
    with ZipFile(archive, "w", ZIP_DEFLATED) as out:
        for name in ["manifest.json", "index.html", "viewer.js", "viewer.css"]:
            out.write(SOURCE / name, f"{prefix}/{name}")
        for name in FACES + ["OFL-Cinzel.txt", "OFL-BarlowSemiCondensed.txt"]:
            out.write(FONTS / name, f"{prefix}/fonts/{name}")
        out.write(ROOT / "LICENSE", f"{prefix}/LICENSE")

    # The browser demo never enters the game package or queries a live profile.
    demo = payload(scan(DirVfs(ROOT / "tests/fixtures/golden")), "Preview · sample profile")
    encoded = json.dumps(demo, ensure_ascii=True).replace("<", "\\u003c")
    bridge = "window.magelight = {files: {read: async () => JSON.stringify(" + encoded + ")}};"
    css = (SOURCE / "viewer.css").read_text(encoding="utf-8")
    for name in FACES:
        font = base64.b64encode((FONTS / name).read_bytes()).decode()
        css = css.replace(f"fonts/{name}", "data:font/ttf;base64," + font)
    js = (SOURCE / "viewer.js").read_text(encoding="utf-8")
    html = (SOURCE / "index.html").read_text(encoding="utf-8")
    html = html.replace('<link rel="stylesheet" href="viewer.css">', f"<style>{css}</style>")
    html = html.replace("<body>", '<body class="preview">').replace(
        '<div id="exit"><kbd>Esc</kbd> Close</div>', "<div>Browser preview</div>"
    )
    html = html.replace('<script src="viewer.js"></script>', f"<script>{bridge}\n{js}</script>")
    preview = dist / "keybind-viewer-preview.html"
    preview.write_text(html, encoding="utf-8")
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
