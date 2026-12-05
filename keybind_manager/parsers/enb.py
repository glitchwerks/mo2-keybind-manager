"""ENB hotkeys from enblocal.ini ``[INPUT]``.

Values are Windows virtual-key codes. ``KeyCombination`` (Shift by default)
is held with the keys ENB documents as combinations: KeyUseEffect (toggle
ENB), KeyFPSLimit, KeyBruteForce and KeyEditor (Shift + Enter). The others
(KeyShowFPS, KeyScreenshot, KeyFreeVRAM, KeyReadConfig, ...) work alone.
A value of 0 means no key. Every other ``Key*`` setting is read as a single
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
WITH_COMBINATION = frozenset({"keyuseeffect", "keyfpslimit", "keybruteforce", "keyeditor"})


class EnbParser:
    name = KIND

    def parse(self, vfs: Vfs) -> ParseResult:
        result = ParseResult()
        entries = read_section(vfs, FILE, "INPUT", KIND, result)
        values = {e.key.casefold(): e for e, _, _ in entries}
        combo = None
        if COMBINATION in values:
            vk = parse_int(values[COMBINATION].value)
            combo = vk_to_dik(vk) if vk else None
        for entry, ref, layers in entries:
            key = entry.key.casefold()
            if not key.startswith("key") or key == COMBINATION:
                continue
            vk = parse_int(entry.value)
            if vk is None or (vk and vk_to_dik(vk) is None):
                result.warnings.append(
                    f"ENB: {FILE} line {entry.line}: {entry.key} value {entry.value!r} "
                    "is not a known key")
                continue
            mods = {combo} if combo and key in WITH_COMBINATION else set()
            add_bind(result, KIND, action_name(entry.key), ref, layers,
                     vk_to_dik(vk) if vk else None, mods)
        return result


PARSER = EnbParser()
