"""What the dialog shows, computed from a ScanResult without Qt.

The Qt model only paints what these functions return: which finding marks a
row, which rows a filter keeps, how rows group and sort, and the detail
pane's text. Keeping it here lets plain unittest cover the dialog's logic.
"""

from __future__ import annotations

import dataclasses
from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass, field

from . import conflicts, query
from .keycodes import label
from .model import GAMEPLAY, GLOBAL, BindStatus, Finding, Keybind, ScanResult, SetIn, Severity
from .scanner import Overrides

DEVICES = ("Keyboard", "Mouse", "Gamepad")
GROUPINGS = ("Key", "Mod", "None")
MODIFIER_CHOICES = ("Shift", "Ctrl", "Alt", "None")
KEYS_LABEL_MAX_KEYS = 3  # groups and keys named on the Keys button, then "+N more"
COLUMNS = ("", "Key", "Mod", "Action", "Context", "Source", "Set in", "")
SORTABLE = {1: "key", 2: "mod", 3: "action", 4: "context", 5: "source", 6: "set_in"}

# The kinds currently emitted for winning bindings, even before a save is selected.
SOURCE_CHOICES = frozenset(
    {
        "ENB",
        "ReShade",
        "controlmap.txt",
        "MCM hotkey",
        "MCM keymap",
        "MCM saved keymap",
        "SKSE plugin",
        "Quest script",
        "Skyrim save",
        "SKSE co-save",
        "Papyrus keymap",
        "Papyrus JSON keymap",
    }
)
FILE_DISK = "File/Disk"
_DISK_SET_INS = frozenset(
    {
        SetIn.MOD_DEFAULT,
        SetIn.PLUGIN_DEFAULT,
        SetIn.MOD_FILE,
        SetIn.OVERWRITE,
        SetIn.GAME_DEFAULT,
        SetIn.GAME_ROOT,
        SetIn.CUSTOM_INGAME,
        SetIn.SCRIPT_DECLARATION,
    }
)
# Script declarations currently occur only as provenance layers. Add the choice if a
# future winning row actually uses that provenance, or if a selection is restored.
SET_IN_CHOICES = frozenset(
    {provenance.value for provenance in _DISK_SET_INS - {SetIn.SCRIPT_DECLARATION}}
    | {SetIn.SAVE.value, FILE_DISK}
)

# Shown by "Conflicts only"; Same mod notes are left out, as the plan says.
WARNINGS = (
    Severity.CONFLICT,
    Severity.OVERLAP,
    Severity.MODIFIER_WARNING,
    Severity.UNPAIRED,
    Severity.ASSUMED,
)
UNPAIRED_GROUP = "Unpaired modifiers"
UNBOUND_GROUP = "Unbound"
NO_MODIFIER = {
    "MCM hotkey": "none (MCM Helper hotkeys can't store one)",
    "controlmap.txt": "none (controlmap has no modifiers)",
}


ALL_CONTEXTS = "All"

SIDEBAR_MIN, SIDEBAR_DEFAULT, SIDEBAR_MAX = 140, 190, 400


def clamp_sidebar_width(width: int) -> int:
    """Keep a sidebar width between SIDEBAR_MIN and SIDEBAR_MAX."""
    return max(SIDEBAR_MIN, min(SIDEBAR_MAX, width))


def sidebar_toggle_arrow(collapsed: bool) -> str:
    """Which way the sidebar handle's arrow points: where a click moves the edge."""
    return "right" if collapsed else "left"


def sidebar_toggle_tip(collapsed: bool) -> str:
    """The sidebar handle's tooltip and accessible name: what a click does."""
    return "Show sidebar" if collapsed else "Hide sidebar"


@dataclass(frozen=True)
class TreeRow:
    """One row of the context sidebar: the All row, a context, or a mod under one."""

    kind: str  # "all", "context" or "mod"
    context: str  # ALL_CONTEXTS for the All row
    mod: str | None  # None unless kind == "mod"
    binds: int
    conflicts: int  # binds in Conflict; 0 for a hidden context
    hidden: bool = False

    @property
    def key(self) -> tuple[str, str | None]:
        return (self.context, self.mod)


Key = tuple[str, "str | None"]
ALL_KEY: Key = (ALL_CONTEXTS, None)


def build_tree(
    result: ScanResult, hidden, hidden_mods=(), *, shown: ScanResult | None = None
) -> list[TreeRow]:
    """All, then Global, Gameplay and the rest by name, each followed by its mods.

    Hidden contexts stay dimmed for restoration. Hidden mods are managed on
    their own tab. Conflict counts come from the visible scan.
    """
    hidden = set(hidden)
    if shown is None:
        shown = visible(result, hidden, hidden_mods)
    in_conflict = {b.id for b in shown.binds if row_severity(b, shown) is Severity.CONFLICT}
    per_context: dict[str, dict[str, list[Keybind]]] = {}
    for b in result.binds:
        if b.mod in hidden_mods:
            continue
        per_context.setdefault(b.context, {}).setdefault(b.mod, []).append(b)

    def n_conflicts(binds):
        return sum(b.id in in_conflict for b in binds)

    rows = [TreeRow("all", ALL_CONTEXTS, None, len(shown.binds), n_conflicts(shown.binds))]
    for ctx in sorted(per_context, key=lambda c: (c != GLOBAL, c != GAMEPLAY, c.casefold())):
        mods = per_context[ctx]
        every = [b for binds in mods.values() for b in binds]
        gone = ctx in hidden
        rows.append(TreeRow("context", ctx, None, len(every), n_conflicts(every), gone))
        for mod in sorted(mods, key=str.casefold):
            rows.append(TreeRow("mod", ctx, mod, len(mods[mod]), n_conflicts(mods[mod]), gone))
    return rows


@dataclass(frozen=True)
class Selection:
    """What the sidebar selects: whole contexts and individual (context, mod) pairs.

    A whole context is kept by name so a mod a rescan adds to it shows without
    reselecting. Both empty means All.
    """

    wholes: frozenset[str]
    mods: frozenset[tuple[str, str]]


EMPTY_SELECTION = Selection(frozenset(), frozenset())


def _mods_of(tree, context: str) -> list[str]:
    return [r.mod for r in tree if r.kind == "mod" and r.context == context]


def _visible_order(tree, collapsed) -> list[TreeRow]:
    """Rows a click can land on, in tree order: no All, hidden or collapsed rows."""
    return [
        r
        for r in tree
        if r.kind != "all" and not r.hidden and not (r.kind == "mod" and r.context in collapsed)
    ]


def click(
    selection: Selection,
    anchor: Key | None,
    clicked: Key,
    tree,
    *,
    ctrl: bool = False,
    shift: bool = False,
    collapsed=(),
) -> tuple[Selection, Key | None]:
    """The (selection, anchor) after a click on ``clicked``.

    Plain click replaces the selection; ctrl toggles a mod or a whole context;
    shift selects the rows between the anchor and the click, in tree order,
    skipping collapsed groups. All clears it. A hidden row changes nothing.
    """
    if clicked == ALL_KEY:
        return EMPTY_SELECTION, None
    ctx, mod = clicked
    if any(r.hidden and r.context == ctx for r in tree):
        return selection, anchor
    if shift and anchor is not None:
        collapsed = set(collapsed)
        rows = _visible_order(tree, collapsed)
        keys = [r.key for r in rows]
        if anchor in keys and clicked in keys:
            lo, hi = sorted((keys.index(anchor), keys.index(clicked)))
            picked: set[tuple[str, str]] = set()
            for r in rows[lo : hi + 1]:
                if r.kind == "mod":
                    picked.add((r.context, r.mod))
                elif r.context not in collapsed:  # a collapsed group's mods are skipped
                    picked.update((r.context, m) for m in _mods_of(tree, r.context))
            return Selection(frozenset(), frozenset(picked)), anchor
    if ctrl:
        return _toggle(selection, ctx, mod, tree), clicked
    if mod is None:
        return Selection(frozenset({ctx}), frozenset()), clicked
    return Selection(frozenset(), frozenset({(ctx, mod)})), clicked


def _toggle(selection: Selection, ctx: str, mod: str | None, tree) -> Selection:
    wholes, mods = set(selection.wholes), set(selection.mods)
    if mod is None:
        if context_state(selection, tree, ctx) == "whole":
            wholes.discard(ctx)
            mods = {m for m in mods if m[0] != ctx}
        else:
            wholes.add(ctx)
            mods = {m for m in mods if m[0] != ctx}  # the whole subsumes them
    elif ctx in wholes:  # one mod out of a whole context
        wholes.discard(ctx)
        mods |= {(ctx, m) for m in _mods_of(tree, ctx) if m != mod}
    elif (ctx, mod) in mods:
        mods.discard((ctx, mod))
    else:
        mods.add((ctx, mod))
    return Selection(frozenset(wholes), frozenset(mods))


def context_state(selection: Selection, tree, context: str) -> str:
    """ "whole", "partial" or "none" for a context row."""
    picked, total = partial_count(selection, tree, context)
    if context in selection.wholes or (total and picked == total):
        return "whole"
    return "partial" if picked else "none"


def partial_count(selection: Selection, tree, context: str) -> tuple[int, int]:
    """(selected mods, all mods) of a context, for the "1/2" count."""
    mods = _mods_of(tree, context)
    if context in selection.wholes:
        return len(mods), len(mods)
    return sum((context, m) in selection.mods for m in mods), len(mods)


def hide_context(selection: Selection, context: str) -> Selection:
    """The selection without a context that was just hidden."""
    return Selection(
        selection.wholes - {context}, frozenset(m for m in selection.mods if m[0] != context)
    )


def reconcile(selection: Selection, tree) -> Selection:
    """Keep what still exists after a rescan; nothing left means All."""
    contexts = {r.context for r in tree if r.kind == "context"}
    pairs = {(r.context, r.mod) for r in tree if r.kind == "mod"}
    return Selection(
        frozenset(c for c in selection.wholes if c in contexts),
        frozenset(m for m in selection.mods if m in pairs),
    )


def in_selection(b: Keybind, selection: Selection, hidden) -> bool:
    """Whether the table shows this bind for the selection.

    The selection's own binds, plus every Global bind while Global is shown and
    the selection reaches beyond Global; Global alone shows only what it picked.
    """
    if not selection.wholes and not selection.mods:
        return True
    if b.context in selection.wholes or (b.context, b.mod) in selection.mods:
        return True
    return b.context == GLOBAL and adds_global(selection, hidden)


def adds_global(selection: Selection, hidden) -> bool:
    """Whether Global binds join the table beyond what the selection itself picks."""
    if GLOBAL in set(hidden):
        return False
    return any(c != GLOBAL for c in selection.wholes) or any(c != GLOBAL for c, _ in selection.mods)


SUMMARY_ITEMS = 3


def selection_summary(selection: Selection, shown: int, tree, global_added: bool = False) -> str:
    """ "Showing 7 · Gameplay (all mods) · Menu Mode: Alpha, Zed" for the footer.

    global_added appends "+ Global", never folded into "+N more".
    """
    if not selection.wholes and not selection.mods:
        return f"Showing {_plural(shown, 'bind')}"
    items = []
    for r in tree:
        if r.kind != "context":
            continue
        if r.context in selection.wholes:
            items.append(f"{r.context} (all mods)")
        else:
            picked = [m for m in _mods_of(tree, r.context) if (r.context, m) in selection.mods]
            if picked:
                names = picked[:SUMMARY_ITEMS]
                if len(picked) > SUMMARY_ITEMS:
                    names.append(f"+{len(picked) - SUMMARY_ITEMS} more")
                items.append(f"{r.context}: {', '.join(names)}")
    if len(items) > SUMMARY_ITEMS:
        items = items[:SUMMARY_ITEMS] + [f"+{len(items) - SUMMARY_ITEMS} more"]
    if global_added:
        items.append("+ Global")
    return " · ".join([f"Showing {shown}"] + items)


def hidden_text(n: int) -> str:
    """The footer's hidden count; blank when nothing is hidden."""
    return f"{_plural(n, 'context')} hidden" if n else ""


def visible(
    result: ScanResult, hidden, hidden_mods=(), *, assume_defaults: bool = False
) -> ScanResult:
    """Remove hidden contexts and mods before either conflict pass."""
    binds = [b for b in result.binds if b.context not in hidden and b.mod not in hidden_mods]
    if len(binds) != len(result.binds):
        findings = conflicts.find(binds)
        result = dataclasses.replace(
            result, binds=binds, findings=findings, by_bind=conflicts.by_bind(findings)
        )
    return with_assumed_defaults(result) if assume_defaults else result


def with_assumed_defaults(result: ScanResult) -> ScanResult:
    """Supplement the visible scan without changing a binding or confirmed group."""
    defaults = {b.id: b for b in result.binds if b.status is BindStatus.PLUGIN_DEFAULT and b.chord}
    if not defaults:
        return result
    findings = list(result.findings)
    by_id = {b.id: b for b in result.binds}
    for f in conflicts.find(result.binds, include_defaults=True):
        if f.severity not in (Severity.CONFLICT, Severity.OVERLAP):
            continue
        if defaults.keys().isdisjoint(f.bind_ids):
            continue
        members = ", ".join(
            f"{by_id[i].mod} · {by_id[i].action}" + (" (default)" if i in defaults else "")
            for i in f.bind_ids
        )
        text = f"Assumed {f.severity.name.lower()} — {f.summary}. {members}"
        findings.append(Finding(Severity.ASSUMED, f.bind_ids, text))
    return dataclasses.replace(result, findings=findings, by_bind=conflicts.by_bind(findings))


def is_combo(b: Keybind) -> bool:
    return b.chord is not None and bool(b.chord.modifiers)


def marks(b: Keybind, result: ScanResult) -> list[Finding]:
    """The findings that mark this row, highest first.

    As in the mockup, an Overlap marks the combo, not the bare key it
    shadows, and a Modifier warning marks the bare key, not the combos
    that hold it.
    """
    out = []
    for f in result.by_bind.get(b.id, ()):
        if f.ignored:
            continue
        if f.severity is Severity.OVERLAP and not is_combo(b):
            continue
        if f.severity is Severity.MODIFIER_WARNING and (is_combo(b) or b.chord is None):
            continue
        out.append(f)
    return sorted(out, key=lambda f: f.severity.value)


def row_severity(b: Keybind, result: ScanResult) -> Severity | None:
    found = marks(b, result)
    return found[0].severity if found else None


def key_parts(b: Keybind) -> tuple[list[str], str]:
    """(modifier labels, key label) for the key caps."""
    if b.chord is not None:
        return [label(m) for m in sorted(b.chord.modifiers)], label(b.chord.code)
    if b.unpaired_modifier is not None:
        return [label(b.unpaired_modifier)], "?"
    return [], "—"


def _spans(*pairs: tuple[int, int]) -> list[int]:
    return [c for lo, hi in pairs for c in range(lo, hi + 1)]


# Key group of each code (DIK scan codes, then mouse and gamepad), by code, never by label:
# printable labels depend on the keyboard layout and a gamepad A shares the letter's label.
_GROUP_CODES = {
    "Letters": _spans((0x10, 0x19), (0x1E, 0x26), (0x2C, 0x32)),
    "Numbers": _spans((0x02, 0x0B)),
    "Symbols": _spans(
        (0x0C, 0x0D),
        (0x1A, 0x1B),
        (0x27, 0x29),
        (0x2B, 0x2B),
        (0x33, 0x35),
        (0x56, 0x56),
        (0x7D, 0x7D),
        (0x91, 0x93),
    ),
    "Function": _spans((0x3B, 0x44), (0x57, 0x58), (0x64, 0x66)),
    "Navigation": _spans((0xC7, 0xC9), (0xCB, 0xCB), (0xCD, 0xCD), (0xCF, 0xD3)),
    "Editing": [0x01, 0x0E, 0x0F, 0x1C, 0x39, 0x3A],
    "Numpad": _spans(
        (0x37, 0x37),
        (0x45, 0x45),
        (0x47, 0x53),
        (0x8D, 0x8D),
        (0x9C, 0x9C),
        (0xB3, 0xB3),
        (0xB5, 0xB5),
    ),
    "Modifier keys": [0x1D, 0x2A, 0x36, 0x38, 0x9D, 0xB8, 0xDB, 0xDC],
    "Media & system": _spans(
        (0x46, 0x46),
        (0x90, 0x90),
        (0x95, 0x95),
        (0x99, 0x99),
        (0xA0, 0xA2),
        (0xA4, 0xA4),
        (0xAE, 0xAE),
        (0xB0, 0xB0),
        (0xB2, 0xB2),
        (0xB7, 0xB7),
        (0xC5, 0xC5),
        (0xDD, 0xDF),
        (0xE3, 0xE3),
        (0xE5, 0xED),
    ),
    "Mouse": _spans((256, 265)),
    "Gamepad": _spans((266, 281)),
}
KEY_GROUPS = (*_GROUP_CODES, "Other")
_CODE_GROUP = {code: g for g, codes in _GROUP_CODES.items() for code in codes}


def key_group(b: Keybind) -> str:
    """The Keys popup group of a bind's key; an unpaired modifier is a Modifier key."""
    if b.chord is not None:
        return _CODE_GROUP.get(b.chord.code, "Other")
    return "Modifier keys" if b.unpaired_modifier is not None else "Other"


def key_text(b: Keybind) -> str:
    mods, key = key_parts(b)
    return " + ".join(mods + [key])


def code_text(b: Keybind) -> str:
    if b.chord is not None:
        return str(b.chord.code)
    if b.unpaired_modifier is not None:
        return "unpaired modifier"
    return b.status.value.casefold() if b.status is not BindStatus.UNBOUND else "unbound"


def device(b: Keybind) -> str | None:
    """Keyboard, Mouse or Gamepad; None for a bind with no key."""
    if b.chord is not None:
        return b.chord.device
    return "Keyboard" if b.unpaired_modifier is not None else None


def set_in_text(b: Keybind) -> str:
    """The Set in badge: where the value was read, or why there is none."""
    if b.status in (BindStatus.UNCONFIRMED, BindStatus.REPLACED):
        return b.status.value
    if b.status is BindStatus.PLUGIN_DEFAULT:
        return b.source.set_in.value
    if b.unpaired_modifier is not None:
        return "Unpaired"
    if b.chord is None:
        return b.status.value if b.status is not BindStatus.SAME_AS_GAME else "Game control"
    return b.source.set_in.value


def context_text(b: Keybind) -> str:
    if b.override:
        return f"{b.context} (set by you)"
    return b.context if b.context_known else f"{b.context} (assumed)"


def detected_label(b: Keybind) -> str:
    """The context the rules found for the bind, ignoring any override."""
    context, known = (
        (b.detected_context, b.detected_known) if b.override else (b.context, b.context_known)
    )
    return context if known else f"{context} (assumed)"


def detected_text(b: Keybind) -> str:
    """The detected context of an overridden bind, else empty."""
    return detected_label(b) if b.override else ""


def override_label(b: Keybind) -> str:
    """The detail pane dropdown's current text; empty when not overridden."""
    if b.override == "mod":
        return f"{b.context} (set by you, mod)"
    return b.context if b.override else ""


def context_tip(b: Keybind) -> str:
    """Tooltip of the Context cell."""
    if b.override:
        return f"Set by you. Detected: {detected_label(b)}."
    return (
        "" if b.context_known else "Mod files don't record where a key works; Gameplay is assumed."
    )


def context_choices(binds: list[Keybind]) -> list[str]:
    """Global first, then every context in the scan (detected or set) A to Z."""
    found = {c for b in binds for c in (b.context, b.detected_context) if c}
    return ["Global"] + sorted(found - {"Global"}, key=str.casefold)


def modifier_note(b: Keybind, result: ScanResult) -> str:
    """Second line under a bare key that other binds hold as a modifier."""
    for f in marks(b, result):
        if f.severity is Severity.MODIFIER_WARNING:
            n = len(f.bind_ids) - 1
            return f"Also modifier in {n} combo{'s' * (n != 1)}"
    return ""


def modifier_users(b: Keybind, result: ScanResult) -> list[Keybind]:
    """The combos that hold this bare bind's key as a modifier (its Modifier warning)."""
    warnings = [f for f in marks(b, result) if f.severity is Severity.MODIFIER_WARNING]
    if not warnings:  # most rows: no index to build (rebuild calls this per row)
        return []
    by_id = {x.id: x for x in result.binds}
    out, seen = [], {b.id}
    for f in warnings:
        for i in f.bind_ids:
            if i not in seen and i in by_id:
                seen.add(i)
                out.append(by_id[i])
    return out


def user_line(o: Keybind) -> str:
    """ "LShift + RB · One Click Power Attack NG · Key (DualAttack) · Gameplay"."""
    return f"{key_text(o)} · {o.mod} · {o.action} · {context_text(o)}"


def modifier_tip(b: Keybind, result: ScanResult) -> str:
    """Tooltip for the Modifier warning line: every combo that uses this key."""
    users = modifier_users(b, result)
    if not users:
        return ""
    return "Also the modifier in:\n" + "\n".join(user_line(o) for o in users)


def modifier_names(b: Keybind) -> frozenset[str]:
    """The bind's modifiers as "shift", "ctrl", "alt"; left and right fold together."""
    return frozenset(query.modifier_name(m) for m in key_parts(b)[0])


def query_fields(b: Keybind) -> query.Fields:
    mods, key = key_parts(b)
    return query.Fields(
        key, tuple(mods), b.mod, b.action, search_text(b), b.source.kind, b.source.set_in.value
    )


def search_text(b: Keybind) -> str:
    return " ".join((key_text(b), b.mod, b.action)).casefold()


def cell_text(b: Keybind, column: str) -> str:
    """A column's text for a bind, as the table shows it."""
    if column == "key":
        return key_text(b)
    if column == "mod":
        return b.mod
    if column == "action":
        return b.action
    if column == "context":
        return context_text(b)
    if column == "source":
        return b.source.kind
    return set_in_text(b)


@dataclass(frozen=True)
class Filter:
    text: str = ""
    devices: frozenset[str] = frozenset()
    conflicts_only: bool = False
    # Keys popup: modifiers are all required ("none" alone means no modifier); keys are
    # bare key labels as key_parts returns them, any one of which passes.
    modifiers: frozenset[str] = frozenset()
    keys: frozenset[str] = frozenset()
    # Key group names (KEY_GROUPS); a bind in any checked group passes, ORed with ``keys``.
    key_groups: frozenset[str] = frozenset()
    summary_ids: frozenset[int] | None = None
    sources: frozenset[str] = frozenset()
    set_ins: frozenset[str] = frozenset()
    # ``text`` parsed once here, not per bind; a bad one is in ``error`` and accepts all.
    parsed: query.Query = field(init=False, repr=False, compare=False)

    def __post_init__(self) -> None:
        object.__setattr__(self, "parsed", query.parse(self.text))

    @property
    def error(self) -> query.ParseError | None:
        return self.parsed.error

    def accepts(self, b: Keybind, result: ScanResult) -> bool:
        if self.sources and b.source.kind not in self.sources:
            return False
        if (
            self.set_ins
            and b.source.set_in.value not in self.set_ins
            and not (FILE_DISK in self.set_ins and b.source.set_in in _DISK_SET_INS)
        ):
            return False
        if self.summary_ids is not None and b.id not in self.summary_ids:
            return False
        if self.devices and device(b) not in self.devices:
            return False
        if (
            (self.keys or self.key_groups)
            and key_parts(b)[1] not in self.keys
            and key_group(b) not in self.key_groups
        ):
            return False
        if self.conflicts_only and row_severity(b, result) not in WARNINGS:
            return False
        if self.modifiers:
            want = {m.casefold() for m in self.modifiers}
            have = modifier_names(b)
            if not (not have if query.NONE in want else want <= have):
                return False
        return not self.parsed.active or self.parsed.matches(query_fields(b))


def device_counts(
    binds: Iterable[Keybind], flt: Filter, result: ScanResult
) -> list[tuple[str, int]]:
    """Count the three devices under every other facet, retaining zero counts."""
    others = dataclasses.replace(flt, devices=frozenset())
    counts = Counter(device(b) for b in binds if others.accepts(b, result))
    return [(name, counts[name]) for name in DEVICES]


def source_counts(binds, flt: Filter, result: ScanResult) -> list[tuple[str, int]]:
    """Supported, observed and checked source kinds, counted under every other facet."""
    others = dataclasses.replace(flt, sources=frozenset())
    counts = Counter(b.source.kind for b in binds if others.accepts(b, result))
    choices = SOURCE_CHOICES | flt.sources | {b.source.kind for b in result.binds}
    for value in choices:
        counts.setdefault(value, 0)
    return sorted(counts.items(), key=lambda item: item[0].casefold())


def set_in_counts(binds, flt: Filter, result: ScanResult) -> list[tuple[str, int]]:
    """Winning provenance counts and the overlapping File/Disk total under other facets."""
    others = dataclasses.replace(flt, set_ins=frozenset())
    counts = Counter(b.source.set_in.value for b in binds if others.accepts(b, result))
    counts[FILE_DISK] = sum(counts[provenance.value] for provenance in _DISK_SET_INS)
    choices = SET_IN_CHOICES | flt.set_ins | {b.source.set_in.value for b in result.binds}
    for value in choices:
        counts.setdefault(value, 0)
    return sorted(counts.items(), key=lambda item: item[0].casefold())


def key_counts(binds, flt: Filter, result: ScanResult) -> list[tuple[str, int]]:
    """Bare key labels with bind counts for the Keys list, by label.

    Counts what ``flt`` passes with its own keys left out, so checking D does not
    zero the other keys. Checked keys nothing matches are listed with 0.
    """
    others = dataclasses.replace(flt, keys=frozenset(), key_groups=frozenset())
    counts = Counter(key_parts(b)[1] for b in binds if others.accepts(b, result))
    for k in flt.keys:
        counts.setdefault(k, 0)
    return sorted(counts.items(), key=lambda kv: kv[0].casefold())


def group_counts(binds, flt: Filter, result: ScanResult) -> list[tuple[str, int]]:
    """Key groups with bind counts, in KEY_GROUPS order; empty groups are left out.

    Counts like ``key_counts`` (the keys and groups selection is ignored); a checked
    group nothing matches is listed with 0.
    """
    others = dataclasses.replace(flt, keys=frozenset(), key_groups=frozenset())
    counts = Counter(key_group(b) for b in binds if others.accepts(b, result))
    return [(g, counts[g]) for g in KEY_GROUPS if counts[g] or g in flt.key_groups]


def grouped_key_counts(
    binds, flt: Filter, result: ScanResult
) -> list[tuple[str, int, list[tuple[str, int]]]]:
    """``group_counts`` with each group's key labels and counts, for the Keys tree.

    Keys are counted per (group, label), since one label can sit in two groups (the
    keyboard A and the gamepad A). Checked keys that no group lists, such as ones
    gone from the scan, are put under Other with 0.
    """
    others = dataclasses.replace(flt, keys=frozenset(), key_groups=frozenset())
    counts = Counter((key_group(b), key_parts(b)[1]) for b in binds if others.accepts(b, result))
    tree = [
        (g, n, {k: c for (kg, k), c in counts.items() if kg == g})
        for g, n in group_counts(binds, flt, result)
    ]
    listed = {k for _, _, kids in tree for k in kids}
    stale = {k: 0 for k in flt.keys - listed}
    if stale:
        if tree and tree[-1][0] == "Other":
            tree[-1][2].update(stale)
        else:
            tree.append(("Other", 0, stale))
    return [(g, n, sorted(kids.items(), key=lambda kv: kv[0].casefold())) for g, n, kids in tree]


def keys_button_text(keys, modifiers, groups=frozenset()) -> str:
    """The Keys button label: at most KEYS_LABEL_MAX_KEYS groups and keys, then modifiers."""
    picked = _picked(keys, groups)
    shown = ", ".join(picked[:KEYS_LABEL_MAX_KEYS])
    if len(picked) > KEYS_LABEL_MAX_KEYS:
        shown += f" +{len(picked) - KEYS_LABEL_MAX_KEYS} more"
    mods = ", ".join(_picked_modifiers(modifiers))
    text = shown + (" + " if shown and mods else "") + mods
    return f"Keys: {text}" if text else "Keys"


def keys_button_tip(keys, modifiers, groups=frozenset()) -> str:
    """The whole selection, one line for groups and keys and one for modifiers."""
    lines = []
    if keys or groups:
        lines.append("Keys: " + ", ".join(_picked(keys, groups)))
    if modifiers:
        lines.append("Modifiers: " + ", ".join(_picked_modifiers(modifiers)))
    return "\n".join(lines)


def _picked(keys, groups) -> list[str]:
    """Checked groups in table order, then keys without regard to case."""
    return [g for g in KEY_GROUPS if g in groups] + sorted(keys, key=str.casefold)


def _picked_modifiers(modifiers) -> list[str]:
    return [m for m in MODIFIER_CHOICES if m.casefold() in modifiers]


def modifier_counts(binds, flt: Filter, result: ScanResult) -> list[tuple[str, int]]:
    """Each of MODIFIER_CHOICES with its bind count, ignoring ``flt``'s own modifiers."""
    others = dataclasses.replace(flt, modifiers=frozenset())
    counts: Counter[str] = Counter()
    for b in binds:
        if others.accepts(b, result):
            counts.update(modifier_names(b) or {query.NONE})
    return [(m, counts[m.casefold()]) for m in MODIFIER_CHOICES]


def sort_key(b: Keybind, column: str):
    if column == "key":
        if b.chord is None:
            return (1, 0, 0)
        return (0, b.chord.code, len(b.chord.modifiers))
    if column == "mod":
        return b.mod.casefold()
    if column == "action":
        return b.action.casefold()
    if column == "context":
        return b.context.casefold()
    if column == "source":
        return b.source.kind.casefold()
    return set_in_text(b).casefold()


@dataclass
class Group:
    title: str
    sub: str
    severity: Severity | None
    binds: list[Keybind] = field(default_factory=list)
    identity: tuple[str, str | int] | None = None
    device: str = ""
    tooltip: str = ""

    @property
    def key_code(self) -> int | None:
        """The base code for a numeric key group, or None for other groups."""
        if self.identity and self.identity[0] == "Key" and isinstance(self.identity[1], int):
            return self.identity[1]
        return None

    @property
    def heading(self) -> str:
        """Use the base label and code together in the displayed group header."""
        code = self.key_code
        return self.title if code is None else f"{self.title} · {code}"

    @property
    def accessible_text(self) -> str:
        parts = [self.heading, self.device, self.sub]
        if self.severity is Severity.CONFLICT:
            parts.append("Conflict")
        return ", ".join(part for part in parts if part)


def _worst(binds, result) -> Severity | None:
    levels = [s for s in (row_severity(b, result) for b in binds) if s]
    return min(levels, key=lambda s: s.value) if levels else None


def _plural(n: int, word: str) -> str:
    return f"{n} {word}{'s' * (n != 1)}"


def _key_group_sub(binds: list[Keybind], result: ScanResult, title: str) -> str:
    parts = [_plural(len(binds), "bind")]
    ids = {b.id for b in binds}
    seen = []
    for b in binds:
        for f in marks(b, result):
            if f.summary not in seen and ids & set(f.bind_ids):
                seen.append(f.summary)
    parts += seen
    if title == UNPAIRED_GROUP:
        parts = parts[:1] + ["modifier setting with no matching key"]
    elif not seen and len(binds) > 1 and len({b.context for b in binds}) > 1:
        parts.append("different contexts, no conflict")
    return " · ".join(parts)


def group(
    binds: list[Keybind], result: ScanResult, by: str, column: str = "key", descending: bool = False
) -> list[Group]:
    """Rows grouped for the tree, each group's rows sorted by ``column``.

    Group by Key: one group per key (combos join their key's group),
    conflicts first, then by key code; Unpaired and Unbound last.
    Group by Mod: conflicts first, then by name. None: one untitled group.
    """
    rows = sorted(binds, key=lambda b: sort_key(b, column), reverse=descending)
    if by == "None":
        return [Group("", "", None, rows)]
    buckets: dict[object, list[Keybind]] = {}
    for b in rows:
        if by == "Key":
            k = (
                b.chord.code
                if b.chord
                else UNPAIRED_GROUP
                if b.unpaired_modifier is not None
                else UNBOUND_GROUP
            )
        else:
            k = b.mod
        buckets.setdefault(k, []).append(b)
    groups = []
    for k, members in buckets.items():
        sub = _plural(len(members), "bind")
        device = ""
        if by == "Key":
            title = k if isinstance(k, str) else label(k)
            if not isinstance(k, str):
                device = members[0].chord.device
            details = _key_group_sub(members, result, title)
        else:
            title = k
            n = sum(row_severity(b, result) is Severity.CONFLICT for b in members)
            details = sub + (f" · {n} in conflict" if n else "")
        g = Group(title, sub, _worst(members, result), members, (by, k), device)
        heading = f"{g.heading} ({device})" if device else g.heading
        g.tooltip = f"{heading}\n{details}"
        groups.append((k, g))

    def order(item):
        k, g = item
        conflict = g.severity is Severity.CONFLICT
        if by == "Key":
            last = 0 if not isinstance(k, str) else 1 if k == UNPAIRED_GROUP else 2
            return (last, not conflict, k if not isinstance(k, str) else 0)
        return (not conflict, k.casefold())

    return [g for _, g in sorted(groups, key=order)]


@dataclass(frozen=True)
class Detail:
    """Everything the Selected bind pane shows."""

    modifiers: list[str]
    key: str
    action: str
    mod: str
    conflicts: list[str]  # "Mod · Action" of the other binds on the same chord,
    # "Mod ×3 · A, B, C" when one mod has several
    overlaps: list[str]  # "Combo · Mod · Action" of binds this one overlaps
    notes: list[tuple[Severity, str]]  # the row's other marks: unpaired, same mod
    modifier_of: list[tuple[int, str]]  # (bind id, user_line) of combos using this key as modifier
    grid: list[tuple[str, str]]
    layers: list[str]
    path: str
    line: int | None
    detected: str  # the detected context when overridden, else ""
    override: str  # "", "bind" or "mod"
    can_open: bool


def fold_by_mod(binds: list[Keybind]) -> list[str]:
    """One line per mod, in first-seen order: "Mod · Action" or "Mod ×n · A, B"."""
    by_mod: dict[str, list[str]] = {}
    seen = set()
    for o in binds:
        if o.id not in seen:
            seen.add(o.id)
            by_mod.setdefault(o.mod, []).append(o.action)
    return [
        f"{mod} · {acts[0]}" if len(acts) == 1 else f"{mod} ×{len(acts)} · {', '.join(acts)}"
        for mod, acts in by_mod.items()
    ]


def save_caption(filename: str) -> str:
    """Shorten standard Skyrim filenames without reading unselected saves."""
    fields = filename.split("_")
    if len(fields) >= 9 and fields[-3].isdigit() and len(fields[-3]) == 14:
        try:
            character = bytes.fromhex(fields[3]).decode("utf-8")
        except ValueError:
            return filename
        if character and character.isprintable():
            return f"{fields[0]} · {character} · {'_'.join(fields[4:-4])}"
    return filename


def detail(b: Keybind, result: ScanResult) -> Detail:
    by_id = {x.id: x for x in result.binds}
    conflicting, overlaps = [], []
    notes = [
        (f.severity, f.summary)
        for f in marks(b, result)
        if f.severity not in (Severity.CONFLICT, Severity.OVERLAP, Severity.MODIFIER_WARNING)
    ]
    modifier_of = [(o.id, user_line(o)) for o in modifier_users(b, result)]
    for f in result.by_bind.get(b.id, ()):
        others = [by_id[i] for i in f.bind_ids if i != b.id and i in by_id]
        if f.severity is Severity.CONFLICT:
            conflicting += others
        elif f.severity is Severity.OVERLAP:
            mine = is_combo(b)
            overlaps += [
                f"{key_text(o)} · {o.mod} · {o.action}" for o in others if is_combo(o) != mine
            ]
    mods, key = key_parts(b)
    if b.chord is not None:
        code = f"{b.chord.code} ({b.chord.device})"
    else:
        code = code_text(b)
    if b.chord is not None and b.chord.modifiers:
        modifier = " + ".join(f"{label(m)} ({m})" for m in sorted(b.chord.modifiers))
    elif b.unpaired_modifier is not None:
        modifier = f"{label(b.unpaired_modifier)} ({b.unpaired_modifier}), no key"
    elif not b.can_store_modifier:
        modifier = NO_MODIFIER.get(b.source.kind, "none (this setting can't store one)")
    else:
        modifier = "none"
    src = b.source
    filename = save_caption(src.vfs_path) if src.set_in is SetIn.SAVE else src.vfs_path
    grid = [
        ("Key code", code),
        ("Modifier", modifier),
        ("Status", b.status.value),
        ("Context", context_text(b)),
        ("Source", f"{src.kind} · {filename}"),
        ("Set in", src.set_in.value),
        ("Setting", src.setting),
        ("Value", src.raw_value or "—"),
    ]
    if b.behavior_note:
        grid.insert(3, ("Behavior", b.behavior_note))
    if src.set_in is SetIn.PLUGIN_DEFAULT:
        grid.insert(-2, ("Winning mod", src.origin))
    elif src.set_in is SetIn.SAVE:
        grid.insert(-2, ("Profile", src.origin))
    layers = [
        f"{r.origin} · {r.set_in.value}"
        + (
            f" · {r.vfs_path}"
            if r.set_in in (SetIn.PLUGIN_DEFAULT, SetIn.SCRIPT_DECLARATION)
            else ""
        )
        + (f" · {r.raw_value}" if r.raw_value else "")
        + (f" · line {r.line}" if r.line else "")
        for r in b.layers
    ]
    return Detail(
        mods,
        key,
        b.action,
        b.mod,
        fold_by_mod(conflicting),
        overlaps,
        notes,
        modifier_of,
        grid,
        layers,
        src.real_path,
        src.line,
        detected_text(b),
        b.override,
        src.can_open,
    )


MOD_GROUPINGS = ("None", "Context")
MIXED = "Mixed"


@dataclass(frozen=True)
class KeyRow:
    """One key under a mod in the Mod contexts window."""

    stable_key: str
    action: str
    mods: tuple[str, ...]
    key: str
    detected: str  # detected_label
    own: str  # the per-bind override context, "" when none
    effective: str  # the bind's current context


@dataclass(frozen=True)
class ModRow:
    """One mod in the Mod contexts window."""

    mod: str
    keys: tuple[KeyRow, ...]
    detected: tuple[str, ...]  # distinct detected contexts, Global first then A to Z
    mod_override: str  # "" when none
    context: str  # mod_override, else the one detected context, else MIXED
    own_count: int  # keys with a per-bind override


@dataclass(frozen=True)
class ModGroup:
    name: str  # "" when not grouped
    mods: tuple[ModRow, ...]
    key_count: int


def _detected_context(b: Keybind) -> str:
    return b.detected_context if b.override else b.context


def mod_rows(
    binds: list[Keybind], overrides: Overrides, text: str = "", overridden_only: bool = False
) -> list[ModRow]:
    """The window's mods A to Z; binds are the post-reapply binds."""
    by_mod: dict[str, list[Keybind]] = {}
    for b in binds:
        by_mod.setdefault(b.mod, []).append(b)
    needle = text.casefold()
    rows = []
    for mod in sorted(by_mod, key=str.casefold):
        mine = by_mod[mod]
        mod_override = overrides["mods"].get(mod, "")
        if needle and needle not in mod.casefold():
            mine = [b for b in mine if needle in b.action.casefold()]
        if overridden_only and not mod_override:
            mine = [b for b in mine if b.override == "bind"]
        if not mine:
            continue
        # Context comes from every bind of the mod, not the filtered ones.
        found = {_detected_context(b) for b in by_mod[mod]}
        detected = tuple(sorted(found, key=lambda c: (c != GLOBAL, c.casefold())))
        keys = tuple(
            KeyRow(
                b.stable_key,
                b.action,
                tuple(key_parts(b)[0]),
                key_parts(b)[1],
                detected_label(b),
                b.context if b.override == "bind" else "",
                b.context,
            )
            for b in sorted(mine, key=lambda b: (b.action.casefold(), b.stable_key))
        )
        rows.append(
            ModRow(
                mod,
                keys,
                detected,
                mod_override,
                mod_override or (detected[0] if len(detected) == 1 else MIXED),
                sum(1 for k in keys if k.own),
            )
        )
    return rows


def group_mods(rows: list[ModRow], by: str) -> list[ModGroup]:
    """One unnamed group, or one per mod context: Global, A to Z, Mixed last."""
    if by != "Context":
        return [ModGroup("", tuple(rows), sum(len(r.keys) for r in rows))] if rows else []
    names: dict[str, list[ModRow]] = {}
    for r in rows:
        names.setdefault(r.context, []).append(r)
    order = sorted(names, key=lambda n: (n == MIXED, n != GLOBAL, n.casefold()))
    return [ModGroup(n, tuple(names[n]), sum(len(r.keys) for r in names[n])) for n in order]


def override_counts(binds: list[Keybind], overrides: Overrides) -> tuple[int, int]:
    """(mods with a mod override, binds with their own override), stale entries ignored."""
    mods = {b.mod for b in binds} & overrides["mods"].keys()
    return len(mods), sum(1 for b in binds if b.override == "bind")


def group_label(g: ModGroup) -> str:
    n = len(g.mods)
    return f"{n} mod{'s' * (n != 1)} · {g.key_count} key{'s' * (g.key_count != 1)}"


LIMITS = (
    "Select a save to read supported SkyUI and MCM Helper keys and Extended Hotkey System "
    "Favorites. Some mods have additional controls that cannot be verified from their files. "
    "Plugin defaults are excluded from confirmed conflicts. Mod hotkeys are treated as "
    "Gameplay context. Left and right Shift/Ctrl/Alt are separate keys."
)


def footer_text(result: ScanResult) -> str:
    """The footer's one line; footer_details has the rest."""
    parts = ["Some saved keys may be unavailable"]
    unavailable = sum(not c.partial for c in result.cant_read)
    partial = sum(c.partial for c in result.cant_read)
    if unavailable:
        parts.append(f"{_plural(unavailable, 'mod')} can't be read")
    if partial:
        parts.append(f"{_plural(partial, 'mod')} partially read")
    if result.skipped:
        parts.append(f"{_plural(sum(result.skipped.values()), 'library bind')} skipped")
    return ". ".join(parts) + "."


def footer_details(result: ScanResult) -> str:
    """The Known limits note, then every mod this scan skipped or could not read."""
    parts = [LIMITS]
    if result.cant_read:
        by_reason: dict[tuple[bool, str], list[str]] = {}
        for c in result.cant_read:
            by_reason.setdefault((c.partial, c.reason), []).append(c.mod)
        for (partial, reason), mods in by_reason.items():
            heading = "Partially read" if partial else "Can't read"
            parts.append(
                f"{heading} ({len(mods)}), {reason}:\n" + "\n".join(f"• {m}" for m in mods)
            )
    if result.skipped:
        parts.append(
            "Skipped from library mods:\n"
            + "\n".join(
                f"• {m}: {_plural(n, 'bind')}"
                for m, n in sorted(result.skipped.items(), key=lambda kv: kv[0].casefold())
            )
        )
    return "\n\n".join(parts)
