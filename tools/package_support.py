"""Package the source-only local WebEngine support preparation tool."""

from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

from tools.package_plugin import plugin_version

ROOT = Path(__file__).resolve().parents[1]
FILES = {
    "README.md": "docs/webview-support-setup.md",
    "LICENSE": "LICENSE",
    "keybind_manager/__init__.py": "keybind_manager/__init__.py",
    "keybind_manager/webview_dependencies.py": "keybind_manager/webview_dependencies.py",
    "tools/webview_dependencies.py": "tools/webview_dependencies.py",
}


def build(dist: Path = ROOT / "dist") -> Path:
    """Write a deterministic archive containing only the preparation source and guide."""
    dist.mkdir(parents=True, exist_ok=True)
    archive = dist / f"keybind-manager-support-{plugin_version()}.zip"
    with ZipFile(archive, "x") as package:
        for name, source in sorted(FILES.items()):
            info = ZipInfo(name)
            info.create_system = 3
            info.external_attr = 0o100644 << 16
            package.writestr(info, (ROOT / source).read_bytes(), compress_type=ZIP_DEFLATED)
    return archive


if __name__ == "__main__":
    print(f"Built {build()}")
