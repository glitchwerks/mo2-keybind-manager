"""The conflict engine: one pure function over binds, linear in their count.

A bind's identity is (key code, modifier set, context). Levels, highest first:

- Conflict: 2+ binds with the same key, modifiers and context.
- Overlap: same key and context, one bind bare and another with modifiers
  (G vs LShift + G); most plugins check only the main key.
- Modifier warning: a bare bind whose key another bind in that context uses
  as a modifier (LAlt = Sprint, LAlt + M = editor).
- Unpaired: a modifier setting with no key matched.

Any Conflict, Overlap or Modifier warning group whose binds all have the same
owner is a Same mod note instead: one mod reusing a key across modes (One
Click Power Attack's RMB and LShift + RMB) is usually intended.

Binds that are unbound or have no key yet never enter the engine. Global
binds (ENB, ReShade) are matched against every context. Left and right
modifiers stay distinct codes.
"""

from __future__ import annotations

from collections import defaultdict

from .keycodes import chord_label, label
from .model import GLOBAL, BindStatus, Finding, Keybind, Severity


def _contexts(binds: list[Keybind]) -> set[str]:
    return {b.context for b in binds if b.context != GLOBAL} | {GLOBAL}


def _expand(binds: list[Keybind]):
    """(context, bind) pairs; a Global bind appears in every context."""
    every = _contexts(binds)
    for b in binds:
        for ctx in every if b.context == GLOBAL else (b.context,):
            yield ctx, b


def _ids(binds) -> tuple[int, ...]:
    return tuple(sorted({b.id for b in binds}))


def _level(severity: Severity, group) -> Severity:
    """A group whose binds all share one owner is a Same mod note."""
    return Severity.SAME_MOD if len({b.mod for b in group}) == 1 else severity


def _note(text: str, group) -> str:
    owners = {b.mod for b in group}
    return f"{text} (all from {next(iter(owners))})" if len(owners) == 1 else text


def find(binds: list[Keybind], *, include_defaults: bool = False) -> list[Finding]:
    bound = [
        b
        for b in binds
        if b.counts or (include_defaults and b.status is BindStatus.PLUGIN_DEFAULT and b.chord)
    ]
    found: dict[tuple, Finding] = {}

    def add(severity: Severity, members, summary: str):
        ids = _ids(members)
        found.setdefault((severity, ids), Finding(severity, ids, summary))

    # 1. Conflict / Same mod: exact identity.
    exact: dict[tuple, list[Keybind]] = defaultdict(list)
    for ctx, b in _expand(bound):
        exact[(b.chord.code, b.chord.modifiers, ctx)].append(b)
    for (code, mods, ctx), group in exact.items():
        if len({b.id for b in group}) < 2:
            continue
        owners = sorted({b.mod for b in group}, key=str.casefold)
        text = f"{chord_label(code, mods)} ×{len(group)} in {ctx}"
        if len(owners) > 1:
            text += f": {', '.join(owners)}"
        add(_level(Severity.CONFLICT, group), group, _note(text, group))

    # 2. Overlap: same key and context, bare vs combo.
    by_key: dict[tuple, list[Keybind]] = defaultdict(list)
    for ctx, b in _expand(bound):
        by_key[(b.chord.code, ctx)].append(b)
    for (code, ctx), group in by_key.items():
        bare = [b for b in group if not b.chord.modifiers]
        combo = [b for b in group if b.chord.modifiers]
        if bare and combo:
            combos = sorted({chord_label(b.chord.code, b.chord.modifiers) for b in combo})
            text = f"{' / '.join(combos)} overlaps bare {label(code)} in {ctx}"
            add(_level(Severity.OVERLAP, bare + combo), bare + combo, _note(text, bare + combo))

    # 3. Modifier warning: a bare key that is someone else's modifier.
    users: dict[tuple, list[Keybind]] = defaultdict(list)
    for ctx, b in _expand(bound):
        for m in b.chord.modifiers:
            users[(m, ctx)].append(b)
    for ctx, b in _expand(bound):
        if b.chord.modifiers:
            continue
        others = [u for u in users.get((b.chord.code, ctx), ()) if u.id != b.id]
        if others:
            n = len({u.id for u in others})
            text = f"{label(b.chord.code)} is also the modifier in {n} combo{'s' * (n != 1)}"
            add(
                _level(Severity.MODIFIER_WARNING, [b] + others),
                [b] + others,
                _note(text, [b] + others),
            )

    # 4. Unpaired modifier settings.
    for b in binds:
        if b.unpaired_modifier is not None:
            add(
                Severity.UNPAIRED,
                [b],
                f"{label(b.unpaired_modifier)}: modifier setting {b.source.setting} "
                "has no key to pair with",
            )

    return sorted(found.values(), key=lambda f: (f.severity.value, f.bind_ids))


def by_bind(findings: list[Finding]) -> dict[int, list[Finding]]:
    out: dict[int, list[Finding]] = defaultdict(list)
    for f in findings:
        for bid in f.bind_ids:
            out[bid].append(f)
    return dict(out)
