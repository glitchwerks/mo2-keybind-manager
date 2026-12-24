"""Plain data classes shared by the parsers, the conflict engine and the UI.

Everything here is Qt-free and frozen where it crosses threads, so a
ScanResult can be emitted from the worker in one signal and compared with ==
in tests.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum

GAMEPLAY = "Gameplay"
GLOBAL = "Global"  # active in every context (ENB, ReShade); matched against all


class SetIn(Enum):
    """Where the value the game uses was read from."""

    MOD_DEFAULT = "Mod default"          # MCM/Config/<Mod>/... shipped default
    PLUGIN_DEFAULT = "Plugin default"    # initial value on a Papyrus script
    SAVE = "Save game"                   # selected Skyrim ESS or its SKSE co-save
    MOD_FILE = "Mod file"                # any other file inside a mod folder
    OVERWRITE = "Overwrite"              # MO2's Overwrite folder (MCM user files)
    GAME_DEFAULT = "Game default"        # bundled vanilla controlmap table
    GAME_ROOT = "Game root"              # the game folder (enblocal.ini, ReShade.ini)
    CUSTOM_INGAME = "Custom (in-game)"   # ControlMap_Custom.txt


class BindStatus(Enum):
    """Whether a bind is live, pending, or not bound at all."""

    SET_IN_GAME = "Set in game"                   # user file has a value
    REPLACED = "Replaced"                         # another handler supplies the live bindings
    UNCONFIRMED = "Unconfirmed"                   # handler lacks usable assignment data
    PLUGIN_DEFAULT = "Active key unknown"         # excluded from confirmed counts
    DEFAULT = "Default, not yet saved in game"    # only the mod's default exists
    NO_KEY = "No key yet"                         # declared, never registered
    UNBOUND = "Unbound"                           # user cleared it (-1, 0, 0xff)
    SAME_AS_GAME = "Uses a game control's key"    # e.g. Sleep in Bed -1 = the Wait key

    @property
    def counts(self) -> bool:
        """True when the bind enters the conflict engine."""
        return self in (BindStatus.SET_IN_GAME, BindStatus.DEFAULT)


class Severity(Enum):
    """Finding levels, highest first (the order the UI ranks row icons by)."""

    CONFLICT = 1
    OVERLAP = 2
    MODIFIER_WARNING = 3
    UNPAIRED = 4
    SAME_MOD = 5   # a would-be Conflict where every bind has the same owner
    ASSUMED = 6    # depends on a plugin default, never a confirmed finding


@dataclass(frozen=True)
class KeyChord:
    code: int                                  # Papyrus code; kb 1-237, mouse 256-265, pad 266-281
    modifiers: frozenset[int] = frozenset()    # Papyrus codes, e.g. {42} = LShift

    @property
    def device(self) -> str:
        from .keycodes import device_of
        return device_of(self.code)


@dataclass(frozen=True)
class SourceRef:
    kind: str           # parser name: "MCM hotkey", "MCM keymap", "controlmap.txt"
    vfs_path: str       # MCM/Settings/keybinds.json
    real_path: str      # D:/Modding/.../overwrite/MCM/Settings/keybinds.json
    origin: str         # mod name, "Overwrite" or "Game default"
    set_in: SetIn
    line: int | None    # 1-based
    column: int | None  # 1-based, where the value starts (for later edits)
    raw_value: str      # value exactly as written: "34", "42,29", "0x21"
    setting: str        # "uTargetLockKey:Keys", "keybinds[ToggleHUD]", "Gameplay/Jump/keyboard"

    @property
    def can_open(self) -> bool:
        """Only offer the text editor for sources it can display."""
        return bool(self.real_path) and self.set_in not in (
            SetIn.PLUGIN_DEFAULT, SetIn.SAVE)


@dataclass(frozen=True)
class Keybind:
    id: int
    mod: str                         # owner: the mod that declares the bind
    action: str
    context: str                     # "Gameplay" when assumed
    context_known: bool
    chord: KeyChord | None           # None = unbound, or unpaired modifier
    status: BindStatus
    source: SourceRef                # where the winning value was read
    layers: tuple[SourceRef, ...] = ()        # overridden copies / defaults
    unpaired_modifier: int | None = None      # set only for Unpaired rows
    can_store_modifier: bool = False          # False for MCM hotkeys and controlmap
    override: str = ""               # "" | "bind" | "mod": who set the context, when the user did
    detected_context: str = ""       # the context before the override (only when override is set)
    detected_known: bool = False     # whether that context was known (only when override is set)
    behavior_note: str = ""          # why a source mapping no longer counts

    @property
    def stable_key(self) -> str:
        """Survives rescans; used by the future ignore list."""
        return f"{self.mod}|{self.source.setting}"

    @property
    def counts(self) -> bool:
        return self.chord is not None and self.status.counts


@dataclass(frozen=True)
class Finding:
    severity: Severity
    bind_ids: tuple[int, ...]
    summary: str                     # "LShift + G overlaps bare G"
    ignored: bool = False


@dataclass(frozen=True)
class CantRead:
    """A mod whose binds exist but cannot be read from files."""

    mod: str
    reason: str
    picker_note: str = ""


@dataclass
class ParseResult:
    binds: list[Keybind] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    cant_read: list[CantRead] = field(default_factory=list)


@dataclass
class ScanResult:
    binds: list[Keybind]
    findings: list[Finding]
    by_bind: dict[int, list[Finding]]
    warnings: list[str] = field(default_factory=list)
    cant_read: list[CantRead] = field(default_factory=list)
    skipped: dict[str, int] = field(default_factory=dict)   # library mod -> binds skipped
