"""Run the opt-in embedded WebEngine qualification in an installed MO2."""

import argparse
import hashlib
import json
import math
import os
import shutil
import subprocess
import tempfile
import uuid
from collections.abc import Iterable, Iterator, Mapping
from contextlib import contextmanager
from pathlib import Path
from typing import Any

from tools import kbm_webview_probe as helper
from tools.live_mo2 import (
    ConfigurationError,
    EvidenceError,
    WorkflowError,
    _idle,
    _ini_path,
    _profile_line,
    _restore_profile,
    _session_lock,
)
from tools.webview_dependencies import VARIANTS
from tools.webview_renderer_cache import prepare_renderer_cache

ROOT = Path(__file__).resolve().parents[1]
BINDING_HASHES = VARIANTS["2.5.2"].bindings
FORWARDER_SHA256 = VARIANTS["2.5.2"].forwarder_sha256
# Native Qt dependency closure of the installed MO2 2.5.2 WebEngine executable.
RENDERER_DLLS = (
    "Qt6WebEngineCore.dll",
    "Qt6Core.dll",
    "Qt6Quick.dll",
    "Qt6Gui.dll",
    "Qt6WebChannel.dll",
    "Qt6Qml.dll",
    "Qt6Network.dll",
    "Qt6Positioning.dll",
    "Qt6QmlModels.dll",
    "Qt6OpenGL.dll",
)
RENDERER_RESOURCES = (
    "icudtl.dat",
    "qtwebengine_resources.pak",
    "qtwebengine_devtools_resources.pak",
    "qtwebengine_resources_100p.pak",
    "qtwebengine_resources_200p.pak",
    "v8_context_snapshot.bin",
)
ADAPTER = """"use strict";
const snapshotChannel = new Promise((resolve, reject) => {
  if (typeof QWebChannel === "undefined" || !window.qt?.webChannelTransport) {
    reject(new Error("MO2 snapshot channel unavailable"));
    return;
  }
  new QWebChannel(qt.webChannelTransport, channel => resolve(channel.objects.snapshot));
});
window.magelight = {files: {async read(path) {
  const snapshot = await snapshotChannel;
  return new Promise((resolve, reject) => {
    snapshot.readSnapshot(path, text => {
      if (text) resolve(text);
      else reject(Object.assign(new Error("Path denied"), {code: "denied"}));
    });
  });
}}};
"""
CSP = (
    '<meta http-equiv="Content-Security-Policy" content="default-src \'none\'; '
    "script-src 'self' file: qrc:; style-src 'self' file:; font-src 'self' file:; "
    "img-src 'self' file:; connect-src 'none'; frame-src 'none'; "
    "object-src 'none'; base-uri 'none'; form-action 'none'\">"
)


def sha256(path: Path) -> str:
    """Hash a staged file for identity verification."""
    return hashlib.sha256(path.read_bytes()).hexdigest()


def stage_bindings(source: Path, dest: Path, hashes: Mapping[str, str] | None = None) -> None:
    """Copy only the audited ABI3 extensions from the pinned Windows wheel."""
    hashes = BINDING_HASHES if hashes is None else hashes
    for name, expected in hashes.items():
        path = source / name
        if not path.is_file() or path.is_symlink() or sha256(path) != expected:
            raise ConfigurationError(f"Missing or mismatched binding extension: {name}")
    for name in hashes:
        path = dest / name
        with path.open("xb") as output:
            output.write((source / name).read_bytes())
        if sha256(path) != hashes[name]:
            raise ConfigurationError(f"Staged extension mismatch: {name}")


def stage_forwarder(source: Path, dest: Path, digest: str | None = None) -> None:
    """Copy only the pinned CPython stable-ABI forwarding DLL."""
    digest = FORWARDER_SHA256 if digest is None else digest
    if not source.is_file() or source.is_symlink() or sha256(source) != digest:
        raise ConfigurationError("Missing or mismatched CPython stable-ABI forwarder")
    with (dest / helper.FORWARDER).open("xb") as output:
        output.write(source.read_bytes())
    if sha256(dest / helper.FORWARDER) != digest:
        raise ConfigurationError("Staged stable-ABI forwarder mismatch")


def stage_renderer(install: Path, dest: Path) -> dict[str, str]:
    """Test an isolated renderer with its original native DLLs beside the executable."""
    sources = [install / "QtWebEngineProcess.exe"]
    sources.extend(install / "dlls" / name for name in RENDERER_DLLS)
    hashes = {}
    for path in sources:
        if not path.is_file() or path.is_symlink():
            raise ConfigurationError(f"Missing installed renderer dependency: {path.name}")
        digest = sha256(path)
        target = dest / path.name
        shutil.copy2(path, target)
        if digest != sha256(target):
            raise ConfigurationError(f"Staged renderer dependency mismatch: {path.name}")
        hashes[path.name] = digest
    return hashes


def renderer_resource_sources(install: Path, resource_names: Iterable[str]) -> dict[str, Path]:
    """Map native resource files to their paths relative to the renderer."""
    locale = Path("translations/qtwebengine_locales")
    files = [Path("resources") / name for name in resource_names]
    locales = sorted((install / locale).glob("*.pak"))
    if not locales:
        raise ConfigurationError("Installed renderer locale packs missing")
    files.extend(locale / path.name for path in locales)
    return {relative.as_posix(): install / relative for relative in files}


def stage_renderer_resources(
    install: Path, dest: Path, resource_names: Iterable[str] = RENDERER_RESOURCES
) -> dict[str, str]:
    """Co-locate the matching host's resources and locale packs with the renderer."""
    hashes = {}
    for relative, source in renderer_resource_sources(install, resource_names).items():
        target = dest / relative
        if not source.is_file() or source.is_symlink():
            raise ConfigurationError(f"Missing installed renderer resource: {relative}")
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source, target)
        hashes[relative] = sha256(source)
        if sha256(target) != hashes[relative]:
            raise ConfigurationError(f"Staged renderer resource mismatch: {relative}")
    return hashes


def prepare_page(assets: Path, dest: Path) -> tuple[str, ...]:
    """Stage unmodified canonical scripts, stylesheet and fonts; adapt HTML only."""
    for name in ("viewer.js", "viewer.css"):
        shutil.copyfile(assets / "viewer" / name, dest / name)
    (dest / "fonts").mkdir()
    for name in helper.PAGE_FILES:
        if name.startswith("fonts/"):
            shutil.copyfile(assets / name, dest / name)
    html = (assets / "viewer/index.html").read_text(encoding="utf-8")
    anchor = '<script src="viewer.js"></script>'
    if html.count(anchor) != 1 or html.count("<head>") != 1:
        raise ConfigurationError("Unexpected canonical viewer HTML")
    html = html.replace("<head>", "<head>\n  " + CSP, 1)
    html = html.replace(
        anchor,
        '<script src="qrc:///qtwebchannel/qwebchannel.js"></script>\n'
        '<script src="adapter.js"></script>\n' + anchor,
    )
    (dest / "index.html").write_text(html, encoding="utf-8")
    (dest / "adapter.js").write_text(ADAPTER, encoding="utf-8")
    return helper.PAGE_FILES


def synthetic_payload() -> dict[str, Any]:
    """Scan the committed fixture with the production scanner and exporter."""
    from keybind_manager.scanner import scan
    from keybind_manager.vfs import DirVfs
    from keybind_manager.viewer import payload

    return payload(scan(DirVfs(str(ROOT / "tests/fixtures/golden"))), "Synthetic profile")


def validate_result(report: object, run_id: str) -> None:
    """Require a successful run from this invocation with every expected check."""
    if not isinstance(report, dict) or report.get("run_id") != run_id:
        raise EvidenceError("Unexpected probe identity")
    checks = report.get("checks")
    if (
        report.get("passed") is not True
        or report.get("blockers") != []
        or report.get("page_loads") != [True, True]
        or report.get("renderer_terminations") != []
        or report.get("failed_view_cleanup_deferred")
        or not isinstance(checks, dict)
        or any(checks.get(check) is not True for check in helper.REQUIRED_CHECKS)
    ):
        raise EvidenceError("WebView proof incomplete; inspect local report")


def idle() -> None:
    """Decline a probe while MO2 or Skyrim already owns a session."""
    _idle()
    result = subprocess.run(
        ["tasklist.exe", "/FI", "IMAGENAME eq SkyrimSE.exe", "/FO", "CSV", "/NH"],
        capture_output=True,
        text=True,
        check=True,
    )
    if '"skyrimse.exe"' in result.stdout.casefold():
        raise ConfigurationError("Skyrim is already running; try again when idle")


def preferences(ini: Path) -> list[bytes]:
    """Read only the Keybind Manager's persisted settings entries."""
    return sorted(
        line for line in ini.read_bytes().splitlines() if line.startswith(b"Keybind%20Manager\\")
    )


def mo2_command(exe: Path, instance: str, profile: str) -> list[str]:
    """Omit the named-instance option for a portable installation."""
    command = [str(exe)]
    if instance:
        command.extend(("--instance", instance))
    command.extend(("--profile", profile))
    return command


@contextmanager
def probe_folder(scratch: Path, report: dict[str, Any]) -> Iterator[Path]:
    """Remove only the owned probe folder, retaining resources if MO2 is active."""
    scratch = scratch.resolve()
    folder = Path(tempfile.mkdtemp(prefix="webview-probe-", dir=scratch))
    try:
        yield folder
    finally:
        try:
            idle()
            if folder.resolve().parent != scratch or folder.is_symlink():
                raise WorkflowError("Probe directory changed during the run")
            shutil.rmtree(folder)
        except (Exception, KeyboardInterrupt):
            report["retained_probe_folder"] = str(folder)
            raise


def execute(args: argparse.Namespace, report: dict[str, Any]) -> None:
    """Validate the target, stage the helper and launch one owned MO2 process."""
    install = args.mo2_dir.resolve(strict=True)
    instance = args.instance_dir.resolve(strict=True)
    exe = install / "ModOrganizer.exe"
    package = install / "plugins/keybind_manager"
    helper_path = package.parent / "kbm_webview_probe.py"
    if not exe.is_file() or not (package / "plugin_tools.py").is_file():
        raise ConfigurationError("Expected valid MO2 installation with Keybind Manager")
    if not instance.is_dir() or not args.profile or Path(args.profile).name != args.profile:
        raise ConfigurationError("Expected explicit profile and instance")
    if not (instance / "profiles" / args.profile).is_dir():
        raise ConfigurationError("Expected profile directory is missing")
    if helper_path.exists() or helper_path.is_symlink() or package.resolve() != package:
        raise ConfigurationError("Existing helper or linked plugin target")
    if not math.isfinite(args.timeout) or args.timeout <= 0:
        raise ConfigurationError("Timeout must be positive")
    ini = _ini_path(install, args.instance)
    installed_file = package / "plugin_tools.py"
    expected_file = ROOT / "keybind_manager/plugin_tools.py"
    if installed_file.read_text(encoding="utf-8") != expected_file.read_text(encoding="utf-8"):
        raise ConfigurationError("Installed production plugin differs from the reviewed source")
    from keybind_manager.build_info import read_build
    from tools.package_plugin import plugin_version

    target = {
        "install": str(install),
        "instance": str(instance),
        "profile": args.profile,
        "version": plugin_version() + ".0",
        "build": args.expected_build,
    }
    if read_build(str(package)) != args.expected_build:
        raise ConfigurationError("Unexpected installed build")
    report["target"] = target
    variant = VARIANTS[args.mo2_version]
    report["mo2_version"] = args.mo2_version
    report["binding_sha256"] = variant.bindings
    report["forwarder_sha256"] = variant.forwarder_sha256

    idle()
    original = _profile_line(ini)
    original_preferences = preferences(ini)
    content = Path(helper.__file__).read_bytes()
    scratch = ROOT / ".tmp"
    scratch.mkdir(exist_ok=True)
    with probe_folder(scratch, report) as folder:
        (folder / "bindings").mkdir()
        stage_bindings(
            args.bindings_dir.resolve(strict=True), folder / "bindings", variant.bindings
        )
        stage_forwarder(args.python_forwarder, folder / "bindings", variant.forwarder_sha256)
        (folder / "page").mkdir()
        prepare_page(ROOT / "keybind_manager/assets", folder / "page")
        data = (
            json.loads(args.snapshot.read_text(encoding="utf-8"))
            if args.snapshot
            else synthetic_payload()
        )
        (folder / "snapshot.json").write_text(json.dumps(data), encoding="utf-8")
        request_path = folder / "request.json"
        result_path = folder / "result.json"
        request = {
            "run_id": report["run_id"],
            "target": target,
            "report": str(result_path),
            "live_scan": args.live_scan,
            "runtime": variant.runtime,
            "screenshot": None
            if args.live_scan or args.snapshot
            else str(args.report.with_suffix(".png").resolve()),
        }
        env = os.environ.copy()
        for variable in (
            "QT_QPA_PLATFORM",
            "QTWEBENGINE_DISABLE_SANDBOX",
            "QTWEBENGINE_CHROMIUM_FLAGS",
            "QTWEBENGINE_REMOTE_DEBUGGING",
        ):
            env.pop(variable, None)
        env["PYTHONDONTWRITEBYTECODE"] = "1"
        env[helper.REQUEST_ENV] = str(request_path)
        env["PATH"] = os.pathsep.join((str(install / "dlls"), env.get("PATH", "")))
        renderer = install
        resources = install
        names = RENDERER_RESOURCES if variant.has_v8_snapshot else RENDERER_RESOURCES[:-1]
        if args.renderer_cache:
            cache_root = args.renderer_cache.absolute()
            resolved_cache = cache_root.resolve()
            if resolved_cache.is_relative_to(install) or resolved_cache.is_relative_to(instance):
                raise ConfigurationError(
                    "Renderer cache must be outside the installed MO2 and instance"
                )
            sources = {"QtWebEngineProcess.exe": install / "QtWebEngineProcess.exe"}
            sources.update({name: install / "dlls" / name for name in RENDERER_DLLS})
            sources.update(renderer_resource_sources(install, names))
            renderer, hashes, reused = prepare_renderer_cache(cache_root, sources)
            report["renderer_cache"] = str(renderer)
            report["renderer_cache_reused"] = reused
            report["renderer_sha256"] = {
                key: value for key, value in hashes.items() if "/" not in key
            }
            report["renderer_resources_sha256"] = {
                key: value for key, value in hashes.items() if "/" in key
            }
            resources = renderer
        elif args.stage_renderer:
            renderer = folder / "renderer"
            renderer.mkdir()
            report["renderer_sha256"] = stage_renderer(install, renderer)
        if args.stage_renderer_resources and not args.renderer_cache:
            if not args.stage_renderer:
                raise ConfigurationError("Resource staging requires --stage-renderer")
            report["renderer_resources_sha256"] = stage_renderer_resources(install, renderer, names)
            resources = renderer
        renderer_environment = {
            "QTWEBENGINEPROCESS_PATH": str(renderer / "QtWebEngineProcess.exe"),
            "QTWEBENGINE_RESOURCES_PATH": str(resources / "resources"),
            "QTWEBENGINE_LOCALES_PATH": str(resources / "translations/qtwebengine_locales"),
        }
        if args.configure_in_plugin:
            for name in renderer_environment:
                env.pop(name, None)
            request["renderer_environment"] = renderer_environment
        else:
            env.update(renderer_environment)
        report["configure_in_plugin"] = args.configure_in_plugin
        request_path.write_text(json.dumps(request), encoding="utf-8")
        env["QT_FORCE_STDERR_LOGGING"] = "1"
        env["QTWEBENGINE_CHROMIUM_FLAGS"] = "--enable-logging=stderr"
        env["QT_LOGGING_RULES"] = "qt.webenginecontext.debug=true"
        idle()
        owned_helper = None
        try:
            with helper_path.open("xb") as output:
                owned_helper = os.fstat(output.fileno())
                output.write(content)
        except (Exception, KeyboardInterrupt):
            # An exclusive-open failure does not grant ownership of the target.
            if owned_helper is not None:
                try:
                    if os.path.samestat(owned_helper, helper_path.lstat()):
                        helper_path.unlink()
                        report["helper_removed"] = True
                    else:
                        report["helper_cleanup_error"] = (
                            "Unexpected helper file; cleanup needs inspection"
                        )
                except FileNotFoundError:
                    pass
                except OSError as cleanup_error:
                    report["helper_cleanup_error"] = str(cleanup_error)
            raise
        try:
            log_path = folder / "process.log"
            with log_path.open("xb") as log:
                process = subprocess.Popen(
                    mo2_command(exe, args.instance, args.profile),
                    cwd=install,
                    env=env,
                    stdout=log,
                    stderr=subprocess.STDOUT,
                )
                report["pid"] = process.pid
                try:
                    process.wait(timeout=args.timeout)
                except (subprocess.TimeoutExpired, KeyboardInterrupt) as exc:
                    subprocess.run(
                        ["taskkill.exe", "/PID", str(process.pid)], capture_output=True, timeout=15
                    )
                    process.wait(timeout=30)
                    raise WorkflowError("Owned MO2 probe did not finish") from exc
            report["process_log_tail"] = log_path.read_bytes()[-12000:].decode(
                "utf-8", errors="replace"
            )
            report["exit_code"] = process.returncode
            if result_path.is_file():
                report["probe"] = json.loads(result_path.read_text(encoding="utf-8"))
            elif (folder / "checkpoint.json").is_file():
                report["checkpoint"] = json.loads(
                    (folder / "checkpoint.json").read_text(encoding="utf-8")
                )
            if process.returncode:
                raise WorkflowError(f"MO2 exited with code {process.returncode}")
            if not result_path.is_file():
                raise EvidenceError("MO2 exited without a probe report")
            validate_result(report.get("probe"), report["run_id"])
        finally:
            idle()
            try:
                if (
                    helper_path.is_file()
                    and os.path.samestat(owned_helper, helper_path.lstat())
                    and helper_path.read_bytes() == content
                ):
                    helper_path.unlink()
                    report["helper_removed"] = True
                else:
                    raise WorkflowError("Unexpected helper bytes; cleanup needs inspection")
            finally:
                _restore_profile(ini, original)
                report["profile_restored"] = _profile_line(ini) == original
                report["settings_unchanged"] = preferences(ini) == original_preferences
                if not report["settings_unchanged"]:
                    raise WorkflowError("Keybind Manager settings changed during probe")


def main() -> int:
    """Provide the local unattended command without adding deployment dependencies."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--mo2-dir", required=True, type=Path)
    parser.add_argument("--instance-dir", required=True, type=Path)
    parser.add_argument("--instance", default="", help="MO2 instance name; empty for portable")
    parser.add_argument("--profile", required=True)
    parser.add_argument("--bindings-dir", required=True, type=Path)
    parser.add_argument("--python-forwarder", required=True, type=Path)
    parser.add_argument("--report", required=True, type=Path)
    parser.add_argument("--expected-build", default=None, help="Build stamp; omitted for a release")
    parser.add_argument("--timeout", type=float, default=600)
    parser.add_argument("--mo2-version", choices=VARIANTS, default="2.5.2")
    snapshots = parser.add_mutually_exclusive_group()
    snapshots.add_argument("--live-scan", action="store_true")
    snapshots.add_argument(
        "--snapshot",
        type=Path,
        help="Read an exported viewer snapshot rather than the synthetic fixture",
    )
    parser.add_argument("--stage-renderer", action="store_true")
    parser.add_argument("--stage-renderer-resources", action="store_true")
    parser.add_argument(
        "--renderer-cache", type=Path, help="Reuse a verified local native renderer layout"
    )
    parser.add_argument(
        "--configure-in-plugin",
        action="store_true",
        help="Set renderer paths in the temporary plugin's init callback",
    )
    args = parser.parse_args()
    if args.report.exists() or args.report.with_suffix(".png").exists():
        parser.error("Report and screenshot destinations must not exist")
    if not args.report.parent.is_dir():
        parser.error("Report directory must exist")
    report = {"run_id": uuid.uuid4().hex, "passed": False, "blockers": []}
    try:
        with _session_lock():
            execute(args, report)
        report["passed"] = True
    except (Exception, KeyboardInterrupt) as exc:
        report["blockers"].append(str(exc) or type(exc).__name__)
    with args.report.open("x", encoding="utf-8") as output:
        json.dump(report, output, indent=2, ensure_ascii=False)
    print(f"{'PASS' if report['passed'] else 'FAIL'}: {args.report}")
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
