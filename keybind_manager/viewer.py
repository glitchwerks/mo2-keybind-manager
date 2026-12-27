"""Export the current profile when the Magelight companion is active in MO2."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from tempfile import NamedTemporaryFile

from .keycodes import label
from .scanner import load_overrides, reapply, scan
from .snapshot import capture
from .vfs import Vfs

MANIFEST = "Magelight/KeybindManager/manifest.json"
EXPORT = "SKSE/Plugins/KeybindManager/viewer.json"


def payload(result, profile, hidden=()):
    """Serialize the active keys only. Keep key labels separate, including literal '+'."""
    binds = []
    for bind in result.binds:
        if not bind.counts or bind.context in hidden:
            continue
        chord = bind.chord
        binds.append(
            {
                "mod": bind.mod,
                "action": bind.action,
                "context": bind.context,
                "device": chord.device,
                "keys": [label(m) for m in sorted(chord.modifiers)] + [label(chord.code)],
            }
        )
    binds.sort(key=lambda b: (b["mod"].casefold(), b["action"].casefold(), b["device"]))
    return {
        "schema": 1,
        "profile": profile,
        "binds": binds,
        "generatedUtc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
    }


def publish(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(dir=path.parent, delete=False) as temp:
        staged = Path(temp.name)
    try:
        staged.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        staged.replace(path)
    finally:
        staged.unlink(missing_ok=True)


def export_data(vfs: Vfs, profile: str, overrides, hidden):
    """Apply saved context choices to a fresh snapshot before filtering the export."""
    result = scan(capture(vfs))
    effective = reapply(result, load_overrides(overrides))
    return payload(effective, profile, set(str(hidden or "").splitlines()))
