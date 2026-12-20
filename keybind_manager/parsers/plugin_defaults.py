"""Verified starting keys on Papyrus quest scripts in enabled plugins."""
from __future__ import annotations

import struct
import zlib
from dataclasses import dataclass

from ..keycodes import is_valid_code
from ..model import (GAMEPLAY, BindStatus, Keybind, KeyChord, ParseResult,
                     SetIn, SourceRef)
from ..vfs import PluginFiles, Vfs, read_error
from .quest_records import integer, quest


@dataclass(frozen=True)
class Rule:
    """One verified control, identified independently of the winning file."""

    plugin: str
    local: int
    editor_id: str
    script: str
    prop: str
    action: str

    @property
    def setting(self) -> str:
        """Stable property identity shared with a future save reader."""
        return (f"{self.plugin} / QUST {self.editor_id} ({self.local:06X})"
                f" / {self.script}.{self.prop}")


RULES = (
    # #38: OBody NG 5.2.0 passes this single scan code to its DLL on load.
    Rule("OBody.esp", 0xD6A, "OBodyNGQuest", "OBodyNGScript", "PresetKey",
         "Presets list key"),
)


def _read(rule: Rule, files: PluginFiles, result: ParseResult) -> None:
    """Stop at the last matching record, even if it clears the property."""
    if not files:
        return
    declaring, origins = files[0]
    if not origins or declaring.casefold() != rule.plugin.casefold():
        result.warnings.append(f"{rule.plugin}: missing declaring plugin")
        return
    for name, copies in reversed(files):
        try:
            if not copies:
                raise ValueError("missing plugin file")
            winner = copies[0]
            data = quest(winner.real_path, name, rule.plugin, rule.local)
            if data is None:
                continue
            code = integer(data, rule.editor_id, rule.script, rule.prop)
            if code is None:
                return
            if not is_valid_code(code) and code not in (-1, 0, 255):
                raise ValueError(f"invalid key code {code}")
        except (OSError, ValueError, struct.error, zlib.error) as exc:
            result.warnings.append(
                f"{name} ({rule.setting}): {read_error(exc)}")
            return
        source = SourceRef("Quest script", name, winner.real_path,
                           winner.origin, SetIn.PLUGIN_DEFAULT, None, None,
                           str(code), rule.setting)
        result.binds.append(Keybind(
            0, origins[-1].origin, rule.action, GAMEPLAY, True,
            KeyChord(code) if is_valid_code(code) else None,
            BindStatus.PLUGIN_DEFAULT, source))
        return


class PluginDefaultsParser:
    """Resolve only properties with evidence of keybind use."""

    name = "Plugin defaults"

    def parse(self, vfs: Vfs) -> ParseResult:
        """Read enabled declarations and patches in the captured profile."""
        result = ParseResult()
        for rule in RULES:
            _read(rule, vfs.plugin_files(rule.plugin), result)
        return result


PARSER = PluginDefaultsParser()
