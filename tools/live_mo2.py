"""Run the installed MO2 checks end to end from a local Windows command."""

import argparse
import csv
import json
import math
import os
import re
import shutil
import subprocess
import sys
import tempfile
import uuid
from contextlib import contextmanager
from pathlib import Path

from tools import deploy
from tools.kbm_live_checks import REQUEST_ENV
from tools.package_plugin import plugin_version


class WorkflowError(RuntimeError):
    """An actionable failure in the local workflow."""

    exit_code = 1


class ConfigurationError(WorkflowError):
    """The invocation or local setup did not pass validation."""

    exit_code = 2


class EvidenceError(WorkflowError):
    """The required live evidence is absent, invalid or mismatched."""

    exit_code = 3


class LaunchTimeout(WorkflowError):
    """The owned MO2 launch exceeded its allotted time."""

    exit_code = 4


@contextmanager
def _session_lock():
    """Prevent two unattended runners from preparing installations at once."""
    import ctypes
    from ctypes import wintypes

    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    create = kernel.CreateMutexW
    create.argtypes = [ctypes.c_void_p, wintypes.BOOL, wintypes.LPCWSTR]
    create.restype = wintypes.HANDLE
    close = kernel.CloseHandle
    close.argtypes = [wintypes.HANDLE]
    ctypes.set_last_error(0)
    handle = create(None, False, "Local\\KeybindManagerLiveChecks")
    if not handle:
        raise ConfigurationError("Could not establish an exclusive live test run")
    already_exists = ctypes.get_last_error() == 183
    try:
        if already_exists:
            raise ConfigurationError("Another live MO2 test run is already active")
        yield
    finally:
        close(handle)


def _idle() -> None:
    """Reject existing MO2 sessions, including ones using another instance."""
    result = subprocess.run(
        ["tasklist.exe", "/FI", "IMAGENAME eq ModOrganizer.exe", "/FO", "CSV", "/NH"],
        capture_output=True,
        text=True,
        check=True,
    )
    for row in csv.reader(result.stdout.splitlines()):
        if row and row[0].casefold() == "modorganizer.exe":
            raise WorkflowError("MO2 is already running. Try again when idle.")


def _ini_path(install: Path, instance: str) -> Path:
    """Locate the selected portable or named instance's settings file."""
    if not instance:
        return install / "ModOrganizer.ini"
    if Path(instance).name != instance or instance in (".", ".."):
        raise WorkflowError("Expected a named MO2 instance")
    return Path(os.environ["LOCALAPPDATA"]) / "ModOrganizer" / instance / "ModOrganizer.ini"


PROFILE_LINE = re.compile(rb"(?m)^selected_profile=[^\r\n]*")
REQUIRED_CATEGORIES = {"conflicts", "overlaps", "modifier", "unbound", "unpaired"}
EVIDENCE_SCHEMA = 3
UNIFIED_FIELDS = {
    "unified_filters",
    "inspector",
    "unified_layout_widths",
    "scope_rows",
    "scope_global_rows",
}
SOURCE_FIELDS = {
    "rows",
    "by_source",
    "by_set_in",
    "saved_unbound",
    "combined_rows",
    "rescan",
    "chip_removal",
    "status",
}


def _profile_line(ini: Path) -> bytes:
    """Read the original selected-profile entry without rewriting the INI."""
    matches = PROFILE_LINE.findall(ini.read_bytes())
    if len(matches) != 1:
        raise WorkflowError("Expected one selected_profile in ModOrganizer.ini")
    return matches[0]


def _restore_profile(ini: Path, original: bytes) -> None:
    """Restore only the selected-profile entry if MO2 persisted an override."""
    if _profile_line(ini) == original:
        return
    data = PROFILE_LINE.sub(lambda _: original, ini.read_bytes())
    temporary = ini.with_name(ini.name + ".kbm-restore")
    with temporary.open("xb") as output:
        output.write(data)
    try:
        temporary.replace(ini)
    finally:
        temporary.unlink(missing_ok=True)
    if _profile_line(ini) != original:
        raise WorkflowError("Could not restore the original selected profile")


@contextmanager
def _temporary_install(install: Path, build: str, report: dict, helper_source: Path | None = None):
    """Back up the two installation targets and restore them after the run.

    The backup is kept outside the plugin discovery directory. A failed
    cleanup records its location without replacing any failure from the run.
    """
    plugin = install / "plugins" / deploy.PLUGIN_NAME
    helper_source = helper_source or Path(__file__).with_name("kbm_live_checks.py")
    helper = install / "plugins" / helper_source.name
    for name in ("kbm_live_checks.py", "kbm_shared_live.py"):
        other = helper.with_name(name)
        if other != helper and (other.exists() or other.is_symlink()):
            raise ConfigurationError(f"Other live helper is already installed: {name}")
    backup = install / (".kbm-live-backup-" + report["run_id"])
    targets = (plugin, helper)
    if any(p.is_symlink() or p.resolve() != p for p in targets):
        raise ConfigurationError("Refusing linked installation targets")
    if plugin.exists() and not plugin.is_dir():
        raise ConfigurationError("Existing Keybind Manager is not a directory")
    if helper.exists() and not helper.is_file():
        raise ConfigurationError("Existing live helper is not a file")
    try:
        deploy.deploy(str(install), dry_run=True, build_id=build)
    except deploy.DeployError as exc:
        raise ConfigurationError(str(exc)) from exc
    _idle()
    backup.mkdir()
    moved = []
    prepared = []
    try:
        for path in targets:
            if path.exists():
                path.rename(backup / path.name)
                moved.append(path)
            prepared.append(path)
        deploy.deploy(str(install), build_id=build)
        with helper.open("xb") as output:
            output.write(helper_source.read_bytes())
        yield
    finally:
        try:
            _idle()
            if plugin in prepared and plugin.exists():
                if plugin.is_symlink() or plugin.resolve() != plugin:
                    raise WorkflowError("Installation target changed during run")
                shutil.rmtree(plugin)
            if helper in prepared:
                helper.unlink(missing_ok=True)
            for path in moved:
                (backup / path.name).rename(path)
            backup.rmdir()
            report["installation_restored"] = True
        except (Exception, KeyboardInterrupt) as exc:
            report["blockers"].append(
                f"Installation cleanup incomplete: "
                f"{str(exc) or type(exc).__name__}. "
                f"Backup: {backup}"
            )


def _launch(
    exe: Path, instance: str, profile: str, request: dict, folder: Path, timeout: float
) -> dict:
    """Start one owned MO2 process and read its fresh phase report."""
    _idle()
    request_path = folder / (request["phase"] + "-request.json")
    result_path = folder / (request["phase"] + "-result.json")
    request = {**request, "report": str(result_path)}
    request_path.write_text(json.dumps(request), encoding="utf-8")
    env = os.environ.copy()
    env.pop("QT_QPA_PLATFORM", None)
    if request["phase"] == "shared":
        env["PATH"] = str(exe.parent / "dlls") + os.pathsep + env.get("PATH", "")
        for flag in (
            "QTWEBENGINE_CHROMIUM_FLAGS",
            "QTWEBENGINE_DISABLE_SANDBOX",
            "QTWEBENGINE_REMOTE_DEBUGGING",
        ):
            env.pop(flag, None)
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    env[REQUEST_ENV] = str(request_path)
    process = subprocess.Popen(
        [str(exe), "--instance", instance, "--profile", profile], cwd=exe.parent, env=env
    )
    try:
        code = process.wait(timeout=timeout)
    except (subprocess.TimeoutExpired, KeyboardInterrupt) as exc:
        error = LaunchTimeout if isinstance(exc, subprocess.TimeoutExpired) else WorkflowError
        message = (
            f"MO2 did not exit in the {request['phase']} phase"
            if error is LaunchTimeout
            else f"MO2 launch interrupted in {request['phase']}"
        )
        # Ask the owned process to close before resorting to termination.
        try:
            try:
                subprocess.run(
                    ["taskkill.exe", "/PID", str(process.pid)], capture_output=True, timeout=15
                )
                process.wait(timeout=20)
            except (OSError, subprocess.TimeoutExpired):
                process.terminate()
                process.wait(timeout=30)
        except (OSError, subprocess.SubprocessError, KeyboardInterrupt) as cleanup_exc:
            message += (
                f". Could not close owned MO2: {str(cleanup_exc) or type(cleanup_exc).__name__}"
            )
        raise error(message) from exc
    if code:
        raise WorkflowError(f"MO2 exited with code {code} in {request['phase']}")
    if not result_path.is_file():
        raise EvidenceError(f"No report received for {request['phase']}")
    try:
        result = json.loads(result_path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise EvidenceError(f"Cannot read phase report for {request['phase']}: {exc}") from exc
    if (
        not isinstance(result, dict)
        or result.get("run_id") != request["run_id"]
        or result.get("phase") != request["phase"]
    ):
        raise EvidenceError("Unexpected live-check report identity")
    if not isinstance(result.get("blockers"), list):
        raise EvidenceError(f"Missing blocker evidence for {request['phase']}")
    return result


def execute(args: argparse.Namespace, report: dict) -> None:
    """Validate input, run both host phases, and always restore the install."""
    try:
        install = args.mo2_dir.resolve(strict=True)
        base = args.instance_dir.resolve(strict=True)
    except OSError as exc:
        raise ConfigurationError(str(exc)) from exc
    exe = install / "ModOrganizer.exe"
    if not exe.is_file() or not (install / "plugins").is_dir():
        raise ConfigurationError("Expected a valid MO2 installation")
    if not base.is_dir():
        raise ConfigurationError("Expected an existing MO2 instance base directory")
    if not args.profile or args.profile in (".", "..") or Path(args.profile).name != args.profile:
        raise ConfigurationError("Expected an existing profile name")
    profiles = args.profiles_dir or base / "profiles"
    if not (profiles / args.profile).is_dir():
        raise ConfigurationError("Configured profile was not found")
    if args.save is not None and Path(args.save).suffix.casefold() != ".ess":
        raise ConfigurationError("Configured save must have an .ess extension")
    if not math.isfinite(args.timeout) or args.timeout <= 0:
        raise ConfigurationError("Timeout must be positive")
    try:
        ini = _ini_path(install, args.instance)
        _idle()
        original = _profile_line(ini)
    except (OSError, WorkflowError, KeyError, subprocess.SubprocessError) as exc:
        raise ConfigurationError(str(exc)) from exc
    build = deploy.get_build_id(deploy.REPO_ROOT)
    if not build:
        raise ConfigurationError("Cannot identify the candidate git build")
    target = {
        "instance": str(base),
        "profile": args.profile,
        "version": plugin_version() + ".0",
        "build": build,
    }
    report.update(
        target_version=target["version"],
        target_build=build,
        profile=args.profile,
        evidence_schema=EVIDENCE_SCHEMA,
    )
    common = {"run_id": report["run_id"], "target": target}
    with tempfile.TemporaryDirectory(prefix="kbm-live-") as directory:
        folder = Path(directory)
        try:
            with _temporary_install(install, build, report):
                report["run"] = _launch(
                    exe,
                    args.instance,
                    args.profile,
                    {**common, "phase": "run", "save": args.save},
                    folder,
                    args.timeout,
                )
                initial = report["run"].get("initial")
                if not isinstance(initial, dict) or not {"settings", "viewer"} <= initial.keys():
                    raise EvidenceError("Initial settings evidence missing")
                report["verify"] = _launch(
                    exe,
                    args.instance,
                    args.profile,
                    {**common, "phase": "verify", "initial": initial},
                    folder,
                    args.timeout,
                )
                run = report["run"]
                verify = report["verify"]
                # A reported failed or skipped scenario is an unresolved live
                # check. Without a blocker, missing required results are an
                # incomplete evidence record.
                if not run["blockers"] and (
                    not isinstance(run.get("categories"), dict)
                    or set(run["categories"]) != REQUIRED_CATEGORIES
                    or not {"restored", "filtered_rescan", "save"} <= run.keys()
                    or not UNIFIED_FIELDS <= run.keys()
                    or not _source_fields_present(run.get("source_baseline"))
                    or args.save is not None
                    and not _source_fields_present(run.get("source_saved"), saved=True)
                ):
                    raise EvidenceError("Required live-check evidence missing")
                if not verify["blockers"] and "restored_after_restart" not in verify:
                    raise EvidenceError("Restart verification evidence missing")
        finally:
            try:
                _idle()
                _restore_profile(ini, original)
                report["profile_restored"] = True
            except (Exception, KeyboardInterrupt) as exc:
                report["blockers"].append(
                    f"Profile cleanup incomplete: {str(exc) or type(exc).__name__}"
                )


def _source_fields_present(evidence, *, saved: bool = False) -> bool:
    return (
        isinstance(evidence, dict)
        and SOURCE_FIELDS <= evidence.keys()
        and (not saved or "save_clear" in evidence)
    )


def _valid_source_evidence(evidence, *, saved: bool) -> bool:
    """Validate conservation of rows across winning source and provenance counters."""
    if not _source_fields_present(evidence, saved=saved):
        return False
    rows = evidence["rows"]
    if type(rows) is not int or rows <= 0:
        return False
    for name in ("by_source", "by_set_in"):
        counts = evidence[name]
        if not isinstance(counts, dict) or not counts:
            return False
        if not all(type(value) is int and value > 0 for value in counts.values()):
            return False
        if sum(counts.values()) != rows:
            return False
    saves = evidence["by_set_in"].get("Save game", 0)
    cleared = evidence["saved_unbound"]
    combined = evidence["combined_rows"]
    return (
        (saves > 0) == saved
        and (not saved or evidence.get("save_clear") == "pass")
        and type(cleared) is int
        and 0 <= cleared <= saves
        and type(combined) is int
        and 0 < combined <= rows
        and all(evidence[name] == "pass" for name in ("rescan", "chip_removal", "status"))
    )


def _successful(report: dict, save_required: bool) -> bool:
    """Require fresh checks, restoration, cleanup and any requested save."""
    run = report.get("run", {})
    verify = report.get("verify", {})
    # Historical evidence can still be assessed against the schema used at capture.
    schema = report.get("evidence_schema", 1)
    unified = (
        run.get("unified_filters") == "pass"
        and run.get("inspector") == "pass"
        and run.get("unified_layout_widths") == [1280, 1800]
        and isinstance(run.get("scope_rows"), int)
        and isinstance(run.get("scope_global_rows"), int)
        and 0 <= run["scope_global_rows"] <= run["scope_rows"]
        and run["scope_rows"] > 0
    )
    source = _valid_source_evidence(run.get("source_baseline"), saved=False) and (
        not save_required or _valid_source_evidence(run.get("source_saved"), saved=True)
    )
    return (
        not report["blockers"]
        and report["cleanup"]
        and not run.get("blockers", ["missing"])
        and run.get("restored") is True
        and set(run.get("categories", {})) == REQUIRED_CATEGORIES
        and run.get("filtered_rescan") == "pass"
        and (
            schema == 1
            or schema == 2
            and unified
            or schema == EVIDENCE_SCHEMA
            and unified
            and source
        )
        and (not save_required or run.get("save") == "pass")
        and not verify.get("blockers", ["missing"])
        and verify.get("restored_after_restart") is True
    )


def main(argv: list[str] | None = None) -> int:
    """Parse local test parameters and retain a report for every outcome."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--mo2-dir", type=Path, required=True)
    parser.add_argument(
        "--instance-dir", type=Path, required=True, help="MO2 instance base directory"
    )
    parser.add_argument("--instance", default="", help="Named MO2 instance, omit for portable")
    parser.add_argument("--profile", required=True)
    parser.add_argument(
        "--profiles-dir", type=Path, help="Override instance base/profiles if customized"
    )
    save = parser.add_mutually_exclusive_group(required=True)
    save.add_argument("--save", help="Exact ESS filename or absolute path")
    save.add_argument("--no-save", action="store_true")
    parser.add_argument("--timeout", type=float, default=600, help="Maximum seconds per MO2 launch")
    parser.add_argument("--report", type=Path, help="New local JSON report path (default: dist)")
    args = parser.parse_args(argv)
    run_id = uuid.uuid4().hex
    path = args.report or Path("dist") / f"kbm-live-{run_id}.json"
    report = {
        "run_id": run_id,
        "blockers": [],
        "cleanup": False,
        "installation_restored": False,
        "profile_restored": False,
    }
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        output = path.open("x", encoding="utf-8")
    except OSError as exc:
        print(f"Cannot write new report: {exc}", file=sys.stderr)
        return ConfigurationError.exit_code
    exit_code = WorkflowError.exit_code
    try:
        with output:
            try:
                if sys.platform != "win32":
                    raise ConfigurationError("The live MO2 runner requires Windows")
                with _session_lock():
                    execute(args, report)
            except WorkflowError as exc:
                report["blockers"].append(str(exc) or type(exc).__name__)
                exit_code = exc.exit_code
            except (Exception, KeyboardInterrupt) as exc:
                report["blockers"].append(str(exc) or type(exc).__name__)
            report["cleanup"] = report["installation_restored"] and report["profile_restored"]
            report["passed"] = _successful(report, args.save is not None)
            if report["passed"]:
                exit_code = 0
            report["exit_code"] = exit_code
            json.dump(report, output, indent=2, ensure_ascii=False)
    except OSError as exc:
        print(f"Cannot write new report: {exc}", file=sys.stderr)
        return exit_code or WorkflowError.exit_code
    print(f"Live MO2 checks: {'PASS' if report['passed'] else 'UNRESOLVED'}")
    print(f"Report: {path}")
    return exit_code


if __name__ == "__main__":
    raise SystemExit(main())
