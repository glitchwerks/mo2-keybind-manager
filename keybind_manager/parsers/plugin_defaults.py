"""Verified starting keys on Papyrus quest scripts in enabled plugins."""

from __future__ import annotations

import json
import re
import struct
import zlib
from dataclasses import dataclass
from pathlib import Path

from ..keycodes import is_valid_code
from ..model import GAMEPLAY, BindStatus, Keybind, KeyChord, ParseResult, SetIn, SourceRef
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
        """Stable property identity shared with the save reader."""
        return (
            f"{self.plugin} / QUST {self.editor_id} ({self.local:06X}) / {self.script}.{self.prop}"
        )


RULES_PATH = Path(__file__).resolve().parents[1] / "rules" / "plugin_defaults.json"


def _rule(entry: object) -> Rule:
    fields = {"plugin", "local", "editor_id", "script", "prop", "action"}
    if not isinstance(entry, dict) or entry.keys() != fields:
        raise ValueError("expected plugin, local, editor_id, script, prop and action")
    if any(not isinstance(v, str) or not v.strip() or v != v.strip() for v in entry.values()):
        raise ValueError("expected nonempty strings without surrounding whitespace")
    if not re.fullmatch(r'[^<>:"/\\|?*\x00-\x1f]+\.es[mpl]', entry["plugin"], re.I):
        raise ValueError("expected a plugin filename")
    if not re.fullmatch(r"[0-9a-fA-F]{1,6}", entry["local"]) or not int(entry["local"], 16):
        raise ValueError("expected a nonzero local FormID in hex (up to six digits)")
    return Rule(**{**entry, "local": int(entry["local"], 16)})


def load_rules() -> tuple[list[Rule], list[str]]:
    """Keep valid mappings even when a neighboring entry is invalid."""
    try:
        entries = json.loads(RULES_PATH.read_text(encoding="utf-8-sig"))
        if not isinstance(entries, list):
            raise ValueError("expected a list of mappings")
    except (OSError, ValueError, RecursionError) as exc:
        return [], [f"plugin_defaults.json: {read_error(exc)}"]
    rules, warnings, seen = [], [], set()
    for index, entry in enumerate(entries, 1):
        try:
            rule = _rule(entry)
            identity = (
                rule.plugin.casefold(),
                rule.local,
                rule.script.casefold(),
                rule.prop.casefold(),
            )
            if identity in seen:
                raise ValueError("duplicate quest property")
            seen.add(identity)
            rules.append(rule)
        except ValueError as exc:
            warnings.append(f"plugin_defaults.json entry {index}: {exc}")
    return rules, warnings


def rules_for(vfs: Vfs) -> tuple[list[Rule], list[str]]:
    """Use the captured mappings for both parsers on the worker thread."""
    captured = getattr(vfs, "plugin_rules", None)
    return captured if captured is not None else load_rules()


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
            result.warnings.append(f"{name} ({rule.setting}): {read_error(exc)}")
            return
        source = SourceRef(
            "Quest script",
            name,
            winner.real_path,
            winner.origin,
            SetIn.PLUGIN_DEFAULT,
            None,
            None,
            str(code),
            rule.setting,
        )
        result.binds.append(
            Keybind(
                0,
                origins[-1].origin,
                rule.action,
                GAMEPLAY,
                True,
                KeyChord(code) if is_valid_code(code) else None,
                BindStatus.PLUGIN_DEFAULT,
                source,
            )
        )
        return


class PluginDefaultsParser:
    """Resolve only properties with evidence of keybind use."""

    name = "Plugin defaults"

    def parse(self, vfs: Vfs) -> ParseResult:
        """Read enabled declarations and patches in the captured profile."""
        result = ParseResult()
        rules, warnings = rules_for(vfs)
        result.warnings.extend(warnings)
        for rule in rules:
            try:
                files = vfs.plugin_files(rule.plugin)
            except (ValueError, OSError) as exc:
                result.warnings.append(f"{rule.plugin}: {read_error(exc)}")
                continue
            _read(rule, files, result)
        return result


PARSER = PluginDefaultsParser()
