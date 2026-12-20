"""Experimental Magelight companion. Only active when its manifest wins in MO2."""
from __future__ import annotations

import json
import logging
from datetime import datetime, timezone
from pathlib import Path, PureWindowsPath
from tempfile import NamedTemporaryFile

from .keycodes import label
from .scanner import load_overrides, reapply, scan
from .snapshot import capture
from .vfs import OrganizerVfs

MANIFEST = "Magelight/KeybindManager/manifest.json"
EXPORT = "SKSE/Plugins/KeybindManager/viewer.json"
LOG = logging.getLogger(__name__)


def payload(result, profile, hidden=()):
    """Serialize the active keys only. Keep key labels separate, including literal '+'."""
    binds = []
    for bind in result.binds:
        if not bind.counts or bind.context in hidden:
            continue
        chord = bind.chord
        binds.append({
            "mod": bind.mod,
            "action": bind.action,
            "context": bind.context,
            "device": chord.device,
            "keys": [label(m) for m in sorted(chord.modifiers)] + [label(chord.code)],
        })
    binds.sort(key=lambda b: (b["mod"].casefold(), b["action"].casefold(), b["device"]))
    return {"schema": 1, "profile": profile, "binds": binds,
            "generatedUtc": datetime.now(timezone.utc).isoformat(timespec="seconds")}


def publish(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(dir=path.parent, delete=False) as temp:
        staged = Path(temp.name)
    try:
        staged.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        staged.replace(path)
    finally:
        staged.unlink(missing_ok=True)


def before_run(organizer, executable):
    """MO2 cancels launch on False. A broken optional viewer must never do that."""
    try:
        if PureWindowsPath(executable).name.casefold() not in {"skse64_loader.exe", "nolvuslauncher.exe"}:
            return True
        if not organizer.getFileOrigins(MANIFEST):
            return True
        root = Path(organizer.overwritePath())
        if not root.is_absolute():
            raise ValueError("Missing absolute MO2 Overwrite path")
        path = root / EXPORT
        try:
            profile = organizer.profileName()
            raw = organizer.persistent("Keybind Manager", "context_overrides", "")
            result = scan(capture(OrganizerVfs(organizer)))
            hidden = organizer.persistent("Keybind Manager", "hidden_contexts", "") or ""
            data = payload(reapply(result, load_overrides(raw)), profile, set(str(hidden).splitlines()))
        except Exception:
            LOG.exception("Keybind Manager viewer scan failed")
            data = {"schema": 1, "unavailable": True}
        publish(path, data)
    except Exception:
        LOG.exception("Cannot refresh Keybind Manager viewer. Previous data may remain.")
    return True
