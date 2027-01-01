"""Opt-in MO2 helper for live verification of an exact Magelight package."""

import hashlib
import json
import logging
import os
from pathlib import Path

REQUEST_ENV = "KBM_MAGELIGHT_LIVE_REQUEST"
TITLE = "Keybind Manager Magelight qualification"


def require(condition, message):
    if not condition:
        raise RuntimeError(message)


def fingerprint(path):
    if not path.exists():
        return None
    require(path.is_file() and path.resolve() == path, "Unexpected linked file")
    before = path.stat()
    with path.open("rb") as source:
        digest = hashlib.file_digest(source, "sha256").hexdigest()
    after = path.stat()
    require(
        (before.st_size, before.st_mtime_ns) == (after.st_size, after.st_mtime_ns),
        "File changed while computing fingerprint",
    )
    return {"sha256": digest, "size": after.st_size, "mtime_ns": after.st_mtime_ns}


def fingerprint_settings(paths, folder):
    require(paths is not None and len(paths) == 2, "Could not resolve Magelight settings")
    records = {}
    for kind, path in zip(("primary", "fallback"), paths, strict=True):
        path = Path(path).resolve() if path is not None else None
        prior = fingerprint(path) if path is not None else None
        records[kind] = {"path": str(path) if path is not None else None, "fingerprint": prior}
        if prior is not None:
            backup = folder / f"magelight-{kind}-before.json"
            with backup.open("xb") as output:
                output.write(path.read_bytes())
            require(
                fingerprint(path) == prior
                and hashlib.sha256(backup.read_bytes()).hexdigest() == prior["sha256"],
                "Magelight settings changed during backup",
            )
            records[kind]["backup"] = str(backup)
    return records


def check_pair(legacy, current):
    """Check the paired commit marker and independent compatibility coverage."""
    require(legacy["schema"] == 2 and current["schema"] == 3, "Incorrect publication schema")
    marker = current.get("publicationId")
    require(bool(marker) and legacy.get("publicationId") == marker, "Unpaired publications")
    for field in ("profile", "generatedUtc", "snapshot"):
        require(legacy[field] == current[field], f"Publication {field} differs")
    coverage = current["snapshot"]["coverage"]
    require(len(current["rows"]) == coverage["total"], "Projection row coverage differs")
    require(len(legacy["binds"]) == coverage["active"], "Legacy active coverage differs")
    require(
        sum(bool(row["counts"]) for row in current["rows"]) == coverage["active"],
        "Projection active coverage differs",
    )


def run(organizer, request, report):
    from PyQt6.QtCore import QCoreApplication

    from keybind_manager import plugin_tools, projection, viewer
    from keybind_manager.build_info import read_build
    from keybind_manager.scanner import load_overrides, reapply, scan
    from keybind_manager.snapshot import capture
    from keybind_manager.vfs import OrganizerVfs, profile_saves

    install = Path(QCoreApplication.applicationFilePath()).resolve().parent
    profile = organizer.profileName()
    overwrite = Path(organizer.overwritePath()).resolve(strict=True)
    target = {
        "install": str(install),
        "instance": str(Path(organizer.basePath()).resolve()),
        "overwrite": str(overwrite),
        "profile": profile,
        "build": read_build(),
    }
    require(
        target == request["target"] and organizer.profile().name() == profile,
        "Unexpected MO2 qualification target",
    )
    require(
        Path(plugin_tools.__file__).resolve().parent == install / "plugins/keybind_manager",
        "Unexpected loaded plugin location",
    )
    report["target"] = target
    verified = {}
    for name, expected in request["companion"].items():
        resolved = organizer.resolvePath(name)
        require(bool(resolved), "Missing companion asset in active VFS")
        path = Path(resolved).resolve(strict=True)
        require(
            path == overwrite / name and fingerprint(path)["sha256"] == expected,
            "Active companion differs from exact staged archive",
        )
        verified[name] = expected
    report["verified_companion"] = verified
    folder = Path(request["report"]).parent
    report["magelight_settings"] = fingerprint_settings(
        plugin_tools.settings_paths(organizer), folder
    )

    paths = profile_saves(organizer, profile)
    matched = [path for path in paths if Path(path).resolve() == Path(request["save"])]
    require(len(matched) == 1, "Selected save unavailable or ambiguous")
    selected = matched[0]
    revision = viewer.save_revision(selected)
    require(
        revision == request["revision"] and viewer.save_readable(selected),
        "Save changed or unreadable",
    )
    store = plugin_tools._PersistentStore(organizer, "Keybind Manager")
    hidden = set(str(store.get("hidden_contexts", "") or "").splitlines())
    hidden_mods = set(str(store.get("excluded_mods", "") or "").splitlines())
    result = scan(
        capture(OrganizerVfs(organizer), include_save_sources=True),
        save_path=selected,
        profile=profile,
    )
    result = reapply(result, load_overrides(store.get("context_overrides", "") or ""))
    require(viewer.save_revision(selected) == revision, "Save changed during scan")
    tool = plugin_tools.KeybindManagerTool()
    tool._organizer = organizer
    # Use the actual publication path and persistent choice consumed by the launch callback.
    assume_defaults = store.get("assume_defaults", "") == "1"
    tool._publish_viewer_snapshot(
        profile,
        result,
        selected,
        hidden,
        hidden_mods,
        revision,
        assume_defaults=assume_defaults,
    )
    snapshots = {}
    for name, relative in (("legacy", viewer.EXPORT), ("projection", projection.EXPORT)):
        data = (overwrite / relative).read_bytes()
        with (folder / f"published-{name}.json").open("xb") as output:
            output.write(data)
        snapshots[name] = json.loads(data)
    legacy, current = snapshots["legacy"], snapshots["projection"]
    check_pair(legacy, current)
    require(current["assumeDefaults"] == assume_defaults, "Publication analysis preference differs")
    expected_legacy = viewer.payload(
        result, profile, hidden, hidden_mods=hidden_mods, save=selected
    )
    require(
        all(
            legacy[key] == value for key, value in expected_legacy.items() if key != "generatedUtc"
        ),
        "Legacy publication differs from selected scan",
    )
    expected = projection.payload(
        result,
        profile,
        current["generation"],
        hidden=hidden,
        hidden_mods=hidden_mods,
        assume_defaults=current["assumeDefaults"],
        save=selected,
        generated_utc=current["generatedUtc"],
    )
    require(
        all(current[key] == value for key, value in expected.items()),
        "Projection differs from selected scan",
    )
    choice = store.get(viewer.SAVE_CHOICES, "")
    require(
        viewer.save_choice(choice, profile) == Path(selected).name
        and viewer.saved_revision(choice, profile) == revision,
        "Actual save publication choice was not persisted",
    )
    require(viewer.save_revision(selected) == revision, "Save changed during publication")
    report.update(
        {
            "published": True,
            "coverage": current["snapshot"]["coverage"],
            "generatedUtc": current["generatedUtc"],
            "publicationId": current["publicationId"],
            "selected_caption": current["snapshot"]["save"],
            "projection_size": (folder / "published-projection.json").stat().st_size,
        }
    )


def startup(organizer, request_path):
    request = json.loads(Path(request_path).read_text(encoding="utf-8"))
    report = {"run_id": request["run_id"], "passed": False, "blockers": []}
    try:
        run(organizer, request, report)
        report["passed"] = True
    except Exception as exc:
        report["blockers"].append(str(exc) or type(exc).__name__)
        logging.exception("Magelight qualification preparation failed")
    with Path(request["report"]).open("x", encoding="utf-8") as output:
        json.dump(report, output, indent=2, ensure_ascii=False)


def createPlugin():
    import mobase
    from PyQt6.QtCore import QTimer
    from PyQt6.QtGui import QIcon

    class Probe(mobase.IPluginTool):
        def init(self, organizer):
            request = os.environ.get(REQUEST_ENV)
            if request:

                def ready(_parent):
                    def refreshed():
                        QTimer.singleShot(0, lambda: startup(organizer, request))

                    QTimer.singleShot(0, lambda: organizer.onNextRefresh(refreshed, True))

                return organizer.onUserInterfaceInitialized(ready)
            return True

        def name(self):
            return TITLE

        def displayName(self):
            return TITLE

        def author(self):
            return "Local verification"

        def description(self):
            return "Opt-in exact-package VFS and actual paired publication verification."

        def tooltip(self):
            return self.description()

        def version(self):
            return mobase.VersionInfo(1, 0, 0)

        def icon(self):
            return QIcon()

        def settings(self):
            return []

        def setParentWidget(self, _widget):
            pass

        def display(self):
            pass

    return Probe()
