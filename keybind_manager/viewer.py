"""Export the current profile when the Magelight companion is active in MO2."""

from __future__ import annotations

import hashlib
import json
import stat
import struct
import zlib
from datetime import datetime, timezone
from pathlib import Path, PureWindowsPath
from tempfile import NamedTemporaryFile

from . import view
from .keycodes import label
from .model import BindStatus, ScanResult, SetIn
from .parsers.ess import read_save
from .parsers.save_keys import validate_papyrus
from .scanner import load_overrides, reapply, scan
from .snapshot import capture
from .vfs import Vfs

MANIFEST = "Magelight/KeybindManager/manifest.json"
EXPORT = "SKSE/Plugins/KeybindManager/viewer.json"
SCHEMA = 2
SAVE_CHOICES = "viewer_snapshot_saves"
SAVE_UNAVAILABLE = "Selected save unavailable or changed; showing profile-only data."


def _save_choices(raw: str) -> dict[str, dict[str, str]]:
    """Read only validated filename and revision choices from persisted JSON."""
    try:
        choices = json.loads(raw or "{}")
    except (TypeError, ValueError):
        return {}
    if not isinstance(choices, dict):
        return {}
    return {
        profile: choice
        for profile, choice in choices.items()
        if isinstance(choice, dict)
        and isinstance(name := choice.get("name"), str)
        and PureWindowsPath(name).name == name
        and PureWindowsPath(name).suffix.casefold() == ".ess"
        and isinstance(revision := choice.get("revision"), str)
        and len(revision) == 64
        and all(char in "0123456789abcdef" for char in revision)
    }


def save_choice(raw: str, profile: str) -> str:
    """Return the explicitly published save filename for this profile only."""
    return _save_choices(raw).get(profile, {}).get("name", "")


def saved_revision(raw: str, profile: str) -> str:
    """Return the revision recorded at explicit publication."""
    return _save_choices(raw).get(profile, {}).get("revision", "")


def with_save_choice(raw: str, profile: str, path: str, revision: str | None = None) -> str:
    """Store a filename rather than a path, or clear this profile's choice."""
    choices = _save_choices(raw)
    if path:
        name = PureWindowsPath(path).name
        if PureWindowsPath(name).suffix.casefold() != ".ess":
            raise ValueError("Not a Skyrim save filename.")
        revision = revision or save_revision(path)
        if revision is None:
            raise ValueError("Selected save is unavailable.")
        choices[profile] = {"name": name, "revision": revision}
    else:
        choices.pop(profile, None)
    return json.dumps(choices, ensure_ascii=False)


def resolve_save(paths: list[str], name: str, revision: str = "") -> str:
    """Resolve a choice uniquely against the active profile's save inventory."""
    if not name or PureWindowsPath(name).name != name:
        return ""
    matches = [path for path in paths if PureWindowsPath(path).name.casefold() == name.casefold()]
    if len(matches) != 1:
        return ""
    found = save_revision(matches[0])
    return matches[0] if found is not None and (not revision or revision == found) else ""


def save_revision(path: str) -> str | None:
    """Identify the unchanged readable ESS and its optional adjacent co-save."""

    def identity(info) -> tuple[int, int, int, int]:
        return info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns

    try:
        file = Path(path)
        info = file.stat()
        if not stat.S_ISREG(info.st_mode):
            return None
        with file.open("rb") as source:
            if source.read(13) != b"TESV_SAVEGAME":
                return None
        cosave = file.with_suffix(".skse")
        try:
            other = identity(cosave.stat())
        except FileNotFoundError:
            other = None
        return hashlib.sha256(repr((identity(info), other)).encode()).hexdigest()
    except (OSError, ValueError):
        return None


def save_readable(path: str) -> bool:
    """Validate ESS and supported Papyrus structures independently of recovered rows."""
    try:
        validate_papyrus(read_save(path))
    except ValueError as exc:
        # A parsed ESS without Papyrus state has no supported Papyrus values.
        return str(exc) == "no Papyrus data in save"
    except (OSError, IndexError, struct.error, zlib.error):
        return False
    return True


def payload(
    result: ScanResult, profile: str, hidden=(), *, hidden_mods=(), save: str = "", notice: str = ""
):
    """Publish confirmed active chords and aggregate coverage; never export source paths."""
    visible = view.visible(result, hidden, hidden_mods)
    binds = []
    for bind in visible.binds:
        if not bind.counts:
            continue
        chord = bind.chord
        binds.append(
            {
                "mod": bind.mod,
                "action": bind.action,
                "context": bind.context,
                "device": chord.device,
                "keys": [label(m) for m in sorted(chord.modifiers)] + [label(chord.code)],
                "source": bind.source.kind,
                "setIn": bind.source.set_in.value,
            }
        )
    binds.sort(key=lambda b: (b["mod"].casefold(), b["action"].casefold(), b["device"]))
    unbound = sum(b.status is BindStatus.UNBOUND for b in visible.binds)
    saved = sum(b.source.set_in is SetIn.SAVE for b in visible.binds)
    total = len(visible.binds)
    return {
        "schema": SCHEMA,
        "profile": profile,
        "binds": binds,
        "generatedUtc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "snapshot": {
            "mode": "save" if save else "profile",
            "save": view.save_caption(PureWindowsPath(save).name) if save else "",
            "notice": notice,
            "coverage": {
                "total": total,
                "active": len(binds),
                "unbound": unbound,
                "other": total - len(binds) - unbound,
                "saved": saved,
                "hidden": len(result.binds) - total,
                "unread": sum(not c.partial for c in result.cant_read),
                "partial": sum(c.partial for c in result.cant_read),
                "skipped": sum(result.skipped.values()),
                "warnings": len(result.warnings),
            },
        },
    }


def publish(path, data, *, validate=None):
    """Stage the full export before validating and atomically replacing its target."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(dir=path.parent, delete=False) as temp:
        staged = Path(temp.name)
    try:
        staged.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        if validate is not None:
            validate()
        staged.replace(path)
    finally:
        staged.unlink(missing_ok=True)


def scan_for_export(
    vfs: Vfs,
    profile: str,
    overrides: object,
    *,
    save_path: str = "",
    notice: str = "",
    expected_revision: str | None = "",
) -> tuple[ScanResult, str, str]:
    """Capture one effective scan for both viewer formats, with safe save fallback."""
    revision = save_revision(save_path) if save_path else None
    if save_path and (revision is None or (expected_revision and revision != expected_revision)):
        save_path, notice = "", SAVE_UNAVAILABLE
    result = scan(
        capture(vfs, include_save_sources=bool(save_path)), save_path=save_path, profile=profile
    )
    if save_path and (not save_readable(save_path) or save_revision(save_path) != revision):
        save_path, notice = "", SAVE_UNAVAILABLE
        result = scan(capture(vfs))
    return reapply(result, load_overrides(overrides)), save_path, notice


def export_data(
    vfs: Vfs,
    profile: str,
    overrides,
    hidden,
    *,
    hidden_mods="",
    save_path: str = "",
    notice="",
    expected_revision: str = "",
):
    """Rescan the current profile; fall back safely if the selected file changes."""
    effective, save_path, notice = scan_for_export(
        vfs,
        profile,
        overrides,
        save_path=save_path,
        notice=notice,
        expected_revision=expected_revision,
    )
    return payload(
        effective,
        profile,
        set(str(hidden or "").splitlines()),
        hidden_mods=set(str(hidden_mods or "").splitlines()),
        save=save_path,
        notice=notice,
    )
