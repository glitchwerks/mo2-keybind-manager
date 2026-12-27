"""ReShade hotkeys from ReShade.ini ``[INPUT]``.

Each ``Key*`` value is ``vk,ctrl,shift,alt``: a Windows virtual-key code and
three 0/1 modifier flags. A key code of 0 means no key. The flags do not say
which side, so they are read as the left keys (LCtrl, LShift, LAlt).
"""

from __future__ import annotations

from ..keycodes import parse_int, vk_to_dik
from ..model import ParseResult
from ..vfs import Vfs
from .game_root import action_name, add_bind, read_section

KIND = "ReShade"
FILE = "ReShade.ini"
FLAG_CODES = (29, 42, 56)  # ctrl, shift, alt


class ReShadeParser:
    name = KIND

    def parse(self, vfs: Vfs) -> ParseResult:
        result = ParseResult()
        for entry, ref, layers in read_section(vfs, FILE, "INPUT", KIND, result):
            if not entry.key.casefold().startswith("key"):
                continue
            parts = [parse_int(p) for p in entry.value.split(",")]
            vk = parts[0] if parts else None
            if vk is None or None in parts or (vk and vk_to_dik(vk) is None):
                result.warnings.append(
                    f"ReShade: {FILE} line {entry.line}: {entry.key} value "
                    f"{entry.value!r} is not a key"
                )
                continue
            mods = {code for flag, code in zip(parts[1:4], FLAG_CODES) if flag}
            add_bind(
                result, action_name(entry.key), ref, layers, vk_to_dik(vk) if vk else None, mods
            )
        return result


PARSER = ReShadeParser()
