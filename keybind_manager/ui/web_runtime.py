"""Initialize a locally provisioned, matched MO2 WebEngine runtime.

The support bundle supplies only the pinned ABI bindings and CPython forwarder.
The renderer itself is the installed MO2 runtime, verified and cached locally.
"""

from __future__ import annotations

import importlib
import json
import os
import sys
from contextlib import ExitStack
from dataclasses import dataclass
from functools import cached_property
from pathlib import Path
from types import ModuleType

from ..webview_dependencies import (
    RENDERER_DLLS,
    RENDERER_RESOURCES,
    VARIANTS,
    RuntimeVariant,
    renderer_resource_sources,
)
from ..webview_renderer_cache import RendererCacheError, _sha256, prepare_renderer_cache


class RuntimeUnavailable(RuntimeError):
    """The embedded renderer cannot be used with this local configuration."""


@dataclass(frozen=True)
class Runtime:
    """Matched embedded Qt modules and the verified local runtime directories."""

    install: Path
    renderer: Path
    bindings: Path

    @cached_property
    def modules(self) -> tuple[ModuleType, ModuleType]:
        """Import the PyQt bindings once the MO2 UI/OpenGL context is ready."""
        try:
            return _import_bindings(self.install, self.bindings)
        except (ImportError, OSError, ValueError) as exc:
            raise RuntimeUnavailable(f"Local WebEngine bindings unavailable: {exc}") from exc

    @property
    def core(self) -> ModuleType:
        return self.modules[0]

    @property
    def widgets(self) -> ModuleType:
        return self.modules[1]


def _installed_runtime() -> dict[str, str]:
    from PyQt6 import QtCore

    return {
        "python": ".".join(str(part) for part in sys.version_info[:3]),
        "qt": QtCore.qVersion(),
        "pyqt": QtCore.PYQT_VERSION_STR,
    }


def _variant(support: Path, version: dict[str, str]) -> RuntimeVariant:
    """Select a code-pinned variant, never a version claimed by the support bundle alone."""
    manifest_path = support / "manifest.json"
    _sha256(manifest_path)  # Reject aliases, links and non-regular files.
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    if not isinstance(manifest, dict) or not isinstance(manifest.get("mo2_version"), str):
        raise RuntimeUnavailable("Invalid WebEngine support manifest")
    variant = VARIANTS.get(manifest.get("mo2_version"))
    if (
        variant is None
        or manifest.get("runtime") != variant.runtime
        or version != variant.runtime
        or manifest.get("bindings") != variant.bindings
        or manifest.get("forwarder_sha256") != variant.forwarder_sha256
    ):
        raise RuntimeUnavailable("WebEngine support does not match the embedded Python/Qt runtime")
    return variant


def _binding_sources(support: Path, variant: RuntimeVariant) -> dict[str, Path]:
    sources = {name: support / "PyQt6" / name for name in variant.bindings}
    sources["python3.dll"] = support / "python3.dll"
    hashes = {**variant.bindings, "python3.dll": variant.forwarder_sha256}
    for name, source in sources.items():
        if _sha256(source) != hashes[name]:
            raise RuntimeUnavailable(
                f"WebEngine support file does not match its pinned hash: {name}"
            )
    return sources


def _renderer_sources(install: Path, variant: RuntimeVariant) -> dict[str, Path]:
    resource_names = RENDERER_RESOURCES if variant.has_v8_snapshot else RENDERER_RESOURCES[:-1]
    return {
        "QtWebEngineProcess.exe": install / "QtWebEngineProcess.exe",
        **{name: install / "dlls" / name for name in RENDERER_DLLS},
        **renderer_resource_sources(install, resource_names),
    }


def _renderer_environment(renderer: Path) -> dict[str, str]:
    return {
        "QTWEBENGINEPROCESS_PATH": str(renderer / "QtWebEngineProcess.exe"),
        "QTWEBENGINE_RESOURCES_PATH": str(renderer / "resources"),
        "QTWEBENGINE_LOCALES_PATH": str(renderer / "translations/qtwebengine_locales"),
    }


def _import_bindings(install: Path, bindings: Path) -> tuple[ModuleType, ModuleType]:
    import PyQt6
    from PyQt6 import QtCore, QtGui

    if QtCore.QT_VERSION_STR != QtCore.qVersion():
        raise RuntimeUnavailable("MO2 Python Qt compile/runtime versions differ")
    if (
        not QtCore.QCoreApplication.testAttribute(
            QtCore.Qt.ApplicationAttribute.AA_ShareOpenGLContexts
        )
        or QtGui.QOpenGLContext.globalShareContext() is None
    ):
        raise RuntimeUnavailable("MO2 shared OpenGL context is unavailable")
    native = install / "dlls"
    embedded = install / "plugins" / "plugin_python" / "dlls"
    python_dll = f"python{sys.version_info.major}{sys.version_info.minor}.dll"
    if not (embedded / python_dll).is_file():
        raise RuntimeUnavailable("MO2 embedded Python runtime is missing")

    old_path = PyQt6.__path__
    PyQt6.__path__ = [str(bindings), *old_path]
    try:
        with ExitStack() as stack:
            for path in (native, embedded, bindings):
                stack.enter_context(os.add_dll_directory(str(path)))
            core = importlib.import_module("PyQt6.QtWebEngineCore")
            widgets = importlib.import_module("PyQt6.QtWebEngineWidgets")
    finally:
        PyQt6.__path__ = old_path
    if (
        Path(core.__file__).resolve() != bindings / "QtWebEngineCore.pyd"
        or Path(widgets.__file__).resolve() != bindings / "QtWebEngineWidgets.pyd"
    ):
        raise RuntimeUnavailable("WebEngine was loaded from a different support directory")
    return core, widgets


def initialize(support: Path | str, cache_root: Path | str | None = None) -> Runtime:
    """Validate provisioned bindings and configure native renderer paths at plugin init.

    No network or installation mutation is performed. Failures are recoverable by
    leaving the legacy Qt route available. Do not initialize an unknown Qt version.
    """
    from PyQt6.QtCore import QCoreApplication

    if sys.platform != "win32":
        raise RuntimeUnavailable("The local MO2 embedded WebEngine runtime requires Windows")
    support_path = Path(support)
    if not support_path.is_absolute():
        raise RuntimeUnavailable("Set an absolute local WebEngine support path")
    if cache_root is not None and not Path(cache_root).is_absolute():
        raise RuntimeUnavailable("Set an absolute local WebEngine renderer cache path")
    cache = Path(cache_root) if cache_root is not None else support_path / "cache"
    install = Path(QCoreApplication.applicationFilePath()).resolve().parent
    if any(path.resolve().is_relative_to(install) for path in (support_path, cache)):
        raise RuntimeUnavailable(
            "Keep the WebEngine support and cache outside the MO2 installation"
        )
    if os.environ.get("QTWEBENGINE_DISABLE_SANDBOX") or os.environ.get(
        "QTWEBENGINE_REMOTE_DEBUGGING"
    ):
        raise RuntimeUnavailable("WebEngine sandboxing or debugging configuration is unsupported")
    # MO2's own software-rendering mode sets these two flags before plugin
    # initialization. Preserve them while rejecting unqualified renderer flags.
    flags = set(os.environ.get("QTWEBENGINE_CHROMIUM_FLAGS", "").split())
    if flags - {"--disable-gpu", "--disable-gpu-compositing"}:
        raise RuntimeUnavailable("Remove custom Chromium flags before using the embedded viewer")

    try:
        variant = _variant(support_path, _installed_runtime())
        bindings, hashes, _ = prepare_renderer_cache(
            cache / "bindings", _binding_sources(support_path, variant)
        )
        if hashes != {**variant.bindings, "python3.dll": variant.forwarder_sha256}:
            raise RuntimeUnavailable("WebEngine support changed during cache preparation")
        renderer, _, _ = prepare_renderer_cache(cache, _renderer_sources(install, variant))
        environment = _renderer_environment(renderer)
        for name, value in environment.items():
            if name in os.environ and os.environ[name] != value:
                raise RuntimeUnavailable("Another Qt WebEngine renderer path is already configured")
        os.environ.update(environment)
        return Runtime(install, renderer, bindings)
    except (OSError, ImportError, ValueError, RendererCacheError) as exc:
        raise RuntimeUnavailable(f"Local WebEngine runtime unavailable: {exc}") from exc
