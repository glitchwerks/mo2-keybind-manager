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
    ini = live_mo2._ini_path(install, args.instance)
    live_mo2._idle()
    original = live_mo2._profile_line(ini)
    initial_preferences = preference_lines(ini.read_bytes())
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
    (folder / "initial.ini").write_bytes(ini.read_bytes())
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
    )
    args.report.parent.mkdir(parents=True, exist_ok=True)
    with args.report.open("x", encoding="utf-8") as output:
        json.dump(report, output, indent=2)
    print(f"Shared MO2 checks: {'PASS' if report['passed'] else 'UNRESOLVED'}")
    print(f"Report: {args.report}")
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
