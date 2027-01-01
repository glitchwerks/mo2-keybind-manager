"""Own temporary MO2 sessions for the desktop, game and compatibility live checks."""

import csv
import hashlib
import io
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import zipfile
from contextlib import contextmanager
from pathlib import Path

from tools import deploy

REQUEST_ENV = "KBM_LIVE_REQUEST"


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


def _candidate_payload(archive: Path, report: dict) -> dict[str, bytes]:
    """Read exactly the package produced from the active source tree."""
    expected = {
        Path(relative).as_posix(): Path(deploy.PLUGIN_DIR) / relative
        for relative in deploy._plugin_files(deploy.PLUGIN_DIR)
    }
    expected["LICENSE"] = Path(deploy.REPO_ROOT) / "LICENSE"
    payload = {}
    prefix = f"{deploy.PLUGIN_NAME}/"
    try:
        raw = archive.read_bytes()
        with zipfile.ZipFile(io.BytesIO(raw)) as candidate:
            for entry in candidate.infolist():
                relative = entry.filename.removeprefix(prefix)
                mode = stat.S_IFMT(entry.external_attr >> 16)
                if (
                    entry.filename != prefix + relative
                    or entry.orig_filename != entry.filename
                    or relative not in expected
                    or relative in payload
                    or entry.is_dir()
                    or mode not in (0, stat.S_IFREG)
                ):
                    raise ConfigurationError(f"Unexpected candidate ZIP member: {entry.filename!r}")
                source = expected[relative].read_bytes()
                if entry.file_size != len(source):
                    raise ConfigurationError(f"Changed candidate ZIP member: {entry.filename!r}")
                content = candidate.read(entry)
                if content != source:
                    raise ConfigurationError(f"Changed candidate ZIP member: {entry.filename!r}")
                payload[relative] = content
        if set(payload) != set(expected):
            raise ConfigurationError("Missing candidate ZIP members")
    except (OSError, zipfile.BadZipFile, RuntimeError, NotImplementedError) as exc:
        if isinstance(exc, ConfigurationError):
            raise
        raise ConfigurationError(f"Could not read candidate ZIP: {exc}") from exc
    report["plugin_zip_sha256"] = hashlib.sha256(raw).hexdigest()
    report["plugin_zip_members"] = len(payload)
    return payload


@contextmanager
def _temporary_install(
    install: Path, build: str, report: dict, helper_source: Path, *, plugin_zip: Path | None = None
):
    """Back up the two installation targets and restore them after the run.

    The backup is kept outside the plugin discovery directory. A failed
    cleanup records its location without replacing any failure from the run.
    """
    plugin = install / "plugins" / deploy.PLUGIN_NAME
    helper = install / "plugins" / helper_source.name
    for name in ("kbm_live_checks.py", "kbm_shared_live.py", "kbm_magelight_live.py"):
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
    payload = _candidate_payload(plugin_zip, report) if plugin_zip is not None else None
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
        if payload is None:
            deploy.deploy(str(install), build_id=build)
        else:
            for relative, content in payload.items():
                target = plugin / relative
                target.parent.mkdir(parents=True, exist_ok=True)
                with target.open("xb") as output:
                    output.write(content)
            (plugin / "BUILD").write_text(build + "\n", encoding="utf-8", newline="\n")
            if any((plugin / name).read_bytes() != content for name, content in payload.items()):
                raise WorkflowError("Installed candidate ZIP differs from validated archive")
            report["plugin_zip_verified"] = True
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
    if request["phase"].startswith("shared"):
        env["PATH"] = str(exe.parent / "dlls") + os.pathsep + env.get("PATH", "")
        for flag in (
            "QTWEBENGINE_CHROMIUM_FLAGS",
            "QTWEBENGINE_DISABLE_SANDBOX",
            "QTWEBENGINE_REMOTE_DEBUGGING",
        ):
            env.pop(flag, None)
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    env[REQUEST_ENV] = str(request_path)
    command = [str(exe)]
    if instance:
        command.extend(("--instance", instance))
    command.extend(("--profile", profile))
    process = subprocess.Popen(command, cwd=exe.parent, env=env)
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


if __name__ == "__main__":
    sys.exit("The classic live runner was retired. Use python -m tools.live_shared_mo2 --help.")
