"""Prepare an owned MO2 session for interactive Magelight qualification.

The readiness report confirms the candidate's VFS and selected-save publication.
Then launch Skyrim through MO2, verify the viewer, exit without saving and close
MO2 normally. The final report records restoration and paired launch publication.
It does not substitute for the operator's in-game observations.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import os
import shutil
import subprocess
import tempfile
import time
from pathlib import Path, PurePosixPath
from uuid import uuid4
from zipfile import ZipFile

from keybind_manager import projection, viewer
from tools import deploy, live_mo2, package_viewer
from tools.kbm_magelight_live import REQUEST_ENV, check_pair, fingerprint, require

PREFIX = "Magelight/KeybindManager/"
CHOICE = b"Keybind%20Manager\\viewer_snapshot_saves="
PREFERENCES = b"Keybind%20Manager\\"
HELPER = Path(__file__).with_name("kbm_magelight_live.py")


def write_json(path, data):
    with path.open("x", encoding="utf-8") as output:
        json.dump(data, output, indent=2, ensure_ascii=False)


def archive_files(path):
    """Return only exact regular files under the companion resource root."""
    files = {}
    with ZipFile(path) as archive:
        for name in archive.namelist():
            relative = PurePosixPath(name)
            require(
                name.startswith(PREFIX)
                and len(relative.parts) > 2
                and relative.as_posix() == name
                and ".." not in relative.parts
                and "\\" not in name
                and ":" not in name
                and not name.endswith("/"),
                "Unexpected companion archive entry",
            )
            require(
                name.casefold() not in {existing.casefold() for existing in files},
                "Duplicate companion archive entry",
            )
            files[name] = archive.read(name)
    require(
        {PREFIX + "manifest.json", PREFIX + "index.html"} <= files.keys(),
        "Missing companion entrypoint",
    )
    return files


class Overlay:
    """Stage and remove only exact files newly owned by this qualification."""

    def __init__(self, overwrite, files):
        self.overwrite = overwrite
        self.files = {overwrite / name: data for name, data in files.items()}
        self.created = []
        self.directories = []

    def stage(self):
        require(
            all(
                path.resolve() == path and not path.exists() and not path.is_symlink()
                for path in self.files
            ),
            "Existing or linked companion shadow file",
        )
        for path, data in self.files.items():
            for directory in reversed(list(path.parent.relative_to(self.overwrite).parents)):
                self._directory(self.overwrite / directory)
            self._directory(path.parent)
            with path.open("xb") as output:
                self.created.append(path)
                output.write(data)

    def _directory(self, path):
        require(path.resolve() == path, "Linked companion shadow directory")
        if not path.exists():
            path.mkdir()
            self.directories.append(path)
        require(path.is_dir(), "Invalid companion shadow directory")

    def restore(self):
        for path in reversed(self.created):
            require(
                path.resolve() == path and path.is_file() and path.read_bytes() == self.files[path],
                "Companion shadow changed; retained for inspection",
            )
            path.unlink()
        for path in reversed(self.directories):
            require(path.resolve() == path and path.is_dir(), "Companion shadow directory changed")
            if not any(path.iterdir()):
                path.rmdir()


def game_running():
    for name in ("SkyrimSE.exe", "skse64_loader.exe"):
        output = subprocess.run(
            ["tasklist.exe", "/FI", f"IMAGENAME eq {name}", "/FO", "CSV", "/NH"],
            capture_output=True,
            text=True,
            check=True,
        ).stdout
        if any(
            row and row[0].casefold() == name.casefold() for row in csv.reader(output.splitlines())
        ):
            return True
    return False


def idle():
    live_mo2._idle()
    require(not game_running(), "Skyrim or SKSE is already running")


def inventory(folder, saves=False):
    require(folder.is_dir() and folder.resolve() == folder, "Unexpected inventory location")
    paths = folder.iterdir() if saves else folder.rglob("*")
    return {
        path.relative_to(folder).as_posix(): fingerprint(path)
        for path in paths
        if path.is_file() and (not saves or path.suffix.lower() in (".ess", ".skse"))
    }


def preferences(data):
    lines = [line for line in data.splitlines() if line.startswith(PREFERENCES)]
    result = {line.split(b"=", 1)[0]: line for line in lines}
    require(len(result) == len(lines), "Duplicate Keybind Manager preferences")
    return result


def restored_preferences(before, current, selected, revision):
    old, new = preferences(before), preferences(current)
    previous, choice = old.pop(CHOICE[:-1], None), new.pop(CHOICE[:-1], None)
    require(old == new, "Unexpected Keybind Manager preference change")
    if previous == choice:
        return current
    require(
        choice and selected.encode("utf-8") in choice and revision.encode("ascii") in choice,
        "Unexpected persisted publication choice",
    )
    result = b"".join(
        (previous + line[len(line.rstrip(b"\r\n")) :] if previous else b"")
        if line.startswith(CHOICE)
        else line
        for line in current.splitlines(keepends=True)
    )
    require(preferences(result) == preferences(before), "Could not restore publication preference")
    return result


def restore_preferences(path, before, selected, revision):
    current = path.read_bytes()
    restored = restored_preferences(before, current, selected, revision)
    if current != restored:
        with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as output:
            staged = Path(output.name)
            output.write(restored)
        try:
            require(
                path.resolve() == path and path.read_bytes() == current,
                "MO2 settings changed during restoration",
            )
            staged.replace(path)
        finally:
            staged.unlink(missing_ok=True)


def check_launch(folder, paths):
    ready = json.loads((folder / "ready.json").read_bytes())
    require(ready["passed"], "MO2 preparation failed")
    first = [
        json.loads((folder / f"published-{name}.json").read_bytes())
        for name in ("legacy", "projection")
    ]
    current = []
    for name, path in zip(("legacy", "projection"), paths, strict=True):
        data = path.read_bytes()
        (folder / f"launch-{name}.json").write_bytes(data)
        current.append(json.loads(data))
    check_pair(*first)
    check_pair(*current)
    dynamic = {"generatedUtc", "generation", "publicationId"}
    for before, after in zip(first, current, strict=True):
        require(
            {k: v for k, v in before.items() if k not in dynamic}
            == {k: v for k, v in after.items() if k not in dynamic},
            "Launch snapshot differs from explicit selected-save publication",
        )
    require(
        current[0]["generatedUtc"] >= first[0]["generatedUtc"]
        and current[0]["publicationId"] != first[0]["publicationId"],
        "Launch callback did not refresh publication",
    )
    return ready


def wait_for_exit(process):
    # A game launched through the VFS can outlive its MO2 process. Do not remove
    # the staged files until both are closed, including on an interrupted wait.
    while True:
        try:
            if process.poll() is not None and not game_running():
                return process.returncode
            time.sleep(1)
        except KeyboardInterrupt:
            print(
                "Exit Skyrim without saving and close MO2 to restore the temporary installation.",
                flush=True,
            )


def execute(args, report):
    install = args.mo2_dir.resolve(strict=True)
    base = args.instance_dir.resolve(strict=True)
    overwrite = args.overwrite.resolve(strict=True)
    save = args.save.resolve(strict=True)
    companion = args.companion_dir.resolve(strict=True)
    require(
        save.suffix.lower() == ".ess" and save.is_file(), "Expected explicit existing selected save"
    )
    require(
        companion.is_relative_to(base) and not companion.is_relative_to(overwrite),
        "Invalid installed companion",
    )
    exe = install / "ModOrganizer.exe"
    ini = live_mo2._ini_path(install, args.instance)
    require(exe.is_file() and ini.is_file() and ini.resolve() == ini, "Invalid MO2 installation")
    build = deploy.get_build_id(deploy.REPO_ROOT)
    require(build and not build.endswith("-dirty"), "Expected committed candidate worktree")
    for name in ("kbm_release_game.py", "kbm_mockup_game_review.py", HELPER.name):
        require(
            not (install / "plugins" / name).exists(),
            "Other interactive live helper already installed",
        )
    idle()
    report["build"] = build
    folder = args.report.parent / (args.report.stem + "-evidence")
    folder.mkdir(parents=True, exist_ok=False)
    report["evidence"] = str(folder)
    archive, _ = package_viewer.build(folder)
    files = archive_files(archive)
    stage = Overlay(overwrite, files)
    profile = live_mo2._profile_line(ini)
    original_ini = ini.read_bytes()
    (folder / "initial.ini").write_bytes(original_ini)
    original_saves = inventory(save.parent, saves=True)
    original_companion = inventory(companion)
    revision = viewer.save_revision(str(save))
    require(revision, "Selected save revision unavailable")
    paths = [overwrite / viewer.EXPORT, overwrite / projection.EXPORT]
    require(
        all(path.resolve() == path and not path.is_symlink() for path in paths),
        "Linked publication target",
    )
    original_publication = [fingerprint(path) for path in paths]
    backups = [folder / f"publication-{index}.bak" for index in range(len(paths))]
    for path, backup in zip(paths, backups, strict=True):
        if path.exists():
            shutil.copy2(path, backup)
    request = {
        "run_id": report["run_id"],
        "report": str(folder / "ready.json"),
        "target": {
            "install": str(install),
            "instance": str(base),
            "overwrite": str(overwrite),
            "profile": args.profile,
            "build": build,
        },
        "save": str(save),
        "revision": revision,
        "companion": {name: hashlib.sha256(data).hexdigest() for name, data in files.items()},
    }
    request_path = folder / "request.json"
    write_json(request_path, request)
    try:
        stage.stage()
        with live_mo2._temporary_install(install, build, report, HELPER):
            env = os.environ.copy()
            env.pop("QT_QPA_PLATFORM", None)
            env[REQUEST_ENV] = str(request_path)
            env["PYTHONDONTWRITEBYTECODE"] = "1"
            process = subprocess.Popen(
                [str(exe), "--instance", args.instance, "--profile", args.profile],
                cwd=install,
                env=env,
            )
            print(
                f"Owned MO2 PID {process.pid}; await {request['report']}, then launch Skyrim for manual verification.",
                flush=True,
            )
            report["mo2_exit_code"] = wait_for_exit(process)
            idle()
    finally:
        idle()
        try:
            ready = check_launch(folder, paths)
            report["launch_refreshed"] = True
            report["coverage"] = ready["coverage"]
        except Exception as exc:
            report["blockers"].append(f"Launch verification incomplete: {exc}")
        try:
            for path, backup in zip(paths, backups, strict=True):
                require(
                    path.resolve() == path and not path.is_symlink(), "Publication target changed"
                )
                if backup.exists():
                    shutil.copy2(backup, path)
                elif path.exists():
                    path.unlink()
            report["publication_restored"] = [
                fingerprint(path) for path in paths
            ] == original_publication
        except Exception as exc:
            report["blockers"].append(f"Publication cleanup incomplete: {exc}")
        try:
            restore_preferences(ini, original_ini, save.name, revision)
            report["preferences_restored"] = preferences(ini.read_bytes()) == preferences(
                original_ini
            )
        except Exception as exc:
            report["blockers"].append(f"Preference cleanup incomplete: {exc}")
        try:
            live_mo2._restore_profile(ini, profile)
            report["profile_restored"] = live_mo2._profile_line(ini) == profile
        except Exception as exc:
            report["blockers"].append(f"Profile cleanup incomplete: {exc}")
        try:
            stage.restore()
            report["overlay_removed"] = all(not path.exists() for path in stage.created)
            report["companion_unchanged"] = inventory(companion) == original_companion
            report["saves_unchanged"] = inventory(save.parent, saves=True) == original_saves
            report["helper_removed"] = not (install / "plugins" / HELPER.name).exists()
            records = json.loads((folder / "ready.json").read_bytes())["magelight_settings"]
            report["magelight_settings_unchanged"] = all(
                record["fingerprint"]
                == (fingerprint(Path(record["path"])) if record["path"] else None)
                for record in records.values()
            )
        except Exception as exc:
            report["blockers"].append(f"Integrity verification incomplete: {exc}")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("mo2-dir", "instance-dir", "overwrite", "save", "companion-dir", "report"):
        parser.add_argument("--" + name, type=Path, required=True)
    parser.add_argument("--profile", required=True)
    parser.add_argument("--instance", default="")
    args = parser.parse_args(argv)
    args.report = args.report.resolve()
    if args.report.exists():
        parser.error("Report must be a new local path")
    report = {"run_id": uuid4().hex, "blockers": [], "installation_restored": False}
    try:
        with live_mo2._session_lock():
            execute(args, report)
    except (Exception, KeyboardInterrupt) as exc:
        report["blockers"].append(str(exc) or type(exc).__name__)
    report["passed"] = (
        not report["blockers"]
        and report.get("mo2_exit_code") == 0
        and all(
            report.get(key) is True
            for key in (
                "installation_restored",
                "launch_refreshed",
                "publication_restored",
                "preferences_restored",
                "profile_restored",
                "overlay_removed",
                "companion_unchanged",
                "saves_unchanged",
                "helper_removed",
                "magelight_settings_unchanged",
            )
        )
    )
    args.report.parent.mkdir(parents=True, exist_ok=True)
    write_json(args.report, report)
    print(
        f"Magelight preparation/cleanup: {'PASS' if report['passed'] else 'UNRESOLVED'} — {args.report}"
    )
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
