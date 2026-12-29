"""Inventory SKSE co-save records without exporting payloads or save identities."""

from __future__ import annotations

import argparse
import hashlib
import json
import struct
from pathlib import Path

from keybind_manager.handlers.extended_hotkeys import _assignments
from keybind_manager.keycodes import is_valid_code
from keybind_manager.parsers.ess import LIMIT
from keybind_manager.parsers.skse_cosave import RecordInfo, inventory_records
from keybind_manager.parsers.skse_registration import CORE_UID, SECTIONS, read_registrations
from keybind_manager.vfs import read_error

EHS_UID = b"SKHE"


def _fingerprint(path: Path) -> bytes:
    """Check for a changed source across the catalog's independent read passes."""
    digest = hashlib.sha256()
    remaining = LIMIT
    with path.open("rb") as file:
        while chunk := file.read(min(remaining + 1, 1024 * 1024)):
            remaining -= len(chunk)
            if remaining < 0:
                raise ValueError("co-save exceeds 128 MiB")
            digest.update(chunk)
    return digest.digest()


def _core(path: Path, records: tuple[RecordInfo, ...]) -> tuple[dict, dict[int, str]]:
    """Classify core records only if the existing registration decoder accepts them."""
    core = [record for record in records if record.uid == CORE_UID]
    if not core:
        return {"status": "absent"}, {}
    try:
        subscriptions = read_registrations(path)
    except (ValueError, UnicodeError, struct.error):
        return {"status": "invalid", "reason": "Core registration decoder rejected records"}, {}
    keys = [row for row in subscriptions if row.event == "key"]
    summary = {
        "status": "verified",
        "key_subscriptions": len(keys),
        "valid_key_subscriptions": sum(is_valid_code(row.value) for row in keys),
        "control_subscriptions": sum(row.event == "control" for row in subscriptions),
        "distinct_recipients": len({row.handle for row in subscriptions}),
        "distinct_form_plugin_hints": len(
            {row.form_plugin_hint for row in subscriptions if row.form_plugin_hint is not None}
        ),
        "unresolved_subscriptions": sum(row.form_plugin_hint is None for row in subscriptions),
    }
    labels = {}
    section = None
    for record in core:
        if record.tag in SECTIONS:
            section = SECTIONS[record.tag]
            labels[record.offset] = f"skse_core_{section}_start"
        elif section is not None:
            if record.tag == b"SGER":
                labels[record.offset] = f"skse_core_{section}_subscriptions"
            elif record.tag == b"EGER":
                labels[record.offset] = f"skse_core_{section}_end"
                section = None
        elif record.tag == b"NGLP":
            labels[record.offset] = "skse_core_plugin_table"
    return summary, labels


def _ehs(path: Path, records: tuple[RecordInfo, ...]) -> tuple[dict, dict[int, str]]:
    """Classify only EHS records accepted by its existing v2 assignment reader."""
    ehs = [record for record in records if record.uid == EHS_UID]
    if not ehs:
        return {"status": "absent"}, {}
    try:
        assignments = _assignments(path, "Extended Hotkey System", "")
    except (ValueError, struct.error):
        return {"status": "invalid", "reason": "EHS assignment decoder rejected records"}, {}
    return {"status": "verified", "count": len(assignments)}, dict.fromkeys(
        (record.offset for record in ehs), "extended_hotkey_system_v2"
    )


def _fourcc(raw: bytes) -> str | None:
    """Provide on-disk spelling for readable IDs, retaining hex for all IDs."""
    return raw.decode("ascii") if all(32 <= value <= 126 for value in raw) else None


def catalog(path: Path) -> dict:
    """Return sanitized record metadata and counts from verified known decoders.

    Unknown record bytes are never interpreted as keys. The report carries no
    save path, save name, raw payload, recipient handle or plugin hint names.
    """
    before = _fingerprint(path)
    records = inventory_records(path)
    core, core_labels = _core(path, records)
    ehs, ehs_labels = _ehs(path, records)
    if _fingerprint(path) != before:
        raise ValueError("co-save changed during catalog")

    labels = core_labels | ehs_labels
    groups = {}
    for record in records:
        schema = labels.get(record.offset, "unknown")
        key = (record.uid, record.tag, record.version, schema)
        group = groups.setdefault(
            key,
            {
                "uid_hex": record.uid.hex().upper(),
                "uid_fourcc_on_disk": _fourcc(record.uid),
                "tag_hex": record.tag.hex().upper(),
                "tag_fourcc_on_disk": _fourcc(record.tag),
                "version": record.version,
                "schema": schema,
                "count": 0,
                "payload_bytes": 0,
                "records": [],
            },
        )
        group["count"] += 1
        group["payload_bytes"] += record.length
        group["records"].append({"offset": record.offset, "length": record.length})
    uid_set = {record.uid for record in records}
    return {
        "record_count": len(records),
        "nonempty_plugin_count": len(uid_set),
        "unknown_record_count": len(records) - len(labels),
        "unresolved_plugin_uids": sorted(
            uid.hex().upper() for uid in uid_set - {CORE_UID, EHS_UID}
        ),
        "core_registrations": core,
        "ehs_assignments": ehs,
        "groups": [groups[key] for key in sorted(groups)],
    }


def main(argv: list[str] | None = None) -> None:
    """Write a sanitized local metadata catalog, optionally to a JSON file."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("cosave", type=Path)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args(argv)
    try:
        if args.output is not None and (
            args.output.resolve() == args.cosave.resolve()
            or (args.output.exists() and args.cosave.samefile(args.output))
        ):
            raise ValueError("Output must be distinct from the input co-save")
        report = catalog(args.cosave)
        if args.output is None:
            print(json.dumps(report, indent=2))
        else:
            args.output.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
            summary = {key: value for key, value in report.items() if key != "groups"}
            print(json.dumps(summary, indent=2))
    except (ValueError, OSError, struct.error) as exc:
        parser.error(read_error(exc))


if __name__ == "__main__":
    main()
