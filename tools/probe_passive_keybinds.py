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

from keybind_manager.keycodes import is_valid_code
from keybind_manager.parsers.skse_registration import Registration, read_registrations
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
REGISTRY_SNAPSHOT_CAPABILITY = "registration_snapshot"
INPUT_QUERY_CAPABILITY = "input_query"
NATIVE_LISTENER_CAPABILITY = "native_listener_snapshot"
INPUT_QUERY_DETAILS = {
    "IsKeyPressed": "key_poll_argument",
    "GetMappedKey": "mapped_key_result",
    "GetMappedControl": "mapped_control_result",
}
NATIVE_LISTENER_DETAILS = {
    "vtable image owner; input filter unknown",
    "listener vtable or handler unreadable; owner unknown",
    "listener vtable image has no attributable module; owner unknown",
}
REGISTRY_SNAPSHOT_DETAILS = {
    "raw_key": "SKSE key registry membership at snapshot; recipient is current raw VM handle",
    "control": "SKSE control registry membership at snapshot; recipient is current raw VM handle",
}
KINDS = {
    "recipient": {"resolve"},
    "control_map": {"mapping"},
    "native_descriptor": {"descriptor"},
    REGISTRY_SNAPSHOT_CAPABILITY: {"subscription"},
    "input_query": {"query"},
    "native_listener": {"listener"},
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
    "registration_change": "registration_hook",
    REGISTRY_SNAPSHOT_CAPABILITY: REGISTRY_SNAPSHOT_CAPABILITY,
    "input_query": INPUT_QUERY_CAPABILITY,
    "native_listener": NATIVE_LISTENER_CAPABILITY,
}
REGISTRATION_FUNCTIONS = dict(
    zip(
        (
            "register_key",
            "unregister_key",
            "unregister_all_keys",
            "register_control",
            "unregister_control",
            "unregister_all_controls",
        ),
        DESCRIPTOR_FUNCTIONS,
    )
)
STRING_FIELDS = (
    "attached_script",
    "caller_script",
    "caller_function",
    "control",
    "declaring_script",
    "function",
    "native_module",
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
    "receiver_form_id": (0, 0xFFFFFFFF),
    "receiver_alias_id": (0, 0xFFFFFFFF),
    "query_device": (0, 0xFFFFFFFF),
    "listener_index": (0, 255),
}
BOOL_FIELDS = ("remappable", "linked", "native", "is_static", "receiver_present", "during_load")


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
    with output.open("xb") as stream:
        stream.write(expected.encode())
    return expected


def _unique_object(pairs: list[tuple[str, Any]]) -> dict:
    value = {}
    for key, item in pairs:
        if key in value:
            raise ValueError("Duplicate JSON field in passive evidence")
        value[key] = item
    return value


def _capabilities(rows: Any, version: str) -> dict[str, dict]:
    expected = set(CAPABILITIES)
    if version in ("0.3.2", "0.3.3"):
        expected.add(REGISTRY_SNAPSHOT_CAPABILITY)
    if version == "0.3.3":
        expected.update((INPUT_QUERY_CAPABILITY, NATIVE_LISTENER_CAPABILITY))
    if not isinstance(rows, list) or len(rows) != len(expected):
        raise ValueError("Invalid passive capability list")
    result = {}
    for row in rows:
        if (
            not isinstance(row, dict)
            or not isinstance(row.get("name"), str)
            or row["name"] not in expected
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
    if kind != "native_listener" and any(
        row.get(field) is not None for field in ("native_module", "listener_index")
    ):
        raise ValueError("Native listener fields on another observation")
    if kind != "input_query" and row.get("query_device") is not None:
        raise ValueError("Query device on a non-query observation")
    if kind == "native_listener":
        module = row.get("native_module")
        owner = row.get("detail") == "vtable image owner; input filter unknown"
        if (
            row.get("listener_index") is None
            or row.get("detail") not in NATIVE_LISTENER_DETAILS
            or owner != bool(module)
            or (
                module is not None
                and (
                    not module
                    or "/" in module
                    or "\\" in module
                    or ":" in module
                    or len(module.encode("utf-8", errors="surrogatepass")) > 255
                    or any(
                        ord(char) < 32 or ord(char) == 127 or 0xD800 <= ord(char) <= 0xDFFF
                        for char in module
                    )
                )
            )
            or any(
                row.get(field) is not None
                for field in (
                    "saved_handle",
                    "receiver_handle",
                    *STRING_FIELDS,
                    *NUMERIC_FIELDS,
                    *BOOL_FIELDS,
                )
                if field not in ("native_module", "listener_index", "detail")
            )
        ):
            raise ValueError("Invalid native listener ownership evidence")
    if kind == "input_query":
        function = row.get("function")
        if (
            row.get("declaring_script") != "Input"
            or function not in INPUT_QUERY_DETAILS
            or row.get("raw_key") is None
            or (function == "IsKeyPressed" and row.get("control") is not None)
            or (function != "IsKeyPressed" and row.get("control") is None)
            or (function == "GetMappedKey") != (row.get("query_device") is not None)
            or (row.get("caller_script") is None) != (row.get("caller_function") is None)
            or any(row.get(field) == "" for field in ("caller_script", "caller_function"))
            or type(row.get("during_load")) is not bool
            or row.get("detail") != INPUT_QUERY_DETAILS.get(function)
            or any(
                row.get(field) is not None
                for field in (
                    "saved_handle",
                    "receiver_handle",
                    *STRING_FIELDS,
                    *NUMERIC_FIELDS,
                    *BOOL_FIELDS,
                )
                if field
                not in (
                    "declaring_script",
                    "function",
                    "raw_key",
                    "control",
                    "query_device",
                    "caller_script",
                    "caller_function",
                    "during_load",
                    "detail",
                )
            )
        ):
            raise ValueError("Invalid Papyrus input query evidence")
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
    if kind == REGISTRY_SNAPSHOT_CAPABILITY:
        fields = [field for field in REGISTRY_SNAPSHOT_DETAILS if row.get(field) is not None]
        if (
            len(fields) != 1
            or row.get("receiver_handle") is None
            or row.get("detail") != REGISTRY_SNAPSHOT_DETAILS[fields[0]]
            or any(
                row.get(field) is not None
                for field in ("saved_handle", *STRING_FIELDS, *NUMERIC_FIELDS, *BOOL_FIELDS)
                if field not in ("raw_key", "control", "detail")
            )
        ):
            raise ValueError("Invalid or unproven registry snapshot membership")
    if kind == "registration_change":
        if operation in ("register_key", "unregister_key"):
            valid = row.get("raw_key") is not None and row.get("control") is None
        elif operation in ("register_control", "unregister_control"):
            valid = row.get("control") is not None and row.get("raw_key") is None
        else:
            valid = row.get("raw_key") is None and row.get("control") is None
        if not valid:
            raise ValueError("Invalid registration operation value")
        if (
            row.get("declaring_script") not in DESCRIPTOR_CLASSES
            or row.get("function") != REGISTRATION_FUNCTIONS[operation]
            or type(row.get("receiver_present")) is not bool
            or type(row.get("during_load")) is not bool
            or (
                not row["receiver_present"]
                and any(
                    row.get(field) is not None
                    for field in ("receiver_form_id", "receiver_alias_id")
                )
            )
            or (row.get("receiver_alias_id") is not None and row["declaring_script"] != "Alias")
            or (row.get("receiver_form_id") is not None and row["declaring_script"] != "Form")
            or (
                row["receiver_present"]
                and (
                    (row["declaring_script"] == "Form" and row.get("receiver_form_id") is None)
                    or (row["declaring_script"] == "Alias" and row.get("receiver_alias_id") is None)
                )
            )
            or any(
                row.get(field) is not None
                for field in (
                    "receiver_handle",
                    "saved_handle",
                    "caller_script",
                    "caller_function",
                    "attached_script",
                )
            )
            or row.get("detail") != "native callback forwarded; mutation unverified"
        ):
            raise ValueError("Invalid or unproven registration invocation identity")


def _descriptor_matches(row: dict, version: str) -> bool:
    """Check the allowlisted native signatures for the declared producer."""
    name = row["function"]
    all_values = "All" in name
    detail = (
        "metadata_matches_expected; ABI not proven"
        if version == "0.3.0"
        else "metadata_matches_expected; callback verified"
    )
    return (
        row.get("native") is True
        and row.get("is_static") is False
        and row.get("parameter_count") == (0 if all_values else 1)
        and row.get("parameter_type") == (None if all_values else 3 if "Key" in name else 2)
        and row.get("return_type") == 0
        and row.get("detail") == detail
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
    version = data["plugin_version"]
    if version not in ("0.3.0", "0.3.1", "0.3.2", "0.3.3"):
        raise ValueError("Unsupported passive snapshot capability contract")
    if (
        type(data.get("loaded")) is not bool
        or type(data.get("complete")) is not bool
        or not _int(data.get("dropped_events"), 0, 0xFFFFFFFFFFFFFFFF)
    ):
        raise ValueError("Invalid passive completion metadata")
    capabilities = _capabilities(data.get("capabilities"), version)
    if version == "0.3.0" and any(
        capabilities[name]["status"] != "unavailable"
        for name in ("registration_hook", "passive_mcm")
    ):
        raise ValueError("Passive snapshot 0.3.0 cannot observe registration or MCM calls")
    if version in ("0.3.1", "0.3.2", "0.3.3"):
        gated = ("recipient_snapshot", "passive_mcm")
        if version != "0.3.3":
            gated += ("control_map_raw",)
        if any(capabilities[name]["status"] != "unavailable" for name in gated):
            raise ValueError(
                "Passive hook producer cannot observe recipient/control-map snapshots or MCM calls"
            )
        if capabilities["registration_hook"]["status"] == "observed" and data["dropped_events"]:
            raise ValueError("Observed registration hook cannot have dropped events")
        if (
            capabilities["registration_hook"]["status"] == "observed"
            and capabilities["registration_descriptors"]["status"] != "observed"
        ):
            raise ValueError("Observed registration hook requires the complete callback inventory")
        if any(
            capabilities[name]["status"] != "unavailable"
            for name in (
                "registration_hook",
                "registration_descriptors",
                REGISTRY_SNAPSHOT_CAPABILITY,
                INPUT_QUERY_CAPABILITY,
                NATIVE_LISTENER_CAPABILITY,
                "control_map_raw",
            )
            if name in capabilities
        ) and (data["runtime"] != "1.5.97" or data["skse_version"] != "2.0.20"):
            raise ValueError("Unvalidated passive hook runtime")
    if version != "0.3.3" and capabilities["control_map_raw"]["status"] == "observed":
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
    verified_descriptors: set[tuple[str, str]] = set()
    memberships: set[tuple[str, int | str]] = set()
    listener_indices: set[int] = set()
    query_identities: set[tuple] = set()
    for sequence, event in enumerate(events, 1):
        _event(event, sequence, expected_handles)
        if (
            version == "0.3.3"
            and event["kind"] == "control_map"
            and (
                any(
                    event.get(field) is None
                    for field in (
                        "raw_modifier",
                        "index_in_context",
                        "remappable",
                        "linked",
                        "group_flags",
                    )
                )
                or any(
                    event.get(field) is not None
                    for field in (
                        "saved_handle",
                        "receiver_handle",
                        "caller_script",
                        "caller_function",
                        "attached_script",
                    )
                )
            )
        ):
            raise ValueError("Incomplete or misattributed engine control-map evidence")
        capability = EVENT_CAPABILITY.get(event["kind"])
        if capability not in capabilities or capabilities[capability]["status"] == "unavailable":
            raise ValueError("Passive event without a supported snapshot capability")
        if event["kind"] == REGISTRY_SNAPSHOT_CAPABILITY:
            value = event.get("raw_key")
            identity = (event["receiver_handle"], event["control"] if value is None else value)
            if identity in memberships:
                raise ValueError("Duplicate passive registry snapshot membership")
            memberships.add(identity)
        if event["kind"] == "native_listener":
            index = event["listener_index"]
            if index in listener_indices:
                raise ValueError("Duplicate native listener index")
            listener_indices.add(index)
        if event["kind"] == "input_query":
            identity = tuple(
                event.get(field)
                for field in (
                    "function",
                    "raw_key",
                    "control",
                    "query_device",
                    "caller_script",
                    "caller_function",
                )
            )
            if identity in query_identities:
                raise ValueError("Duplicate input query observation")
            query_identities.add(identity)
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
            if _descriptor_matches(event, version):
                verified_descriptors.add(identity)
            if capabilities["registration_descriptors"][
                "status"
            ] == "observed" and not _descriptor_matches(event, version):
                raise ValueError("Observed descriptor inventory contains a mismatched signature")
    if version in ("0.3.1", "0.3.2", "0.3.3") and any(
        (event["declaring_script"], event["function"]) in descriptors - verified_descriptors
        for event in events
        if event["kind"] == "registration_change"
    ):
        raise ValueError("Registration invocation contradicts failed callback descriptor")
    if capabilities["registration_descriptors"]["status"] == "observed" and descriptors != {
        (script, function) for script in DESCRIPTOR_CLASSES for function in DESCRIPTOR_FUNCTIONS
    }:
        raise ValueError("Incomplete observed native descriptor inventory")
    if (
        capabilities["recipient_snapshot"]["status"] == "observed"
        and seen_handles != expected_handles
    ):
        raise ValueError("Incomplete observed recipient inventory")
    if version == "0.3.3" and capabilities[NATIVE_LISTENER_CAPABILITY]["status"] == "observed":
        if listener_indices != set(range(len(listener_indices))) or any(
            not event.get("native_module") for event in events if event["kind"] == "native_listener"
        ):
            raise ValueError("Incomplete observed native listener inventory")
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
    """Validate versioned passive observation reports and their expected scope."""
    report = _read_snapshot_report(path, expected)
    if report.plugin_version == "0.3.0" and (
        report.events or any(row["status"] != "unavailable" for row in report.capabilities)
    ):
        raise ValueError("Passive scaffold 0.3.0 cannot emit live observations")
    return report


def summarize_registration_calls(report: PassiveReport, saved: list[Registration]) -> dict:
    """Measure forwarded invocations and provisional saved FormID/key overlap.

    A before/after match on low FormID bits does not prove VM recipient or
    action identity. A forwarded registration is not a successful mutation.
    """
    calls = [event for event in report.events if event["kind"] == "registration_change"]
    valid = [
        event
        for event in calls
        if event["operation"] == "register_key"
        and event["receiver_present"]
        and is_valid_code(event["raw_key"])
    ]
    pairs = {
        (event["receiver_form_id"], event["raw_key"])
        for event in valid
        if event["declaring_script"] == "Form" and event.get("receiver_form_id")
    }
    saved_pairs = {
        (row.handle & 0xFFFFFFFF, row.value)
        for row in saved
        if row.event == "key" and isinstance(row.value, int) and is_valid_code(row.value)
    }
    return {
        "forwarded_calls": len(calls),
        "during_load_calls": sum(event["during_load"] for event in calls),
        "after_load_calls": sum(not event["during_load"] for event in calls),
        "calls_by_operation": dict(Counter(event["operation"] for event in calls)),
        "valid_register_key_calls": len(valid),
        "distinct_valid_registered_key_codes": len({event["raw_key"] for event in valid}),
        "distinct_known_form_key_pairs": len(pairs),
        "form_key_pairs_matching_saved_low32": len(pairs & saved_pairs),
        "form_key_pairs_without_saved_low32_match": len(pairs - saved_pairs),
    }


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
        saved = read_registrations(args.cosave)
        if save_digest(args.cosave) != expected.cosave_digest:
            raise ValueError("Selected co-save changed during registration comparison")
        print(
            json.dumps(
                {
                    "complete": result.complete,
                    "loaded": result.loaded,
                    "identity_verified": result.identity_verified,
                    "dropped_events": result.dropped_events,
                    "observations_by_kind": dict(Counter(event["kind"] for event in result.events)),
                    "capabilities": {row["name"]: row["status"] for row in result.capabilities},
                    "registration_calls": summarize_registration_calls(result, saved),
                },
                indent=2,
            )
        )


if __name__ == "__main__":
    main()
