"""Create correlated passive snapshot requests and validate private native reports.

The native companion checks the loaded save stem and echoes the requested
fingerprints. Neither a matching request nor this validator attests to the
file actually loaded by Skyrim, or to the persistence of a live observation.
"""

from __future__ import annotations

import argparse
import json
import re
import secrets
from collections import Counter
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from keybind_manager.parsers.skse_registration import read_registrations
from tools.probe_key_registrations import save_digest

SCHEMA = "KBM-PASSIVE1"
MAX_REQUEST_BYTES = 100_000
MAX_REPORT_BYTES = 16 * 1024 * 1024
MAX_EVENTS = 4096
CAPABILITIES = {
    "recipient_snapshot",
    "control_map_raw",
    "registration_descriptors",
    "registration_hook",
    "passive_mcm",
}
KINDS = {
    "recipient": {"resolve"},
    "control_map": {"mapping"},
    "native_descriptor": {"descriptor"},
    "registration_change": {
        "register_key",
        "unregister_key",
        "unregister_all_keys",
        "register_control",
        "unregister_control",
        "unregister_all_controls",
    },
}
DESCRIPTOR_CLASSES = ("Form", "Alias", "ActiveMagicEffect")
DESCRIPTOR_FUNCTIONS = (
    "RegisterForKey",
    "UnregisterForKey",
    "UnregisterForAllKeys",
    "RegisterForControl",
    "UnregisterForControl",
    "UnregisterForAllControls",
)
EVENT_CAPABILITY = {
    "recipient": "recipient_snapshot",
    "control_map": "control_map_raw",
    "native_descriptor": "registration_descriptors",
}
STRING_FIELDS = (
    "attached_script",
    "caller_script",
    "caller_function",
    "control",
    "declaring_script",
    "function",
    "detail",
)
NUMERIC_FIELDS = {
    "raw_key": (0, 0xFFFFFFFF),
    "context": (0, 16),
    "device": (0, 2),
    "raw_modifier": (0, 0xFFFF),
    "index_in_context": (-128, 127),
    "group_flags": (0, 0xFFFFFFFF),
    "parameter_count": (0, 0xFFFFFFFF),
    "parameter_type": (0, 16),
    "return_type": (0, 16),
}
BOOL_FIELDS = ("remappable", "linked", "native", "is_static")


def _hex(value: object, length: int) -> bool:
    return isinstance(value, str) and re.fullmatch(rf"[0-9a-f]{{{length}}}", value) is not None


def _int(value: Any, low: int, high: int) -> bool:
    return type(value) is int and low <= value <= high


@dataclass(frozen=True)
class PassiveRequest:
    id: str
    profile: str
    load_order: str
    source: str
    ess_digest: str
    cosave_digest: str
    save: str
    handles: tuple[int, ...]

    def __post_init__(self) -> None:
        hashes = (self.profile, self.load_order, self.source, self.ess_digest, self.cosave_digest)
        if not _hex(self.id, 32) or not all(_hex(value, 64) for value in hashes):
            raise ValueError("Invalid passive request identity")
        if (
            not self.save
            or self.save in {".", ".."}
            or any(ord(c) < 32 or c in "/\\:" for c in self.save)
            or len(self.save.encode("utf-8")) > 512
        ):
            raise ValueError("Invalid passive request save stem")
        if (
            len(self.handles) > MAX_EVENTS
            or len(set(self.handles)) != len(self.handles)
            or not all(_int(handle, 0, 0xFFFFFFFFFFFFFFFF) for handle in self.handles)
        ):
            raise ValueError("Invalid passive request handles")

    def encode(self) -> bytes:
        """Render the line-oriented native request protocol."""
        lines = [
            SCHEMA,
            self.id,
            self.profile,
            self.load_order,
            self.source,
            self.ess_digest,
            self.cosave_digest,
            self.save,
            *(f"{handle:016x}" for handle in self.handles),
        ]
        return ("\n".join(lines) + "\n").encode("utf-8")


@dataclass(frozen=True)
class PassiveReport:
    session_id: str
    load_generation: int
    request: PassiveRequest
    runtime: str
    skse_version: str
    plugin_version: str
    loaded: bool
    complete: bool
    dropped_events: int
    capabilities: tuple[dict, ...]
    events: tuple[dict, ...]

    @property
    def identity_verified(self) -> bool:
        """This report validates expected metadata only."""
        return False


def _read_bounded(path: Path, limit: int) -> bytes:
    with path.open("rb") as stream:
        data = stream.read(limit + 1)
    if len(data) > limit:
        raise ValueError("Passive evidence exceeds size limit")
    return data


def read_request(path: Path) -> PassiveRequest:
    """Parse a preserved request without including private values in diagnostics."""
    lines = _read_bounded(path, MAX_REQUEST_BYTES).decode("utf-8").split("\n")
    if lines[-1] == "":
        lines.pop()
    if len(lines) < 8 or lines[0] != SCHEMA or not all(_hex(h, 16) for h in lines[8:]):
        raise ValueError("Invalid passive request")
    return PassiveRequest(*lines[1:8], tuple(int(handle, 16) for handle in lines[8:]))


def create_request(
    ess: Path, cosave: Path, profile: str, load_order: str, source: str, output: Path
) -> PassiveRequest:
    """Create a new request preserving the selected saves, with saved recipient handles."""
    if ess.suffix.casefold() != ".ess" or cosave.suffix.casefold() != ".skse":
        raise ValueError("Expected an ESS and matching SKSE co-save")
    if ess.stem != cosave.stem or ess.parent.resolve() != cosave.parent.resolve():
        raise ValueError("Expected a matching co-save beside the selected ESS")
    for path in (ess, cosave):
        if output.resolve() == path.resolve() or (output.exists() and output.samefile(path)):
            raise ValueError("Output must be distinct from the selected save files")
    expected = PassiveRequest(
        secrets.token_hex(16),
        profile,
        load_order,
        source,
        save_digest(ess),
        save_digest(cosave),
        ess.stem,
        tuple(sorted({row.handle for row in read_registrations(cosave)})),
    )
    if save_digest(ess) != expected.ess_digest or save_digest(cosave) != expected.cosave_digest:
        raise ValueError("Selected save files changed while preparing passive request")
    output.write_bytes(expected.encode())
    return expected


def _unique_object(pairs: list[tuple[str, Any]]) -> dict:
    value = {}
    for key, item in pairs:
        if key in value:
            raise ValueError("Duplicate JSON field in passive evidence")
        value[key] = item
    return value


def _capabilities(rows: Any) -> dict[str, dict]:
    if not isinstance(rows, list) or len(rows) != len(CAPABILITIES):
        raise ValueError("Invalid passive capability list")
    result = {}
    for row in rows:
        if (
            not isinstance(row, dict)
            or not isinstance(row.get("name"), str)
            or row["name"] not in CAPABILITIES
            or row["name"] in result
            or row.get("status") not in ("observed", "partial", "unavailable")
            or not isinstance(row.get("detail"), str)
            or len(row["detail"]) > 1024
        ):
            raise ValueError("Invalid or duplicate passive capability")
        result[row["name"]] = row
    return result


def _event(row: Any, sequence: int, expected_handles: set[int]) -> None:
    if (
        not isinstance(row, dict)
        or not _int(row.get("seq"), sequence, sequence)
        or not isinstance(row.get("kind"), str)
        or row["kind"] not in KINDS
        or not isinstance(row.get("operation"), str)
        or row["operation"] not in KINDS[row["kind"]]
    ):
        raise ValueError("Invalid passive event or sequence")
    for field in ("saved_handle", "receiver_handle"):
        if row.get(field) is not None and not _hex(row[field], 16):
            raise ValueError("Invalid passive event handle")
    for field in STRING_FIELDS:
        value = row.get(field)
        if value is not None and (not isinstance(value, str) or len(value) > 384):
            raise ValueError("Invalid passive event text")
    for field, bounds in NUMERIC_FIELDS.items():
        if row.get(field) is not None and not _int(row[field], *bounds):
            raise ValueError("Invalid passive event integer")
    for field in BOOL_FIELDS:
        if row.get(field) is not None and type(row[field]) is not bool:
            raise ValueError("Invalid passive event flag")
    kind, operation = row["kind"], row["operation"]
    if kind == "recipient":
        saved = row.get("saved_handle")
        if saved is None or int(saved, 16) not in expected_handles:
            raise ValueError("Unrequested passive recipient")
        if row.get("attached_script") and row.get("receiver_handle") is None:
            raise ValueError("Attached script without a resolved recipient")
    if kind == "control_map" and (
        not row.get("control")
        or any(row.get(field) is None for field in ("context", "device", "raw_key"))
        or row["raw_key"] > 0xFFFF
    ):
        raise ValueError("Incomplete raw control mapping")
    if kind == "native_descriptor" and (
        row.get("declaring_script") not in DESCRIPTOR_CLASSES
        or row.get("function") not in DESCRIPTOR_FUNCTIONS
    ):
        raise ValueError("Unexpected native descriptor")
    if kind == "registration_change":
        if operation in ("register_key", "unregister_key"):
            valid = row.get("raw_key") is not None and row.get("control") is None
        elif operation in ("register_control", "unregister_control"):
            valid = bool(row.get("control")) and row.get("raw_key") is None
        else:
            valid = row.get("raw_key") is None and row.get("control") is None
        if not valid:
            raise ValueError("Invalid registration operation value")


def _descriptor_matches(row: dict) -> bool:
    """Check the allowlisted native signatures reported by snapshot version 0.3.0."""
    name = row["function"]
    all_values = "All" in name
    return (
        row.get("native") is True
        and row.get("is_static") is False
        and row.get("parameter_count") == (0 if all_values else 1)
        and row.get("parameter_type") == (None if all_values else 3 if "Key" in name else 2)
        and row.get("return_type") == 0
        and row.get("detail") == "metadata_matches_expected; ABI not proven"
    )


def _read_snapshot_report(path: Path, expected: PassiveRequest) -> PassiveReport:
    """Validate the anticipated snapshot event structure against a request."""
    try:
        data = json.loads(_read_bounded(path, MAX_REPORT_BYTES), object_pairs_hook=_unique_object)
    except (UnicodeError, RecursionError, json.JSONDecodeError) as exc:
        raise ValueError("Invalid passive JSON evidence") from exc
    if not isinstance(data, dict) or data.get("schema") != SCHEMA:
        raise ValueError("Unsupported passive evidence schema")
    if (
        data.get("request_id") != expected.id
        or data.get("profile_fingerprint") != expected.profile
        or data.get("load_order_sha256") != expected.load_order
        or data.get("source_fingerprint") != expected.source
        or not _hex(data.get("session_id"), 32)
        or not _int(data.get("load_generation"), 1, 0xFFFFFFFFFFFFFFFF)
    ):
        raise ValueError("Unmatched passive report identity")
    scope = data.get("expected_save")
    if (
        not isinstance(scope, dict)
        or scope.get("save_name") != expected.save
        or scope.get("ess_sha256") != expected.ess_digest
        or scope.get("cosave_sha256") != expected.cosave_digest
        or scope.get("identity_verified") is not False
    ):
        raise ValueError("Unmatched or unsupported passive save identity")
    for field in ("runtime", "skse_version", "plugin_version"):
        if not isinstance(data.get(field), str) or not re.fullmatch(r"\d+\.\d+\.\d+", data[field]):
            raise ValueError("Invalid passive build identity")
    if data["plugin_version"] != "0.3.0":
        raise ValueError("Unsupported passive snapshot capability contract")
    if (
        type(data.get("loaded")) is not bool
        or type(data.get("complete")) is not bool
        or not _int(data.get("dropped_events"), 0, 0xFFFFFFFFFFFFFFFF)
    ):
        raise ValueError("Invalid passive completion metadata")
    capabilities = _capabilities(data.get("capabilities"))
    if any(
        capabilities[name]["status"] != "unavailable"
        for name in ("registration_hook", "passive_mcm")
    ):
        raise ValueError("Passive snapshot 0.3.0 cannot observe registration or MCM calls")
    if capabilities["control_map_raw"]["status"] == "observed":
        raise ValueError("Passive snapshot 0.3.0 reports only provisional control-map mappings")
    if not data["loaded"] and any(row["status"] != "unavailable" for row in capabilities.values()):
        raise ValueError("Failed load cannot observe runtime capabilities")
    complete = (
        data["loaded"]
        and data["dropped_events"] == 0
        and all(row["status"] == "observed" for row in capabilities.values())
    )
    if complete != data["complete"]:
        raise ValueError("Contradictory passive completion metadata")
    events = data.get("events")
    if not isinstance(events, list) or len(events) > MAX_EVENTS or (events and not data["loaded"]):
        raise ValueError("Invalid passive events")
    if events and (data["runtime"] != "1.5.97" or data["skse_version"] != "2.0.20"):
        raise ValueError("Unvalidated passive runtime has observations")
    expected_handles = set(expected.handles)
    seen_handles = set()
    receivers: dict[int, str | None] = {}
    descriptors: set[tuple[str, str]] = set()
    for sequence, event in enumerate(events, 1):
        _event(event, sequence, expected_handles)
        capability = EVENT_CAPABILITY.get(event["kind"])
        if capability is None or capabilities[capability]["status"] == "unavailable":
            raise ValueError("Passive event without a supported snapshot capability")
        if event["kind"] == "recipient":
            handle = int(event["saved_handle"], 16)
            receiver = event.get("receiver_handle")
            if handle in receivers and receivers[handle] != receiver:
                raise ValueError("Inconsistent resolved recipient")
            receivers[handle] = receiver
            seen_handles.add(handle)
        if event["kind"] == "native_descriptor":
            identity = (event["declaring_script"], event["function"])
            if identity in descriptors:
                raise ValueError("Duplicate passive native descriptor")
            descriptors.add(identity)
            if capabilities["registration_descriptors"][
                "status"
            ] == "observed" and not _descriptor_matches(event):
                raise ValueError("Observed descriptor inventory contains a mismatched signature")
    if capabilities["registration_descriptors"]["status"] == "observed" and descriptors != {
        (script, function) for script in DESCRIPTOR_CLASSES for function in DESCRIPTOR_FUNCTIONS
    }:
        raise ValueError("Incomplete observed native descriptor inventory")
    if (
        capabilities["recipient_snapshot"]["status"] == "observed"
        and seen_handles != expected_handles
    ):
        raise ValueError("Incomplete observed recipient inventory")
    return PassiveReport(
        data["session_id"],
        data["load_generation"],
        expected,
        data["runtime"],
        data["skse_version"],
        data["plugin_version"],
        data["loaded"],
        data["complete"],
        data["dropped_events"],
        tuple(capabilities.values()),
        tuple(events),
    )


def read_passive_report(path: Path, expected: PassiveRequest) -> PassiveReport:
    """Accept only the actual unavailable-only 0.3.0 producer contract."""
    report = _read_snapshot_report(path, expected)
    if report.events or any(row["status"] != "unavailable" for row in report.capabilities):
        raise ValueError("Passive scaffold 0.3.0 cannot emit live observations")
    return report


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    request = commands.add_parser("request", help="create an opt-in passive request")
    request.add_argument("ess", type=Path)
    request.add_argument("cosave", type=Path)
    request.add_argument("--profile-fingerprint", required=True)
    request.add_argument("--load-order-sha256", required=True)
    request.add_argument("--source-fingerprint", required=True)
    request.add_argument("--output", required=True, type=Path)
    analyze = commands.add_parser("analyze", help="print only sanitized snapshot counts")
    analyze.add_argument("request", type=Path)
    analyze.add_argument("runtime", type=Path)
    analyze.add_argument("ess", type=Path)
    analyze.add_argument("cosave", type=Path)
    args = parser.parse_args(argv)
    if args.command == "request":
        result = create_request(
            args.ess,
            args.cosave,
            args.profile_fingerprint,
            args.load_order_sha256,
            args.source_fingerprint,
            args.output,
        )
        print(json.dumps({"requested_recipients": len(result.handles)}))
    else:
        expected = read_request(args.request)
        if (
            args.ess.stem != expected.save
            or args.cosave.stem != expected.save
            or save_digest(args.ess) != expected.ess_digest
            or save_digest(args.cosave) != expected.cosave_digest
        ):
            raise ValueError("Preserved request does not match selected files")
        result = read_passive_report(args.runtime, expected)
        print(
            json.dumps(
                {
                    "complete": result.complete,
                    "loaded": result.loaded,
                    "identity_verified": result.identity_verified,
                    "dropped_events": result.dropped_events,
                    "observations_by_kind": dict(Counter(event["kind"] for event in result.events)),
                    "capabilities": {row["name"]: row["status"] for row in result.capabilities},
                },
                indent=2,
            )
        )


if __name__ == "__main__":
    main()
