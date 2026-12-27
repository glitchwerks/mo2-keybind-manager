"""ENB hotkeys from enblocal.ini ``[INPUT]``.

Values are Windows virtual-key codes. ``KeyCombination`` (Shift by default)
is held with the keys ENB documents as combinations: KeyUseEffect (toggle
ENB), KeyFPSLimit, KeyBruteForce and KeyEditor (Shift + Enter). The others
(KeyShowFPS, KeyScreenshot, KeyFreeVRAM, KeyReadConfig, ...) work alone.
A value of 0 means no key; ``KeyCombination=0`` means no modifier. Every other ``Key*`` setting is read as a single
key, so keys added by newer ENB versions still show up.
"""

from __future__ import annotations

from ..keycodes import parse_int, vk_to_dik
from ..model import ParseResult
from ..vfs import Vfs
from .game_root import action_name, add_bind, read_section

KIND = "ENB"
FILE = "enblocal.ini"
COMBINATION = "keycombination"
SHIFT = 42  # KeyCombination's default (VK 16) when the setting is absent
WITH_COMBINATION = frozenset({"keyuseeffect", "keyfpslimit", "keybruteforce", "keyeditor"})


class EnbParser:
    name = KIND

    def parse(self, vfs: Vfs) -> ParseResult:
        result = ParseResult()
        entries = read_section(vfs, FILE, "INPUT", KIND, result)
        values = {e.key.casefold(): e for e, _, _ in entries}
        combo, combo_ok = SHIFT, True
        if COMBINATION in values:
            entry = values[COMBINATION]
            vk = parse_int(entry.value)
            combo_ok = vk is not None and (not vk or vk_to_dik(vk) is not None)
            if not combo_ok:
                result.warnings.append(
                    f"ENB: {FILE} line {entry.line}: KeyCombination value {entry.value!r} "
                    "is not a known key; skipping the keys held with it"
                )
            combo = vk_to_dik(vk) if combo_ok and vk else None
        for entry, ref, layers in entries:
            key = entry.key.casefold()
            if not key.startswith("key") or key == COMBINATION:
                continue
            if key in WITH_COMBINATION and not combo_ok:
                continue
            vk = parse_int(entry.value)
            if vk is None or (vk and vk_to_dik(vk) is None):
                result.warnings.append(
                    f"ENB: {FILE} line {entry.line}: {entry.key} value {entry.value!r} "
                    "is not a known key"
                )
                continue
            mods = {combo} if combo and key in WITH_COMBINATION else set()
            add_bind(
                result, action_name(entry.key), ref, layers, vk_to_dik(vk) if vk else None, mods
            )
        return result


PARSER = EnbParser()
