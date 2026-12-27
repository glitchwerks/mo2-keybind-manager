"""Experimental reader for SKSE core key and control subscriptions, version 1.

The co-save stores event recipient handles, not action or chord descriptions.
The plugin hint identifies the embedded form's declaring plugin; a script on
that form may belong to a different mod.
"""

from __future__ import annotations

import struct
from dataclasses import dataclass
from pathlib import Path

from .ess import Reader
from .skse_cosave import iter_records

CORE_UID = bytes(4)
SECTIONS = {b"RYEK": "key", b"RLTC": "control"}
MAX_RECIPIENTS_PER_RECORD = 4096
MAX_REGISTRATIONS = 65536


@dataclass(frozen=True)
class Registration:
    """A saved subscription and its provisional recipient plugin."""

    event: str
    value: int | str
    handle: int
    form_plugin_hint: str | None


def _plugin_table(payload: memoryview) -> dict[int, str]:
    """Decode the current SKSE PLGN record's full and light slots."""
    src = Reader(payload)
    plugins = {}
    names = set()
    for _ in range(struct.unpack("<H", src.take(2))[0]):
        index = src.byte()
        if index == 0xFF:
            raise ValueError("invalid SKSE plugin index")
        if index == 0xFE:
            light = struct.unpack("<H", src.take(2))[0]
            if light > 0xFFF:
                raise ValueError("invalid SKSE light plugin index")
            index = 0xFE000000 | (light << 12)
        else:
            index <<= 24
        length = struct.unpack("<H", src.take(2))[0]
        name = bytes(src.take(length)).decode("utf-8")
        if not name or index in plugins or name.casefold() in names:
            raise ValueError("ambiguous SKSE plugin table")
        plugins[index] = name
        names.add(name.casefold())
    if src.pos != len(payload):
        raise ValueError("invalid SKSE plugin table size")
    return plugins


def _recipient_plugin(handle: int, plugins: dict[int, str]) -> str | None:
    """Find a plugin hint using SKSE's embedded form-index convention."""
    form = handle & 0xFFFFFFFF
    index = form >> 24
    if index == 0xFF or form == 0:
        return None
    base = form & 0xFFFFF000 if index == 0xFE else index << 24
    return plugins.get(base)


def _subscriptions(payload: memoryview, event: str, remaining: int) -> tuple[int | str, list[int]]:
    """Read one bounded REGS record, rejecting partial and duplicate recipients."""
    src = Reader(payload)
    if event == "key":
        value = struct.unpack("<I", src.take(4))[0]
    else:
        length = struct.unpack("<H", src.take(2))[0]
        if length > 256:
            raise ValueError("invalid SKSE control name")
        value = bytes(src.take(length)).decode("utf-8")
    count = struct.unpack("<I", src.take(4))[0]
    if count > MAX_RECIPIENTS_PER_RECORD:
        raise ValueError("SKSE per-record recipient limit exceeded")
    if count > remaining:
        raise ValueError("SKSE aggregate registration limit exceeded")
    handles = [handle for (handle,) in struct.iter_unpack("<Q", src.take(count * 8))]
    if not handles or len(set(handles)) != count or src.pos != len(payload):
        raise ValueError("invalid SKSE recipient list")
    return value, handles


def read_registrations(path: Path) -> list[Registration]:
    """Read current KEYR/CTLR sections from a Skyrim SE/AE SKSE co-save.

    Preserve raw key values, including invalid or sentinel values, for auditing.
    A complete, well-formed core block is required before returning evidence.
    """
    plugins = None
    event = None
    seen = set()
    values = set()
    rows = []
    for tag, version, payload in iter_records(path, CORE_UID, label="SKSE core"):
        if event is not None:
            if version != 1:
                raise ValueError("unsupported SKSE registration version")
            if tag == b"EGER" and not payload:
                event = None
                continue
            if tag != b"SGER":
                raise ValueError("invalid SKSE registration section")
            value, handles = _subscriptions(payload, event, MAX_REGISTRATIONS - len(rows))
            if value in values:
                raise ValueError("duplicate SKSE registration key or control")
            values.add(value)
            rows.extend((event, value, handle) for handle in handles)
        elif tag == b"NGLP":
            if version != 0 or plugins is not None:
                raise ValueError("unsupported or duplicate SKSE plugin table")
            plugins = _plugin_table(payload)
        elif tag in SECTIONS:
            if tag in seen or version != 1 or payload:
                raise ValueError("unsupported or duplicate SKSE registration section")
            seen.add(tag)
            event = SECTIONS[tag]
            values.clear()
    if plugins is None or event is not None or seen != set(SECTIONS):
        raise ValueError("incomplete SKSE core registration data")
    return [
        Registration(event, value, handle, _recipient_plugin(handle, plugins))
        for event, value, handle in rows
    ]
