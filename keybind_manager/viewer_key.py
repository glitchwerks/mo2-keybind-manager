"""Read and explicitly update Magelight's shared viewer hotkey override."""
from __future__ import annotations

import json
import logging
from dataclasses import dataclass
from pathlib import Path

from .keycodes import DIK_NAMES, chord_label, name_to_code
from .viewer import MANIFEST, publish

VIEW = "KeybindManager/viewer"
DEFAULT = 0x57  # F11 in the companion manifest
PAGE_UP = 0xC9
# Magelight.json launcher.padChord names (Magelight's TROUBLESHOOTING.md).
PAD_CONTROLS = (
    "start", "back", "leftShoulder", "rightShoulder", "leftThumb", "rightThumb",
    "south", "east", "west", "north", "dpadUp", "dpadDown", "dpadLeft", "dpadRight",
    "leftTrigger", "rightTrigger",
)


def settings_paths(organizer):
    """Keep the main dialog available even if MO2 cannot locate Magelight settings."""
    try:
        if not organizer.getFileOrigins(MANIFEST):
            return None
        docs = Path(organizer.managedGame().documentsDirectory().absolutePath())
        fallback = organizer.resolvePath("SKSE/Plugins/Magelight/Magelight.json")
        if docs.is_absolute():
            return docs / "SKSE/Magelight.json", Path(fallback) if fallback else None
    except Exception:
        logging.getLogger(__name__).warning("Cannot locate viewer settings", exc_info=True)
    return None


def _code(value):
    if isinstance(value, str):
        aliases = {"minus": "-", "equals": "=", "backslash": "\\"}
        value = name_to_code(aliases.get(value.casefold(), value))
    if type(value) is int and 0 <= value <= 237:
        return value
    return None


def uses(binds, code):
    """Check the whole scan, including modified chords and hidden contexts."""
    return sorted({
        f"{chord_label(b.chord.code, b.chord.modifiers)}  ·  {b.mod} — {b.action} ({b.context})"
        for b in binds if b.counts and (b.chord.code == code or code in b.chord.modifiers)
    }, key=str.casefold)


def _can_open_with_gamepad(gamepad, chord):
    enabled = gamepad.get("enabled", True) if isinstance(gamepad, dict) else gamepad
    return (enabled is True and isinstance(chord, dict)
            and chord.get("modifier") in PAD_CONTROLS and chord.get("button") in PAD_CONTROLS)


@dataclass
class Settings:
    path: Path
    fallback: Path | None
    data: dict
    key: int

    def blocked(self, code):
        toggle = _code(self.data.get("toggleKey", PAGE_UP))
        if code == 0:
            launcher = self.data.get("launcher", {})
            options = launcher if isinstance(launcher, dict) else {}
            hidden = options.get("hide")
            if (launcher is False or options.get("enabled") is False
                    or (isinstance(hidden, list) and VIEW in hidden)):
                return "Enable the Magelight launcher before turning off the viewer key."
            if not toggle and not _can_open_with_gamepad(self.data.get("gamepad", True),
                                                        options.get("padChord")):
                return "Set a launcher key or a valid chord with gamepad input enabled first."
            return ""
        if code == toggle:
            return "This key opens the Magelight launcher. Choose another key."
        for name, value in self.data.get("hotkeys", {}).items():
            if name != VIEW and _code(value) == code:
                return f"Magelight already assigns this key to {name}."
        if code not in DIK_NAMES or code == 1:
            return "Choose a keyboard key other than Escape."
        return ""

    def save(self, code):
        error = self.blocked(code)
        if error:
            raise ValueError(error)
        if load(self.path, self.fallback).data != self.data:
            raise ValueError("Magelight settings changed. Reopen the picker and try again.")
        hotkeys = {**self.data.get("hotkeys", {}), VIEW: code}
        publish(self.path, {**self.data, "hotkeys": hotkeys})


def load(path, fallback=None):
    """Magelight uses its Data copy only in the absence of a Documents copy."""
    source = path if path.exists() else fallback
    data = json.loads(source.read_text(encoding="utf-8-sig")) if source else {}
    if not isinstance(data, dict) or not isinstance(data.get("hotkeys", {}), dict):
        raise ValueError("Invalid Magelight settings. Expected a JSON object with optional hotkeys.")
    key = _code(data.get("hotkeys", {}).get(VIEW, DEFAULT))
    if key is None:
        raise ValueError("Unrecognized viewer key in Magelight.json.")
    return Settings(path, fallback, data, key)
