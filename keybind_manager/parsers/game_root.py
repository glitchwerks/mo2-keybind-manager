"""Shared reading of game-folder INIs (enblocal.ini, ReShade.ini).

These files sit in the game folder, outside Data and MO2's VFS. They come
from ``Vfs.root_files``: a Root Builder ``Root/`` copy wins over the game
folder's own. ENB and ReShade work in every game state, so their binds are
Global and the conflict engine matches them against every context.
"""

from __future__ import annotations

from ..model import GLOBAL, BindStatus, Keybind, KeyChord, ParseResult, SetIn, SourceRef
from ..textlines import IniEntry, ini_lookup, scan_ini
from ..vfs import GAME_ROOT, OVERWRITE, Vfs, read_error, read_text


def read_section(vfs: Vfs, name: str, section: str, kind: str, result: ParseResult):
    """[(entry, ref)] for the section in the winning copy, plus layer refs per key."""
    copies = vfs.root_files(name)
    parsed = []
    for copy in copies:
        try:
            entries = scan_ini(read_text(copy.real_path))
        except OSError as exc:  # keep its place: it still shadows lower copies
            result.warnings.append(f"{copy.origin}: {name}: {read_error(exc)}")
            entries = []
        set_in = (
            SetIn.GAME_ROOT
            if copy.origin == GAME_ROOT
            else SetIn.OVERWRITE
            if copy.origin == OVERWRITE
            else SetIn.MOD_FILE
        )
        lookup = {k: e for (s, k), e in ini_lookup(entries).items() if s == section.casefold()}
        parsed.append((copy, set_in, lookup))
    if not parsed:
        return []

    def ref(copy, set_in, e: IniEntry):
        return SourceRef(
            kind,
            name,
            copy.real_path,
            copy.origin,
            set_in,
            e.line,
            e.column,
            e.value,
            f"{e.section}:{e.key}",
        )

    winner, set_in, lookup = parsed[0]
    out = []
    for key, entry in lookup.items():
        layers = tuple(ref(c, s, entries[key]) for c, s, entries in parsed[1:] if key in entries)
        out.append((entry, ref(winner, set_in, entry), layers))
    return out


def action_name(key: str) -> str:
    """``KeyShowFPS`` -> ``Show FPS``; ``KeyFPSLimit`` -> ``FPS Limit``."""
    name = key[3:] if key.casefold().startswith("key") else key
    out = ""
    for i, ch in enumerate(name):
        prev = name[i - 1] if i else ""
        nxt = name[i + 1] if i + 1 < len(name) else ""
        if i and ch.isupper() and (prev.islower() or (nxt.islower() and prev.isupper())):
            out += " "
        out += ch
    return out


def add_bind(
    result: ParseResult,
    action: str,
    ref: SourceRef,
    layers,
    code: int | None,
    modifiers=frozenset(),
):
    """Owner: the mod whose Root/ copy first declares the key, else ENB or ReShade."""
    origin = (layers[-1] if layers else ref).origin
    owner = ref.kind if origin in (GAME_ROOT, OVERWRITE) else origin
    chord = KeyChord(code, frozenset(modifiers)) if code else None
    result.binds.append(
        Keybind(
            id=0,
            mod=owner,
            action=action,
            context=GLOBAL,
            context_known=True,
            chord=chord,
            status=BindStatus.SET_IN_GAME if chord else BindStatus.UNBOUND,
            source=ref,
            layers=layers,
            can_store_modifier=True,
        )
    )
