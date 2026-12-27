"""Vanilla control map: ControlMap_Custom.txt, else the winning controlmap.txt.

controlmap.txt is tab-separated with ``//`` comments::

    // Main Gameplay
    Forward	0x11	0xff	0xff	1	1	0	0x801

Columns: event, keyboard, mouse, gamepad, three remap flags, event flags.
``0xff`` is unbound; ``a,b`` lists alternatives (one bind each); ``a+b`` is a
chord (last code is the key). ``!0,Activate`` copies that column of event
``Activate`` in block 0 (the vanilla Menu Mode block does this).

Blank lines separate context blocks and comments are ignored. A run of
blank lines ends one block (every shipped controlmap.txt checked reads
right this way); whether the game counts each blank line is unverified. A block is named by a known header among the ``//`` comments
before its first event ("// Main Gameplay", "// Lockpicking"), else by the
vanilla block order. Contexts are known, unlike mod hotkeys.

In-game remaps go to ControlMap_Custom.txt in the game root (outside Data)
and override single assignments of the loaded map, so they are applied over
it per event and device. With no loose
controlmap.txt the bundled vanilla table (assets/controlmap_vanilla.json,
built by tools/build_vanilla_table.py) is used, so no BSA is read.
"""

from __future__ import annotations

import dataclasses
import json
import os
from dataclasses import dataclass

from ..keycodes import controlmap_to_code, parse_int
from ..model import GAMEPLAY, BindStatus, Keybind, KeyChord, ParseResult, SetIn, SourceRef
from ..vfs import Vfs, read_error, read_text, set_in_for

KIND = "controlmap.txt"
VFS_PATH = "Interface/Controls/PC/controlmap.txt"
VANILLA = "Vanilla"
BUNDLED = os.path.join(
    os.path.dirname(os.path.dirname(__file__)), "assets", "controlmap_vanilla.json"
)
DEVICES = ("keyboard", "mouse", "gamepad")

# Block headers as written in the vanilla file -> the context name the UI and
# conflict engine use. Unknown headers keep their own text.
CONTEXT_ALIASES = {
    "main gameplay": GAMEPLAY,
    "gameplay": GAMEPLAY,
}
UNKNOWN = "Unknown"

# Skyrim SE's 17 blocks in file order (AE adds "Creations Menu" before Favor).
SE_CONTEXTS = (
    "Main Gameplay",
    "Menu Mode",
    "Console",
    "Item Menus",
    "Inventory",
    "Debug Text",
    "Favorites menu",
    "Map Menu",
    "Stats",
    "Cursor",
    "Book",
    "Debug overlay",
    "Journal",
    "TFC mode",
    "Debug Map Menu-like mode (but not the actual map menu)",
    "Lockpicking",
    "Favor",
)
KNOWN_HEADERS = {h.casefold(): h for h in SE_CONTEXTS + ("Creations Menu",)}


def _block_name(comments: list[str], block: int) -> str:
    """A known header among the block's leading comments, else its vanilla name.

    Mods put notes and key charts in comments, so only a known name counts;
    a block with none falls back to the vanilla order, then to its own last
    comment.
    """
    for c in reversed(comments):
        known = KNOWN_HEADERS.get(c.strip().casefold())
        if known:
            return context_name(known)
    if block < len(SE_CONTEXTS):
        return context_name(SE_CONTEXTS[block])
    return context_name(comments[-1]) if comments else f"Block {block}"


@dataclass(frozen=True)
class Field:
    context: str
    event: str
    device: str
    text: str  # the column value, e.g. "0x1e,0xff" (a !N,Event reference resolved)
    line: int | None
    column: int | None
    raw: str | None = None  # as written, when it differs from text ("!0,Activate")


def context_name(header: str) -> str:
    header = header.strip()
    return CONTEXT_ALIASES.get(header.casefold(), header) or UNKNOWN


def _split(text: str, sep: str) -> tuple[list[str], list[int]]:
    """Non-empty columns and their 1-based start columns."""
    cols, pos, i = [], [], 0
    for token in text.split(sep):
        if token.strip():
            lead = len(token) - len(token.lstrip())
            cols.append(token.strip())
            pos.append(i + lead + 1)
        i += len(token) + 1
    return cols, pos


def scan_controlmap(text: str) -> tuple[list[Field], list[str]]:
    """Every device column of every event line, with its context and position."""
    fields, warnings = [], []
    block, comments, started = 0, [], False
    for lineno, raw in enumerate(text.splitlines(), start=1):
        stripped = raw.strip()
        if not stripped:
            if started:
                block, comments, started = block + 1, [], False
            continue
        if stripped.startswith("//"):
            if not started and stripped[2:].strip():
                comments.append(stripped[2:])
            continue
        if not started:
            started = True
            context = _block_name(comments, block)
        code_part = raw.split("//", 1)[0]
        # Columns are tab-separated (event names contain spaces, e.g.
        # "Left Attack/Block"); fall back to any whitespace for hand edits.
        cols, pos = _split(code_part, "\t")
        if len(cols) < 4:
            cols, pos = _split(code_part.replace("\t", " "), " ")
        if len(cols) < 4:
            warnings.append(f"line {lineno}: expected at least 4 columns")
            continue
        for d, device in enumerate(DEVICES, start=1):
            fields.append(Field(context, cols[0], device, cols[d], lineno, pos[d]))
        fields[-3:] = [dataclasses.replace(f, raw=str(block)) for f in fields[-3:]]
    return _resolve_refs(fields, warnings), warnings


def _resolve_refs(fields: list[Field], warnings: list[str]) -> list[Field]:
    """Replace ``!N,Event`` columns with that event's column in block N.

    The block number rides in ``raw`` while scanning; it is cleared here.
    """
    table = {(f.raw, f.event.casefold(), f.device): f.text for f in fields}
    out = []
    for f in fields:
        text, raw = f.text, None
        if "!" in text:
            parts, tokens = [], [t.strip() for t in text.split(",")]
            while tokens:
                token = tokens.pop(0)
                if not token.startswith("!"):
                    parts.append(token)
                    continue
                event = tokens.pop(0) if tokens else ""
                target = table.get((token[1:].strip(), event.casefold(), f.device))
                if target is None or "!" in target:
                    warnings.append(
                        f"line {f.line}: {f.event} {f.device} refers to "
                        f"missing event {token},{event}"
                    )
                    continue
                parts.append(target)
            text, raw = ",".join(parts) or "0xff", f.text
        out.append(dataclasses.replace(f, text=text, raw=raw))
    return out


def field_chords(f: Field) -> tuple[list[KeyChord], list[str]]:
    """Papyrus chords for one column: one per ``,`` alternative."""
    chords, warnings = [], []
    for alt in f.text.split(","):
        codes = []
        for part in alt.split("+"):
            value = parse_int(part)
            if value is None:
                warnings.append(
                    f"line {f.line}: {f.event} {f.device} value {part!r} is not a number"
                )
                codes = []
                break
            code = controlmap_to_code(f.device, value)
            if code is not None:
                codes.append(code)
        if codes:
            chords.append(KeyChord(codes[-1], frozenset(codes[:-1])))
    return chords, warnings


def _binds(pairs, owner, result: ParseResult, layers=()):
    """One bind per chord of each (field, source) pair."""
    for f, ref in pairs:
        chords, warns = field_chords(f)
        result.warnings.extend(f"{owner}: {w}" for w in warns)
        for chord in chords:
            result.binds.append(
                Keybind(
                    id=0,
                    mod=owner,
                    action=f.event,
                    context=f.context,
                    context_known=True,
                    chord=chord,
                    status=BindStatus.SET_IN_GAME,
                    source=ref,
                    layers=layers,
                )
            )


def load_bundled(path: str = BUNDLED) -> list[Field] | None:
    """Rows of the bundled vanilla table, or None if it is not shipped."""
    if not os.path.isfile(path):
        return None
    with open(path, encoding="utf-8") as fp:
        rows = json.load(fp)["rows"]
    return [
        Field(ctx, event, device, text, None, None)
        for ctx, event, kb, mouse, pad in rows
        for device, text in zip(DEVICES, (kb, mouse, pad))
    ]


class ControlMapParser:
    name = KIND

    def __init__(self, bundled_path: str = BUNDLED):
        self.bundled_path = bundled_path

    def parse(self, vfs: Vfs) -> ParseResult:
        result = ParseResult()
        base = self._base(vfs, result)
        if base is None:
            return result
        owner, pairs, layers = base
        custom = vfs.custom_controlmap()
        if custom:
            pairs = self._overlay_custom(custom, pairs, result)
        _binds(pairs, owner, result, layers)
        return result

    def _base(self, vfs: Vfs, result: ParseResult):
        """(owner, [(Field, SourceRef)], layers) of the winning loose file or bundled table."""
        copies = vfs.origins(VFS_PATH)
        if copies:
            winner = copies[0]
            # Each loose map replaces the entire table, including unbound keys.
            owner = winner.origin
            layers = tuple(
                SourceRef(
                    KIND,
                    VFS_PATH,
                    c.real_path,
                    c.origin,
                    set_in_for(vfs, VFS_PATH, c.real_path),
                    None,
                    None,
                    "",
                    "",
                )
                for c in copies[1:]
            )
            fields = self._scan_file(winner.real_path, VFS_PATH, owner, result)
            if fields is None:
                return None
            set_in = set_in_for(vfs, VFS_PATH, winner.real_path)
            return (
                owner,
                [(f, _ref(f, VFS_PATH, winner.real_path, winner.origin, set_in)) for f in fields],
                layers,
            )
        fields = load_bundled(self.bundled_path)
        if fields is None:
            result.warnings.append(
                "No loose controlmap.txt and no bundled vanilla table: vanilla keys are not checked"
            )
            return None
        return (
            VANILLA,
            [
                (
                    f,
                    _ref(
                        f,
                        "controlmap_vanilla.json",
                        self.bundled_path,
                        "Game default",
                        SetIn.GAME_DEFAULT,
                    ),
                )
                for f in fields
            ],
            (),
        )

    def _overlay_custom(self, path: str, pairs, result: ParseResult):
        """Apply in-game remaps over the base map, per event and device.

        ControlMap_Custom.txt overrides single assignments, not the whole map.
        Its format is not yet confirmed on a real install (it may be binary);
        a file that is not readable text is reported and the base map kept.
        """
        try:
            with open(path, "rb") as fp:
                data = fp.read()
        except OSError as exc:
            result.warnings.append(f"ControlMap_Custom.txt: {read_error(exc)}")
            return pairs
        if b"\x00" in data:
            result.warnings.append(
                "ControlMap_Custom.txt is not text; in-game remaps are not shown yet"
            )
            return pairs
        fields, warns = scan_controlmap(data.decode("utf-8", errors="replace"))
        result.warnings.extend(f"ControlMap_Custom.txt {w}" for w in warns)
        if not fields:
            result.warnings.append(
                "ControlMap_Custom.txt has no readable entries; in-game remaps are not shown"
            )
            return pairs
        overrides = {(f.context, f.event.casefold(), f.device): f for f in fields}
        out = []
        for f, ref in pairs:
            o = overrides.get((f.context, f.event.casefold(), f.device))
            if o is None or o.text == f.text:
                out.append((f, ref))
            else:
                out.append(
                    (
                        Field(f.context, f.event, f.device, o.text, o.line, o.column, o.raw),
                        _ref(
                            o,
                            "ControlMap_Custom.txt",
                            path,
                            "Custom (in-game)",
                            SetIn.CUSTOM_INGAME,
                        ),
                    )
                )
        return out

    def _scan_file(self, real_path, vfs_path, owner, result):
        try:
            fields, warns = scan_controlmap(read_text(real_path))
        except OSError as exc:
            result.warnings.append(f"{owner}: {vfs_path}: {read_error(exc)}")
            return None
        result.warnings.extend(f"{owner}: {vfs_path} {w}" for w in warns)
        return fields


def _ref(f: Field, vfs_path, real_path, origin, set_in) -> SourceRef:
    return SourceRef(
        KIND,
        vfs_path,
        real_path,
        origin,
        set_in,
        f.line,
        f.column,
        f.raw or f.text,
        f"{f.context}/{f.event}/{f.device}",
    )


PARSER = ControlMapParser()
