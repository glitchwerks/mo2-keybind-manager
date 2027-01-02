"""Choose SkyrimNet's hotkey system using its selected-save mode flag."""

from __future__ import annotations

import struct
import zlib
from dataclasses import dataclass, replace

from ..model import BindStatus, CantRead, Keybind
from ..parsers.ess import read_save
from ..parsers.generic_saved import KIND as PAPYRUS_KIND
from ..parsers.save_keys import MemberQuery, read_typed_members, script_static_forms
from ..parsers.skse_rules import KIND as SKSE_KIND
from ..vfs import Vfs, read_error

NAME = "SkyrimNet"
DLL = "SKSE/Plugins/SkyrimNet.dll"
NATIVE_CONFIG = "SKSE/Plugins/SkyrimNet/config/Hotkey.yaml"
SCRIPT = "skynet_Library"
MODE_MEMBER = "::inGameHotkeysEnabled_var"
_PAPYRUS_MEMBERS = frozenset(
    f"::hotkey{action.casefold()}_var"
    for action in (
        "RecordSpeech",
        "TextInput",
        "ToggleGameMaster",
        "VoiceThought",
        "VoiceDialogueTransform",
        "ToggleContinuousMode",
        "ToggleWorldEventReactions",
        "VoiceDirectInput",
        "ContinueNarration",
        "ToggleWhisperMode",
        "ToggleOpenMic",
        "CaptureCrosshair",
        "GenerateDiaryBio",
        "InterruptDialogue",
        "OpenDashboard",
    )
)


def _native(binding: Keybind) -> bool:
    return (
        binding.source.kind == SKSE_KIND
        and binding.source.vfs_path.casefold() == NATIVE_CONFIG.casefold()
    )


def _papyrus(binding: Keybind) -> bool:
    """Only the named MCM keymaps backed by SkyrimNet's mode-controlled library."""
    if binding.source.kind != PAPYRUS_KIND or not binding.source.setting.casefold().startswith(
        "papyrus:skynet_mcmscript:"
    ):
        return False
    for layer in binding.layers:
        if layer.kind == "Saved value locator":
            parts = layer.raw_value.casefold().split(" / ")
            if (
                len(parts) == 6
                and parts[0] == "ess_member"
                and parts[3] == SCRIPT.casefold()
                and parts[4] in _PAPYRUS_MEMBERS
                and parts[5] in ("", "none")
            ):
                return True
    return False


@dataclass(frozen=True)
class Mode:
    owner: str
    papyrus_enabled: bool | None
    reason: str = ""

    def generic_existing(self, binds: list[Keybind]) -> list[Keybind]:
        """Allow saved declarations to resolve even when native labels match."""
        return [b for b in binds if not _native(b)]

    def select(
        self, binds: list[Keybind], cant_read: list[CantRead]
    ) -> tuple[list[Keybind], list[CantRead]]:
        """Keep active assignments, or show unconfirmed evidence if mode is unknown."""
        selected = []
        mode_rows = []
        papyrus_owners = {self.owner}
        for binding in binds:
            native = _native(binding)
            papyrus = _papyrus(binding)
            if papyrus:
                papyrus_owners.add(binding.mod)
            if not (native or papyrus):
                selected.append(binding)
                continue
            if self.papyrus_enabled is None:
                mode_rows.append(binding)
                note = f"{binding.behavior_note} {self.reason}".strip()
                selected.append(replace(binding, status=BindStatus.UNCONFIRMED, behavior_note=note))
            elif native != self.papyrus_enabled:
                mode_rows.append(binding)
                selected.append(binding)

        if self.papyrus_enabled is False:
            # Do not report inactive keymaps as recovered active controls. Other
            # MCM controls may still exist and remain unverified.
            cant_read = [
                replace(
                    c,
                    reason="SkyrimNet native mode: optional Papyrus hotkeys are inactive; other MCM controls are unverified.",
                    partial=bool(mode_rows),
                )
                if c.mod in papyrus_owners and c.reason.startswith("plain SkyUI MCM:")
                else c
                for c in cant_read
            ]

        reason = self.reason
        if self.papyrus_enabled is False and not mode_rows:
            reason = "Native hotkeys enabled in the selected save; Hotkey.yaml is unavailable or unreadable."
        elif self.papyrus_enabled is True and not mode_rows:
            reason = "In-game hotkeys enabled in the selected save; saved keymaps could not be recovered."
        if reason:
            cant_read.append(CantRead(self.owner, reason, partial=bool(mode_rows)))
        return selected, cant_read


def detect(vfs: Vfs, save_path: str, warnings: list[str]) -> Mode | None:
    """Detect the winning native plugin and resolve its load-time setting."""
    try:
        copies = vfs.origins(DLL)
    except (OSError, ValueError) as exc:
        warnings.append(f"{NAME}: detection failed ({read_error(exc)})")
        return None
    if not copies:
        return None
    owner = copies[0].origin
    if not save_path:
        return Mode(owner, None, "Select a save to establish SkyrimNet's active hotkey mode.")
    try:
        save = read_save(save_path)
        forms = script_static_forms(save, (SCRIPT,))[SCRIPT]
        if len(forms) != 1:
            return Mode(
                owner, None, "SkyrimNet's saved hotkey mode has no unique script attachment."
            )
        query = MemberQuery(forms[0], SCRIPT, SCRIPT, MODE_MEMBER, value_type="Bool")
        value = read_typed_members(save, (query,))[query]
        if value.reason is None and value.value in (0, 1):
            return Mode(owner, bool(value.value))
    except (OSError, ValueError, struct.error, zlib.error) as exc:
        warnings.append(f"{NAME}: cannot read saved hotkey mode ({read_error(exc)})")
    return Mode(owner, None, "SkyrimNet's saved hotkey mode could not be verified.")
