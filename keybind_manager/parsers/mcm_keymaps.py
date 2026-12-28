"""MCM Helper keymap controls stored in INIs.

One bind per ``keymap`` control backed by a ``ModSetting*`` source. The user
value in ``MCM/Settings/<Mod>.ini`` replaces the default in
``MCM/Config/<Mod>/settings.ini``; the default is kept as a layer, never as a
second bind. Modifier settings in the same section are paired with their key.
"""

from __future__ import annotations

from ..keycodes import is_unbound, parse_int
from ..model import GAMEPLAY, BindStatus, CantRead, Keybind, KeyChord, ParseResult, SetIn, SourceRef
from ..vfs import Vfs, resolve
from .mcm_common import (
    CONFIG_ROOT,
    SETTINGS_ROOT,
    SRC_INI,
    SRC_SAVE,
    KeymapControl,
    McmMod,
    bare_name,
    ini_value,
    load_mcm_mods,
    modifier_base,
)

KIND = "MCM keymap"
SAVE_LIMIT_SUFFIX = " MCM keymap(s) stored in the save (GlobalValue/PropertyValue)"


class _Value:
    """A control's resolved value: code + status + where it came from."""

    def __init__(self, code, status, ref, layers):
        self.code: int | None = code
        self.status: BindStatus = status
        self.ref: SourceRef = ref
        self.layers: tuple[SourceRef, ...] = layers


def _resolve(vfs: Vfs, mod: McmMod, control: KeymapControl, result: ParseResult) -> _Value | None:
    setting, _, section = control.id.partition(":")
    if not section:
        result.warnings.append(f"{mod.owner}: keymap id {control.id!r} has no ':Section'")
        return None
    user_vfs = f"{SETTINGS_ROOT}/{mod.folder}.ini"
    default_vfs = f"{CONFIG_ROOT}/{mod.folder}/settings.ini"
    user, user_losers = ini_value(vfs, user_vfs, section, setting, KIND, control.id, result)
    default, default_losers = ini_value(
        vfs, default_vfs, section, setting, KIND, control.id, result
    )
    candidates = [v for v in (user, default) if v is not None]
    if not candidates:
        # MCM Helper returns -1 for a setting it has no value for.
        ref = SourceRef(
            KIND,
            mod.config_vfs or default_vfs,
            resolve(vfs, mod.config_vfs or default_vfs),
            mod.owner,
            SetIn.MOD_DEFAULT,
            control.line,
            None,
            "",
            control.id,
        )
        return _Value(None, BindStatus.NO_KEY, ref, ())
    winner = candidates[0]
    code = parse_int(winner.entry.value)
    if code is None:
        result.warnings.append(
            f"{mod.owner}: {winner.ref.vfs_path} line {winner.entry.line} "
            f"is not an int ({winner.entry.value!r})"
        )
        return None
    layers = tuple(v.ref for v in candidates[1:] + user_losers + default_losers)
    if is_unbound(code):
        return _Value(None, BindStatus.UNBOUND, winner.ref, layers)
    status = BindStatus.SET_IN_GAME if user is not None else BindStatus.DEFAULT
    return _Value(code, status, winner.ref, layers)


def _pair(controls: list[KeymapControl]) -> tuple[dict[str, list[str]], list[str]]:
    """Pair modifier controls with key controls within each INI section.

    Returns ({key id: [modifier ids]}, [unpaired modifier ids]).
    """
    by_section: dict[str, list[KeymapControl]] = {}
    for c in controls:
        by_section.setdefault(c.id.partition(":")[2].casefold(), []).append(c)
    pairs: dict[str, list[str]] = {}
    unpaired: list[str] = []
    for group in by_section.values():
        keys = [c for c in group if modifier_base(c.id.partition(":")[0]) is None]
        for c in group:
            base = modifier_base(c.id.partition(":")[0])
            if base is None:
                continue
            if base:
                wanted = {base.casefold(), (base + "Key").casefold()}
                partners = [
                    k for k in keys if bare_name(k.id.partition(":")[0]).casefold() in wanted
                ]
            else:
                partners = keys if len(keys) == 1 else []
            if len(partners) == 1:
                pairs.setdefault(partners[0].id, []).append(c.id)
            else:
                unpaired.append(c.id)
    return pairs, unpaired


class McmKeymapsParser:
    name = KIND

    def parse(self, vfs: Vfs) -> ParseResult:
        result = ParseResult()
        for mod in load_mcm_mods(vfs, result):
            self._parse_mod(vfs, mod, result)
        return result

    def _parse_mod(self, vfs: Vfs, mod: McmMod, result: ParseResult):
        save = [c for c in mod.keymaps if c.source == SRC_SAVE]
        if save:
            result.cant_read.append(
                CantRead(
                    mod.owner,
                    f"{len(save)}{SAVE_LIMIT_SUFFIX}",
                )
            )
        controls = [c for c in mod.keymaps if c.source == SRC_INI]
        pairs, unpaired = _pair(controls)
        paired_mods = {m for ms in pairs.values() for m in ms}
        values = {c.id: _resolve(vfs, mod, c, result) for c in controls}
        # Two controls with the same label (OCPA: "Key" in two sections) get
        # their section appended so the rows can be told apart.
        labels = [mod.label(c.text) for c in controls]
        dupes = {t for t in labels if labels.count(t) > 1}
        action = {
            c.id: f"{t} ({c.id.partition(':')[2]})" if t in dupes else t
            for c, t in zip(controls, labels)
        }
        for c in controls:
            value = values[c.id]
            if value is None or c.id in paired_mods:
                continue
            if c.id in unpaired:
                if value.code is not None:
                    result.binds.append(
                        Keybind(
                            id=0,
                            mod=mod.owner,
                            action=action[c.id],
                            context=GAMEPLAY,
                            context_known=False,
                            chord=None,
                            status=value.status,
                            source=value.ref,
                            layers=value.layers,
                            unpaired_modifier=value.code,
                        )
                    )
                continue
            chord = None
            if value.code is not None:
                modifiers = frozenset(
                    values[m].code
                    for m in pairs.get(c.id, ())
                    if values[m] is not None and values[m].code is not None
                )
                chord = KeyChord(value.code, modifiers)
            result.binds.append(
                Keybind(
                    id=0,
                    mod=mod.owner,
                    action=action[c.id],
                    context=GAMEPLAY,
                    context_known=False,
                    chord=chord,
                    status=value.status,
                    source=value.ref,
                    layers=value.layers,
                    can_store_modifier=c.id in pairs,
                )
            )


PARSER = McmKeymapsParser()
