"""Extended Hotkey System 1.1.0, serialization v2 (Vermunds/ExtendedHotkeySystem-SE
at 9bb41a9, src/Serialization.cpp and src/Hooks_FavoritesHandler.cpp).
"""

from __future__ import annotations

import struct
from dataclasses import replace
from pathlib import Path

from ..keycodes import controlmap_to_code
from ..model import GAMEPLAY, BindStatus, CantRead, Keybind, KeyChord, ParseResult, SetIn, SourceRef
from ..parsers import controlmap
from ..parsers.skse_cosave import iter_records
from ..vfs import read_error

NAME = "Extended Hotkey System"
DLL = "SKSE/Plugins/ExtendedHotkeySystem.dll"
READS_SAVE = True
SLOTS = {f"hotkey{i}" for i in range(1, 9)}


def _records(path: Path) -> dict[bytes, memoryview]:
    """Validate EHS serialization v2. FourCCs are little endian on disk."""
    records = {}
    for tag, version, payload in iter_records(path, b"SKHE", count=3, label="EHS"):
        if version != 1 or tag in records:
            raise ValueError("unsupported or duplicate EHS record")
        records[tag] = payload
    if records.keys() != {b"SREV", b"KHBK", b"PMAV"}:
        raise ValueError("missing EHS records")
    if records[b"SREV"] != struct.pack("<I", 2):
        raise ValueError("unsupported EHS data version")
    return records


def _assignments(path: Path, owner: str, profile: str) -> list[Keybind]:
    records = _records(path)
    binds = []
    for tag, form in ((b"KHBK", "Normal"), (b"PMAV", "Vampire")):
        data = records[tag]
        (count,) = struct.unpack_from("<I", data)
        # At most one assignment per keyboard or mouse button in each form.
        if count > 247 or len(data) != 4 + count * 16:
            raise ValueError("invalid EHS assignment count")
        seen = set()
        for kind, device, mask, target in struct.iter_unpack("<4I", data[4:]):
            if kind == 1 and target < 255 and form == "Normal":
                item = f"item slot {target}"
            elif kind == 2 and target:
                item = f"spell or shout 0x{target:08X}"
            else:
                raise ValueError("invalid EHS favorite")
            # EHS 1.1 only restores keyboard and mouse entries on load.
            if device == 2:
                continue
            if device not in (0, 1):
                raise ValueError("unknown EHS device")
            code = controlmap_to_code(("keyboard", "mouse")[device], mask)
            if code is None or code in seen:
                raise ValueError("invalid or duplicate EHS key")
            seen.add(code)
            ref = SourceRef(
                "SKSE co-save",
                path.name,
                str(path),
                profile,
                SetIn.SAVE,
                None,
                None,
                str(mask),
                f"EHS/{form}/{item}",
            )
            binds.append(
                Keybind(
                    0,
                    owner,
                    f"{form} favorite · {item}",
                    GAMEPLAY,
                    True,
                    KeyChord(code),
                    BindStatus.SET_IN_GAME,
                    ref,
                )
            )
    return binds


def _favorites_slot(b: Keybind) -> bool:
    return (
        b.source.kind == controlmap.KIND
        and b.context == GAMEPLAY
        and b.action.casefold() in SLOTS
        and b.chord is not None
        and b.chord.device in ("Keyboard", "Mouse")
    )


def apply(binds: tuple[Keybind, ...], owner: str, save_path: str, profile: str) -> ParseResult:
    """Keep the control map as evidence. Only saved assignments count as EHS uses."""
    result = ParseResult()
    assignments = []
    status = BindStatus.UNCONFIRMED
    reason = "Select a save to check Favorites hotkeys"
    if save_path:
        save = Path(save_path)
        path = save.with_suffix(".skse")
        try:
            if save.suffix.casefold() != ".ess" or not save.is_file():
                raise ValueError("selected Skyrim save unavailable")
            assignments = _assignments(path, owner, profile)
        except (OSError, ValueError, struct.error) as exc:
            reason = f"Cannot verify Favorites hotkeys in {path.name}"
            result.warnings.append(f"{NAME}: {reason} ({read_error(exc)})")
        else:
            status = BindStatus.REPLACED
            reason = f"{path.name} contains {len(assignments)} saved Favorites assignments"
    if status is BindStatus.UNCONFIRMED:
        result.cant_read.append(CantRead(owner, reason, "Favorites hotkeys are unconfirmed."))
    note = f"{NAME} replaces this Favorites slot. {reason}."
    result.binds = [
        replace(b, status=status, behavior_note=note) if _favorites_slot(b) else b for b in binds
    ]
    result.binds.extend(assignments)
    return result
