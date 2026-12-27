"""Read verified quest auto-properties from Skyrim SE Papyrus instances."""

from __future__ import annotations

import os
import struct
import zlib
from dataclasses import dataclass

from ..keycodes import is_valid_code
from ..model import GAMEPLAY, BindStatus, Keybind, KeyChord, ParseResult, SetIn, SourceRef
from ..vfs import Vfs, read_error
from .ess import Reader, Save, read_save
from .plugin_defaults import Rule, rules_for


def _slot(reader: Reader, rule: Rule) -> tuple[int, int, int]:
    """Find the declared integer and count inherited members before it."""
    if reader.short() not in (2, 3, 4, 5, 6):
        raise ValueError("unsupported Papyrus version")
    count = reader.uint()
    if count > 1_000_000:
        raise ValueError("unsupported Papyrus string count")
    strings = [reader.string().lower() for _ in range(count)]
    definitions = {}
    for _ in range(reader.uint()):
        name, parent = reader.uint(), reader.uint()
        if name in definitions:
            raise ValueError("duplicate script definition")
        definitions[name] = parent, reader.take(reader.uint() * 8)
    target_script = rule.script.lower().encode()
    names = [i for i in definitions if strings[i] == target_script]
    if len(names) != 1:
        raise ValueError("missing or ambiguous script definition")
    script = current = names[0]
    seen = set()
    slot = None
    total = 0
    target = f"::{rule.prop}_var".lower().encode()
    while strings[current]:
        if current in seen or current not in definitions:
            raise ValueError("invalid script hierarchy")
        seen.add(current)
        parent, fields = definitions[current]
        if current == script:
            for i, (name, kind) in enumerate(struct.iter_unpack("<II", fields)):
                if strings[name] == target:
                    if slot is not None or strings[kind] != b"int":
                        raise ValueError("expected one integer auto-property")
                    slot = i
        elif slot is not None:
            slot += len(fields) // 8
        total += len(fields) // 8
        current = parent
    if slot is None:
        raise ValueError("missing auto-property")
    return script, slot, total


def _instance(reader: Reader, save: Save, script: int, form: int) -> tuple[int, int]:
    """Match both script and attached quest, independent of file order."""
    count = reader.uint()
    records = reader.take(count * 20)
    match = None
    for eid, name, ref in struct.iter_unpack("<QI4x3sx", records):
        if name == script and save.resolve(int.from_bytes(ref, "big")) == form:
            if match is not None:
                raise ValueError("ambiguous quest instance")
            match = eid
    if not match:
        raise ValueError("quest instance not found")
    reader.take(reader.uint() * 12)  # references
    for _ in range(reader.uint()):  # arrays
        reader.take(8)
        kind = reader.byte()
        if kind in (1, 7):
            reader.take(4)
        reader.take(4)
    reader.take(4)  # runtime
    reader.take(reader.uint() * 5)  # active scripts
    return match, count


def _value(reader: Reader, selected: bool) -> int | None:
    """Advance by the serialized type. Only a Papyrus Int can be a key."""
    kind = reader.byte()
    if selected:
        if kind != 3:
            raise ValueError("saved property is not an integer")
        return int.from_bytes(reader.take(4), "little", signed=True)
    if kind in (0, 2, 3, 4, 5):
        reader.take(4)
    elif kind in (1, 7, 11, 17):
        reader.take(12)
    elif 12 <= kind <= 16:
        reader.take(8)
    else:
        raise ValueError(f"unsupported Papyrus variable type {kind}")
    return None


def saved_code(save: Save, rule: Rule) -> int:
    """Read the matching instance data by ID and verified member index."""
    form = save.form_id(rule.plugin, rule.local)
    reader = Reader(save.papyrus)
    script, slot, total = _slot(reader, rule)
    target, count = _instance(reader, save, script, form)
    code = None
    for _ in range(count):
        eid = int.from_bytes(reader.take(8), "little")
        flags = reader.byte()
        reader.take(12 if flags & 4 else 8)  # state and extra fields
        size = reader.uint()
        if eid == target and (size != total or code is not None):
            raise ValueError("ambiguous or inconsistent instance data")
        for index in range(size):
            value = _value(reader, eid == target and index == slot)
            if value is not None:
                code = value
    if code is None:
        raise ValueError("missing quest data")
    if not is_valid_code(code) and code not in (-1, 0, 255):
        raise ValueError(f"invalid saved key code {code}")
    return code


@dataclass(frozen=True)
class SaveKeysParser:
    """Optional worker-side reader for the dialog's selected save."""

    path: str
    profile: str
    other_save_source: bool = False
    name = "Skyrim save"

    def parse(self, vfs: Vfs) -> ParseResult:
        """Emit a saved key or an explicit clear for each supported quest."""
        result = ParseResult()
        filename = os.path.basename(self.path)
        enabled = []
        rules, _ = rules_for(vfs)
        for rule in rules:
            try:
                files = vfs.plugin_files(rule.plugin)
            except (ValueError, OSError):
                continue  # The plugin defaults parser reports the lookup error.
            if files and files[0][1]:
                enabled.append((rule, files[0][1][-1].origin))
        if not enabled:
            if not self.other_save_source:
                result.warnings.append(f"{filename}: no supported save-bound mods enabled")
            return result
        try:
            save = read_save(self.path)
        except (OSError, ValueError, struct.error, zlib.error) as exc:
            result.warnings.append(f"{filename}: {read_error(exc)}")
            return result
        for rule, owner in enabled:
            try:
                code = saved_code(save, rule)
            except (ValueError, IndexError, struct.error) as exc:
                result.warnings.append(f"{filename} / {rule.setting}: {read_error(exc)}")
                continue
            bound = is_valid_code(code)
            source = SourceRef(
                self.name,
                filename,
                self.path,
                self.profile,
                SetIn.SAVE,
                None,
                None,
                str(code),
                rule.setting,
            )
            result.binds.append(
                Keybind(
                    0,
                    owner,
                    rule.action,
                    GAMEPLAY,
                    True,
                    KeyChord(code) if bound else None,
                    BindStatus.SET_IN_GAME if bound else BindStatus.UNBOUND,
                    source,
                )
            )
        return result
