"""Run the installed MO2 checks end to end from a local Windows command."""
import argparse
from contextlib import contextmanager
import csv
import json
import math
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import uuid

from tools import deploy
from tools.kbm_live_checks import REQUEST_ENV
from tools.package_plugin import plugin_version


class WorkflowError(RuntimeError):
    """An actionable failure in the local workflow."""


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
        raise WorkflowError("Could not establish an exclusive live test run")
    already_exists = ctypes.get_last_error() == 183
    try:
        if already_exists:
            raise WorkflowError("Another live MO2 test run is already active")
        yield
    finally:
        close(handle)


def _idle() -> None:
    """Reject existing MO2 sessions, including ones using another instance."""
    result = subprocess.run(
        ["tasklist.exe", "/FI", "IMAGENAME eq ModOrganizer.exe",
         "/FO", "CSV", "/NH"], capture_output=True, text=True, check=True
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
    return (Path(os.environ["LOCALAPPDATA"]) / "ModOrganizer" / instance
            / "ModOrganizer.ini")


PROFILE_LINE = re.compile(rb"(?m)^selected_profile=[^\r\n]*")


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
def _temporary_install(install: Path, build: str, report: dict):
    """Back up the two installation targets and restore them after the run.

    The backup is kept outside the plugin discovery directory. A failed
    cleanup leaves its location in the error so it can be recovered safely.
    """
    plugin = install / "plugins" / deploy.PLUGIN_NAME
    helper = install / "plugins" / "kbm_live_checks.py"
    backup = install / (".kbm-live-backup-" + report["run_id"])
    targets = (plugin, helper)
    if any(p.is_symlink() or p.resolve() != p for p in targets):
        raise WorkflowError("Refusing linked installation targets")
    if plugin.exists() and not plugin.is_dir():
        raise WorkflowError("Existing Keybind Manager is not a directory")
    if helper.exists() and not helper.is_file():
        raise WorkflowError("Existing live helper is not a file")
    deploy.deploy(str(install), dry_run=True, build_id=build)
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
            output.write(Path(__file__).with_name(helper.name).read_bytes())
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
        except Exception as exc:
            raise WorkflowError(
                f"Installation cleanup incomplete. Backup: {backup}"
            ) from exc


def _launch(exe: Path, instance: str, profile: str, request: dict,
            folder: Path, timeout: float) -> dict:
    """Start one owned MO2 process and read its fresh phase report."""
    _idle()
    request_path = folder / (request["phase"] + "-request.json")
    result_path = folder / (request["phase"] + "-result.json")
    request = {**request, "report": str(result_path)}
    request_path.write_text(json.dumps(request), encoding="utf-8")
    env = os.environ.copy()
    env.pop("QT_QPA_PLATFORM", None)
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    env[REQUEST_ENV] = str(request_path)
    process = subprocess.Popen(
        [str(exe), "--instance", instance, "--profile", profile],
        cwd=exe.parent, env=env
    )
    try:
        code = process.wait(timeout=timeout)
    except (subprocess.TimeoutExpired, KeyboardInterrupt):
        # Ask the owned process to close before resorting to termination.
        try:
            subprocess.run(["taskkill.exe", "/PID", str(process.pid)],
                           capture_output=True, timeout=15)
            process.wait(timeout=20)
        except (OSError, subprocess.TimeoutExpired):
            process.terminate()
            process.wait(timeout=30)
        raise WorkflowError(f"MO2 did not exit in the {request['phase']} phase")
    if code:
        raise WorkflowError(f"MO2 exited with code {code} in {request['phase']}")
    if not result_path.is_file():
        raise WorkflowError(f"No report received for {request['phase']}")
    result = json.loads(result_path.read_text(encoding="utf-8"))
    if (result.get("run_id") != request["run_id"]
            or result.get("phase") != request["phase"]):
        raise WorkflowError("Unexpected live-check report identity")
    return result


def execute(args: argparse.Namespace, report: dict) -> None:
    """Validate input, run both host phases, and always restore the install."""
    install = args.mo2_dir.resolve(strict=True)
    base = args.instance_dir.resolve(strict=True)
    exe = install / "ModOrganizer.exe"
    if not exe.is_file() or not (install / "plugins").is_dir():
        raise WorkflowError("Expected a valid MO2 installation")
    if not base.is_dir():
        raise WorkflowError("Expected an existing MO2 instance base directory")
    if (not args.profile or args.profile in (".", "..")
            or Path(args.profile).name != args.profile):
        raise WorkflowError("Expected an existing profile name")
    profiles = args.profiles_dir or base / "profiles"
    if not (profiles / args.profile).is_dir():
        raise WorkflowError("Configured profile was not found")
    if args.save is not None and Path(args.save).suffix.casefold() != ".ess":
        raise WorkflowError("Configured save must have an .ess extension")
    if not math.isfinite(args.timeout) or args.timeout <= 0:
        raise WorkflowError("Timeout must be positive")
    ini = _ini_path(install, args.instance)
    _idle()
    original = _profile_line(ini)
    build = deploy.get_build_id(deploy.REPO_ROOT)
    if not build:
        raise WorkflowError("Cannot identify the candidate git build")
    target = {"instance": str(base), "profile": args.profile,
              "version": plugin_version() + ".0", "build": build}
    report.update(target_version=target["version"], target_build=build,
                  profile=args.profile)
    common = {"run_id": report["run_id"], "target": target}
    with tempfile.TemporaryDirectory(prefix="kbm-live-") as directory:
        folder = Path(directory)
        try:
            with _temporary_install(install, build, report):
                report["run"] = _launch(
                    exe, args.instance, args.profile,
                    {**common, "phase": "run", "save": args.save},
                    folder, args.timeout
                )
                initial = report["run"].get("initial")
                if initial is None:
                    raise WorkflowError("Initial settings evidence missing")
                report["verify"] = _launch(
                    exe, args.instance, args.profile,
                    {**common, "phase": "verify", "initial": initial},
                    folder, args.timeout
                )
        finally:
            _idle()
            _restore_profile(ini, original)
            report["profile_restored"] = True


def _successful(report: dict, save_required: bool) -> bool:
    """Require fresh checks, restoration, cleanup and any requested save."""
    run = report.get("run", {})
    verify = report.get("verify", {})
    categories = {"conflicts", "overlaps", "modifier", "unbound", "unpaired"}
    return (
        not report["blockers"] and report["cleanup"]
        and not run.get("blockers", ["missing"])
        and run.get("restored") is True
        and set(run.get("categories", {})) == categories
        and run.get("filtered_rescan") == "pass"
        and (not save_required or run.get("save") == "pass")
        and not verify.get("blockers", ["missing"])
        and verify.get("restored_after_restart") is True
    )


def main(argv: list[str] | None = None) -> int:
    """Parse local test parameters and retain a report for every outcome."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--mo2-dir", type=Path, required=True)
    parser.add_argument("--instance-dir", type=Path, required=True,
                        help="MO2 instance base directory")
    parser.add_argument("--instance", default="",
                        help="Named MO2 instance, omit for portable")
    parser.add_argument("--profile", required=True)
    parser.add_argument("--profiles-dir", type=Path,
                        help="Override instance base/profiles if customized")
    save = parser.add_mutually_exclusive_group(required=True)
    save.add_argument("--save", help="Exact ESS filename or absolute path")
    save.add_argument("--no-save", action="store_true")
    parser.add_argument("--timeout", type=float, default=600,
                        help="Maximum seconds per MO2 launch")
    parser.add_argument("--report", type=Path,
                        help="New local JSON report path (default: dist)")
    args = parser.parse_args(argv)
    run_id = uuid.uuid4().hex
    path = args.report or Path("dist") / f"kbm-live-{run_id}.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    report = {"run_id": run_id, "blockers": [], "cleanup": False,
              "installation_restored": False, "profile_restored": False}
    try:
        with path.open("x", encoding="utf-8") as output:
            try:
                if sys.platform != "win32":
                    raise WorkflowError("The live MO2 runner requires Windows")
                with _session_lock():
                    execute(args, report)
            except (Exception, KeyboardInterrupt) as exc:
                report["blockers"].append(str(exc) or type(exc).__name__)
            report["cleanup"] = (report["installation_restored"]
                                 and report["profile_restored"])
            report["passed"] = _successful(report, args.save is not None)
            json.dump(report, output, indent=2, ensure_ascii=False)
    except OSError as exc:
        print(f"Cannot write new report: {exc}", file=sys.stderr)
        return 1
    print(f"Live MO2 checks: {'PASS' if report['passed'] else 'UNRESOLVED'}")
    print(f"Report: {path}")
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
