"""Qualify the production shared desktop route in an owned local MO2 session."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
from pathlib import Path
from uuid import uuid4

from keybind_manager import projection, viewer
from tools import deploy, live_mo2
from tools.package_plugin import plugin_version


def fingerprint(path: Path) -> tuple[int, int, str]:
    stat = path.stat()
    with path.open("rb") as source:
        return stat.st_size, stat.st_mtime_ns, hashlib.file_digest(source, "sha256").hexdigest()


def save_inventory(folder: Path) -> dict:
    return {
        p.name: fingerprint(p)
        for p in folder.iterdir()
        if p.suffix.lower() in (".ess", ".skse") and p.is_file()
    }


def preference_lines(data: bytes) -> list[bytes]:
    return [line for line in data.splitlines() if line.startswith(b"Keybind%20Manager\\")]


def _restore_publications(targets, backups):
    for target, backup in zip(targets, backups, strict=True):
        if target.is_symlink() or target.resolve() != target:
            raise live_mo2.WorkflowError("Viewer output path changed during qualification")
        if backup.exists():
            shutil.copy2(backup, target)
        elif target.exists():
            target.unlink()


def _restore_isolated_ini(ini: Path, original: bytes) -> None:
    """Restore the exact portable host settings after a controlled persistent edit."""
    if ini.is_symlink() or ini.resolve() != ini or not ini.is_file():
        raise live_mo2.WorkflowError("Portable settings path changed during qualification")
    if ini.read_bytes() == original:
        return
    temporary = ini.with_name(ini.name + ".kbm-restart-restore")
    with temporary.open("xb") as output:
        output.write(original)
    try:
        temporary.replace(ini)
    finally:
        temporary.unlink(missing_ok=True)
    if ini.read_bytes() != original:
        raise live_mo2.WorkflowError("Could not restore the original portable settings")


def _restart_preferences(exe, args, request, folder, ini, report):
    """Write and read a real preference across independently owned MO2 launches."""
    initial = preference_lines(ini.read_bytes())
    write = live_mo2._launch(
        exe,
        args.instance,
        args.profile,
        {**request, "phase": "shared-persistence-write"},
        folder,
        args.timeout,
    )
    report["restart_write"] = write
    report["blockers"].extend(write["blockers"])
    if write["blockers"] or not write.get("preferences_written") or not write.get("expected"):
        raise live_mo2.EvidenceError("No successful persistent preference write evidence")
    if preference_lines(ini.read_bytes()) == initial:
        raise live_mo2.EvidenceError("MO2 did not write a changed persistent preference to disk")
    report["restart_write_changed_ini"] = True
    read = live_mo2._launch(
        exe,
        args.instance,
        args.profile,
        {**request, "phase": "shared-persistence-read", "expected": write["expected"]},
        folder,
        args.timeout,
    )
    report["restart_read"] = read
    report["blockers"].extend(read["blockers"])
    if read["blockers"] or not read.get("preferences_read"):
        raise live_mo2.EvidenceError("No successful restarted preference read evidence")
    report["restart_preferences_verified"] = True


def execute(args, report):
    install = args.mo2_dir.resolve(strict=True)
    base = args.instance_dir.resolve(strict=True)
    overwrite = args.overwrite.resolve(strict=True)
    save = args.save.resolve(strict=True)
    support = args.support.resolve(strict=True)
    cache = args.renderer_cache.resolve(strict=True)
    exe = install / "ModOrganizer.exe"
    if not exe.is_file() or not (install / "plugins").is_dir() or save.suffix.lower() != ".ess":
        raise live_mo2.ConfigurationError("Invalid MO2 installation or selected save")
    if args.restart_persistence and (
        args.instance or args.plugin_zip is None or not (install / "portable.txt").is_file()
    ):
        raise live_mo2.ConfigurationError(
            "Restart persistence requires an isolated portable installation and candidate ZIP"
        )
    ini = live_mo2._ini_path(install, args.instance)
    live_mo2._idle()
    if args.restart_persistence and (ini.is_symlink() or ini.resolve() != ini):
        raise live_mo2.ConfigurationError("Portable settings cannot be linked")
    original = live_mo2._profile_line(ini)
    initial_ini = ini.read_bytes()
    initial_preferences = preference_lines(initial_ini)
    starting_saves = save_inventory(save.parent)
    build = deploy.get_build_id(deploy.REPO_ROOT)
    if not build:
        raise live_mo2.ConfigurationError("Cannot identify candidate build")
    report["target_build"] = build
    if args.plugin_zip is not None:
        report["renderer_cache_before"] = sorted(p.name for p in cache.glob("renderer-*"))
        report["bindings_cache_before"] = sorted(
            p.name for p in (cache / "bindings").glob("renderer-*")
        )
    targets = [overwrite / viewer.EXPORT, overwrite / projection.EXPORT]
    if any(target.is_symlink() or target.resolve() != target for target in targets):
        raise live_mo2.ConfigurationError(
            "Viewer output is linked or outside the requested Overwrite"
        )
    previous = [fingerprint(target) if target.exists() else None for target in targets]
    folder = (args.report.parent / (args.report.stem + "-evidence")).resolve()
    folder.mkdir(parents=True, exist_ok=False)
    # Keep original files and test evidence available after any cleanup failure.
    (folder / "initial.ini").write_bytes(initial_ini)
    report["evidence"] = str(folder)
    if folder.is_dir():
        backups = [folder / f"publication-{i}.bak" for i in range(len(targets))]
        for target, backup in zip(targets, backups, strict=True):
            if target.exists():
                shutil.copy2(target, backup)
        try:
            with live_mo2._temporary_install(
                install,
                build,
                report,
                Path(__file__).with_name("kbm_shared_live.py"),
                plugin_zip=args.plugin_zip,
            ):
                old_support = os.environ.get("KEYBIND_WEBVIEW_SUPPORT")
                old_cache = os.environ.get("KEYBIND_WEBVIEW_CACHE")
                os.environ["KEYBIND_WEBVIEW_SUPPORT"] = str(support)
                os.environ["KEYBIND_WEBVIEW_CACHE"] = str(cache)
                try:
                    request = {
                        "run_id": report["run_id"],
                        "phase": "shared",
                        "target": {
                            "instance": str(base),
                            "profile": args.profile,
                            "build": build,
                            "version": plugin_version(),
                        },
                        "save": str(save),
                        "overwrite": str(overwrite),
                        "reopen_only": args.reopen_only,
                        "package_qualification": args.plugin_zip is not None,
                        "support": str(support),
                        "renderer_cache": str(cache),
                    }
                    result = live_mo2._launch(
                        exe, args.instance, args.profile, request, folder, args.timeout
                    )
                    report["run"] = result
                    report["blockers"].extend(result["blockers"])
                    if args.restart_persistence and not result["blockers"]:
                        if preference_lines(ini.read_bytes()) != initial_preferences:
                            raise live_mo2.WorkflowError(
                                "Overlay qualification changed real preferences"
                            )
                        _restart_preferences(exe, args, request, folder, ini, report)
                finally:
                    for name, value in (
                        ("KEYBIND_WEBVIEW_SUPPORT", old_support),
                        ("KEYBIND_WEBVIEW_CACHE", old_cache),
                    ):
                        if value is None:
                            os.environ.pop(name, None)
                        else:
                            os.environ[name] = value
        finally:
            live_mo2._idle()
            try:
                _restore_publications(targets, backups)
                report["publication_restored"] = previous == [
                    fingerprint(target) if target.exists() else None for target in targets
                ]
            except (Exception, KeyboardInterrupt) as exc:
                report["blockers"].append(
                    f"Publication cleanup incomplete: {str(exc) or type(exc).__name__}"
                )
            if args.restart_persistence:
                try:
                    _restore_isolated_ini(ini, initial_ini)
                    report["restart_ini_restored"] = True
                except (Exception, KeyboardInterrupt) as exc:
                    report["blockers"].append(
                        f"Portable settings cleanup incomplete: {str(exc) or type(exc).__name__}"
                    )
            try:
                live_mo2._restore_profile(ini, original)
                report["profile_restored"] = live_mo2._profile_line(ini) == original
            except (Exception, KeyboardInterrupt) as exc:
                report["blockers"].append(
                    f"Profile cleanup incomplete: {str(exc) or type(exc).__name__}"
                )
            report["preferences_unchanged"] = initial_preferences == preference_lines(
                ini.read_bytes()
            )
            report["saves_unchanged"] = starting_saves == save_inventory(save.parent)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    for name in (
        "mo2-dir",
        "instance-dir",
        "overwrite",
        "save",
        "support",
        "renderer-cache",
        "report",
    ):
        parser.add_argument("--" + name, type=Path, required=True)
    parser.add_argument("--profile", required=True)
    parser.add_argument("--instance", default="")
    parser.add_argument("--timeout", type=float, default=600)
    parser.add_argument(
        "--plugin-zip", type=Path, help="Install a built ZIP matching the active worktree"
    )
    parser.add_argument(
        "--restart-persistence",
        action="store_true",
        help="Exercise real preferences across two extra isolated portable MO2 launches",
    )
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument(
        "--reopen-only",
        action="store_true",
        help="Run only the profile scan and preference close/reopen checks",
    )
    mode.add_argument(
        "--classic-retired",
        action="store_true",
        help="Verify the shared-only host (also the default)",
    )
    args = parser.parse_args(argv)
    if args.report.exists():
        parser.error("Report must be a new local path")
    report = {
        "run_id": uuid4().hex,
        "blockers": [],
        "installation_restored": False,
        "reopen_only": args.reopen_only,
        "classic_retired": True,
    }
    try:
        with live_mo2._session_lock():
            execute(args, report)
    except Exception as exc:
        report["blockers"].append(str(exc) or type(exc).__name__)
    required = (
        "preferences_reopened",
        "reopened",
        "browser_actions_absent",
        "classic_retired",
        "shared_only_host",
    )
    if not args.reopen_only:
        required += (
            "profile_browsing",
            "save_browsing",
            "source_open",
            "native_inspector",
            "source_location",
            "native_editors",
            "shortcut_preview",
            "published",
            "paired_publication",
            "publication_invalidated",
        )
    if args.plugin_zip is not None:
        required += ("runtime_verified", "keyboard_focus", "controlled_renderer_recovery")
    report["passed"] = (
        not report["blockers"]
        and all(
            report.get(field)
            for field in (
                "installation_restored",
                "publication_restored",
                "profile_restored",
                "preferences_unchanged",
                "saves_unchanged",
            )
        )
        and all(report.get("run", {}).get(field) for field in required)
        and report.get("run", {}).get("close_reopen_cycles") == 3
        and (args.plugin_zip is None or report.get("plugin_zip_verified") is True)
        and (
            not args.restart_persistence
            or (
                report.get("restart_preferences_verified") is True
                and report.get("restart_ini_restored") is True
            )
        )
    )
    args.report.parent.mkdir(parents=True, exist_ok=True)
    with args.report.open("x", encoding="utf-8") as output:
        json.dump(report, output, indent=2)
    print(f"Shared MO2 checks: {'PASS' if report['passed'] else 'UNRESOLVED'}")
    print(f"Report: {args.report}")
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
