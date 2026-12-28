"""Diagnostic binding observations, independent of the production scanner.

Only an independently resolved action identity and verified snapshot can join
evidence. A recipient, label or numeric key is not such an identity.
"""

from __future__ import annotations

import json
import re
from collections import Counter, defaultdict
from collections.abc import Iterable
from dataclasses import dataclass
from enum import Enum
from pathlib import Path
from typing import Any

from .keycodes import is_valid_code

MAX_REPORT_BYTES = 32 * 1024 * 1024
MAX_ROWS = 65536


class Kind(str, Enum):
    DECLARATION = "declaration"
    CONFIGURED = "configured"
    SUBSCRIPTION = "subscription"
    REGISTRATION_CHANGE = "registration_change"
    MCM_DISPLAY = "mcm_display"
    CONTROL_MAP = "control_map"
    POLL_QUERY = "poll_query"


class Quality(str, Enum):
    VERIFIED = "verified"
    CANDIDATE = "candidate"
    AMBIGUOUS = "ambiguous"
    STALE = "stale"
    INCOMPLETE = "incomplete"


class KeyState(str, Enum):
    VALID = "valid"
    UNBOUND = "unbound"
    INVALID = "invalid"
    UNKNOWN = "unknown"
    NAMED_CONTROL = "named_control"


class Persistence(str, Enum):
    DECLARED = "declared"
    PERSISTED = "persisted"
    LIVE = "live"
    UNKNOWN = "unknown"


@dataclass(frozen=True)
class RunIdentity:
    profile: str | None = None
    sources_digest: str | None = None
    ess_sha256: str | None = None
    cosave_sha256: str | None = None
    request_id: str | None = None
    session_id: str | None = None
    load_generation: int | None = None
    runtime_version: str | None = None
    skse_version: str | None = None
    plugin_version: str | None = None
    verified: bool = False

    @property
    def verified_snapshot(self) -> bool:
        return self.verified and bool(self.profile and self.sources_digest and self.ess_sha256)


@dataclass(frozen=True)
class BindingIdentity:
    """Canonical action locator established by a declaration or typed source."""

    owner: str
    source: str
    locator: tuple[str, ...]

    def __post_init__(self) -> None:
        if not self.owner or not self.source or not self.locator or not all(self.locator):
            raise ValueError("Incomplete binding identity")


@dataclass(frozen=True)
class Observation:
    kind: Kind
    scope: RunIdentity
    subject: tuple[str, ...]
    origin: str
    raw_key: int | str | None = None
    key_state: KeyState = KeyState.UNKNOWN
    identity: BindingIdentity | None = None
    quality: Quality = Quality.CANDIDATE
    persistence: Persistence = Persistence.UNKNOWN
    reason: str = ""
    modifiers: tuple[int, ...] | None = None
    context: str | None = None
    recipient: str | None = None
    form_id: str | None = None
    form_plugin: str | None = None
    script: str | None = None
    label: str | None = None
    menu: str | None = None
    page: str | None = None
    state: str | None = None
    form_providers: tuple[str, ...] = ()
    script_providers: tuple[tuple[str, tuple[str, ...]], ...] = ()
    flags: int | None = None

    def __post_init__(self) -> None:
        if self.key_state is KeyState.VALID and not (
            type(self.raw_key) is int and is_valid_code(self.raw_key)
        ):
            raise ValueError("Invalid normalized key observation")
        if self.key_state is KeyState.NAMED_CONTROL and not isinstance(self.raw_key, str):
            raise ValueError("Invalid named control observation")
        if self.key_state is KeyState.UNBOUND and type(self.raw_key) is not int:
            raise ValueError("Unbound observation requires an explicit raw value")
        if self.modifiers is not None and any(
            type(code) is not int or not is_valid_code(code) for code in self.modifiers
        ):
            raise ValueError("Invalid modifier observation")


@dataclass(frozen=True)
class Association:
    identity: BindingIdentity
    scope: RunIdentity
    value: Observation | None
    evidence: tuple[Observation, ...]
    reason: str = ""


@dataclass(frozen=True)
class DiscoveryResult:
    observations: tuple[Observation, ...]
    associations: tuple[Association, ...]
    unresolved: tuple[Observation, ...]


@dataclass(frozen=True)
class ObservationReport:
    kind: Kind
    complete: bool | None
    observations: tuple[Observation, ...]


def merge_observations(observations: Iterable[Observation]) -> DiscoveryResult:
    """Associate only explicitly verified identities within the same verified scope.

    A configured value wins over a declaration for the same action, including
    an explicit clear. Conflicting current values are left unresolved. Unknown
    modifiers/context remain unknown; this function never produces conflicts.
    """
    rows = tuple(observations)
    groups: dict[tuple[BindingIdentity, RunIdentity], list[Observation]] = defaultdict(list)
    unresolved: list[Observation] = []
    for row in rows:
        if (
            row.identity is None
            or not row.scope.verified_snapshot
            or row.quality is not Quality.VERIFIED
        ):
            unresolved.append(row)
        else:
            groups[(row.identity, row.scope)].append(row)

    associations = []
    for (identity, scope), group in groups.items():
        current = [
            row
            for row in group
            if row.kind is Kind.CONFIGURED and row.persistence is Persistence.PERSISTED
        ]
        value = None
        reason = "No verified configured value"
        if current:
            signatures = {
                (row.raw_key, row.key_state, row.modifiers, row.context) for row in current
            }
            if len(signatures) != 1:
                reason = "Conflicting configured values in one snapshot"
            elif current[0].key_state in (KeyState.VALID, KeyState.UNBOUND):
                value = current[0]
                reason = ""
            else:
                reason = "Configured key value is unresolved"
        if value is None:
            unresolved.extend(group)
        associations.append(Association(identity, scope, value, tuple(group), reason))
    return DiscoveryResult(rows, tuple(associations), tuple(unresolved))


def _unique_fields(pairs: list[tuple[str, Any]]) -> dict:
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("Duplicate diagnostic JSON field")
        result[key] = value
    return result


def load_report(path: Path) -> dict:
    """Consume a bounded JSON object with ambiguous fields rejected."""
    with path.open("rb") as stream:
        data = stream.read(MAX_REPORT_BYTES + 1)
    if len(data) > MAX_REPORT_BYTES:
        raise ValueError("Diagnostic report exceeds size limit")
    try:
        result = json.loads(data, object_pairs_hook=_unique_fields)
    except (UnicodeError, RecursionError, json.JSONDecodeError) as exc:
        raise ValueError("Invalid diagnostic JSON") from exc
    if not isinstance(result, dict):
        raise ValueError("Expected diagnostic JSON object")
    return result


def _object(value: Any) -> dict:
    if not isinstance(value, dict):
        raise ValueError("Invalid diagnostic row")
    return value


def _array(value: Any, limit: int = MAX_ROWS) -> list:
    if not isinstance(value, list) or len(value) > limit:
        raise ValueError("Invalid diagnostic array")
    return value


def _text(value: Any, *, nullable: bool = False) -> str | None:
    if value is None and nullable:
        return None
    if not isinstance(value, str) or len(value) > 4096:
        raise ValueError("Invalid diagnostic text")
    return value


def _hex(value: Any, size: int) -> str:
    if not isinstance(value, str) or re.fullmatch(rf"[0-9a-fA-F]{{{size}}}", value) is None:
        raise ValueError("Invalid diagnostic identifier")
    return value.lower()


def _strings(value: Any) -> tuple[str, ...]:
    result = _array(value, 4096)
    if any(not isinstance(item, str) or not item or len(item) > 4096 for item in result):
        raise ValueError("Invalid diagnostic provider list")
    return tuple(result)


def registration_observations(data: dict) -> tuple[Observation, ...]:
    """Adapt previously validated co-save probe rows as subscription evidence."""
    scope = RunIdentity(cosave_sha256=_hex(data.get("cosave_sha256"), 64))
    observations = []
    seen = set()
    for index, value in enumerate(_array(data.get("registrations"))):
        row = _object(value)
        handle = _hex(row.get("handle"), 16)
        key = row.get("value")
        event = row.get("event")
        if event == "key" and type(key) is int and 0 <= key <= 0xFFFFFFFF:
            state = KeyState.VALID if is_valid_code(key) else KeyState.INVALID
        elif event == "control" and isinstance(key, str) and len(key) <= 256:
            state = KeyState.NAMED_CONTROL if key else KeyState.UNKNOWN
        else:
            raise ValueError("Invalid subscription observation")
        identity = (handle, event, key)
        if identity in seen:
            raise ValueError("Duplicate subscription observation")
        seen.add(identity)
        providers = _object(row.get("runtime_script_providers", {}))
        scripts = tuple((_text(script), _strings(origins)) for script, origins in providers.items())
        observations.append(
            Observation(
                kind=Kind.SUBSCRIPTION,
                scope=scope,
                subject=(event, handle),
                origin=f"registration[{index}]",
                raw_key=key,
                key_state=state,
                persistence=Persistence.PERSISTED,
                recipient=handle,
                form_plugin=_text(row.get("form_plugin_hint"), nullable=True),
                form_providers=_strings(row.get("loose_plugin_providers", [])),
                script_providers=scripts,
                reason="Subscription does not establish the action or its chord",
            )
        )
    return tuple(observations)


def mcm_observations(data: dict) -> tuple[Observation, ...]:
    """Adapt displayed controls without treating their labels as stable identities."""
    if type(data.get("schema")) is not int or data["schema"] != 1:
        raise ValueError("Unsupported MCM diagnostic schema")
    scope = RunIdentity(
        cosave_sha256=_hex(data.get("requested_cosave_sha256"), 64),
        request_id=_hex(data.get("request_id"), 32),
        runtime_version=_text(data.get("runtime_version"), nullable=True),
    )
    observations = []
    seen = set()
    registries: set[int] = set()
    for value in _array(data.get("menus"), 4096):
        menu = _object(value)
        registry = menu.get("registry_index")
        form = menu.get("form_id")
        if type(registry) is not int or registry < 0:
            raise ValueError("Invalid MCM registry index")
        if registry in registries:
            raise ValueError("Duplicate MCM registry index")
        registries.add(registry)
        if form is not None:
            form = _hex(form, 8)
        script = _text(menu.get("script"))
        plugin = _text(menu.get("plugin"), nullable=True)
        menu_name = _text(menu.get("menu_name"), nullable=True)
        providers = _strings(menu.get("loose_script_providers", []))
        forms = _strings(menu.get("loose_plugin_providers", []))
        menu_status = _capture_status(menu.get("status"), menu=True)
        if data.get("complete") is True and menu_status != "complete":
            raise ValueError("Complete MCM report contains incomplete menu")
        pages: set[int] = set()
        all_pages_complete = True
        for value in _array(menu.get("pages"), 4096):
            page = _object(value)
            page_index = page.get("index")
            page_name = _text(page.get("name"), nullable=True)
            if type(page_index) is not int or page_index < -1:
                raise ValueError("Invalid MCM page index")
            if page_index in pages:
                raise ValueError("Duplicate MCM page index")
            pages.add(page_index)
            page_status = _capture_status(page.get("status"))
            all_pages_complete &= page_status == "complete"
            if data.get("complete") is True and (
                menu_status != "complete" or page_status != "complete"
            ):
                raise ValueError("Complete MCM report contains incomplete capture")
            for value in _array(page.get("options"), 4096):
                option = _object(value)
                slot = option.get("index")
                flags = option.get("flags")
                key = option.get("key_code")
                if type(slot) is not int or slot < 0 or type(flags) is not int or flags < 0:
                    raise ValueError("Invalid MCM control identity")
                if key is None:
                    state = KeyState.UNKNOWN
                elif type(key) is not int or not -0x80000000 <= key <= 0x7FFFFFFF:
                    raise ValueError("Invalid MCM key value")
                elif key in {-1, 0}:
                    state = KeyState.UNBOUND
                else:
                    state = KeyState.VALID if is_valid_code(key) else KeyState.INVALID
                identity = (registry, page_index, slot)
                if identity in seen or len(observations) >= MAX_ROWS:
                    raise ValueError("Duplicate or excessive MCM control observation")
                seen.add(identity)
                observations.append(
                    Observation(
                        kind=Kind.MCM_DISPLAY,
                        scope=scope,
                        subject=(str(registry), str(page_index), str(slot)),
                        origin=f"menu[{registry}].page[{page_index}].option[{slot}]",
                        raw_key=key,
                        key_state=state,
                        persistence=Persistence.LIVE,
                        form_id=form,
                        form_plugin=plugin,
                        script=script,
                        label=_text(option.get("label")),
                        menu=menu_name,
                        page=page_name,
                        state=_text(option.get("state"), nullable=True),
                        quality=(
                            Quality.INCOMPLETE
                            if menu_status != "complete" or page_status != "complete"
                            else Quality.CANDIDATE
                        ),
                        form_providers=forms,
                        script_providers=((script, providers),) if script else (),
                        flags=flags,
                        reason="Displayed control; action identity and actual save state unverified",
                    )
                )
        if menu_status == "complete" and (-1 not in pages or not all_pages_complete):
            raise ValueError("Complete MCM menu contains incomplete page evidence")
    return tuple(observations)


def _capture_status(value: Any, *, menu: bool = False) -> str:
    allowed = {"complete", "timeout", "error", "skipped"}
    if menu:
        allowed.add("partial")
    if not isinstance(value, str) or value not in allowed:
        raise ValueError("Invalid or missing MCM capture status")
    return value


def read_observation_report(path: Path) -> ObservationReport:
    """Adapt either current private diagnostic report schema."""
    data = load_report(path)
    if "registrations" in data and "menus" not in data:
        rows = registration_observations(data)
        count = data.get("registration_count")
        if count is not None and (type(count) is not int or count != len(rows)):
            raise ValueError("Inconsistent registration report count")
        return ObservationReport(Kind.SUBSCRIPTION, True if count is not None else None, rows)
    if "menus" in data and "registrations" not in data and "summary" in data:
        rows = mcm_observations(data)
        complete = data.get("complete")
        if type(complete) is not bool:
            raise ValueError("Missing or invalid MCM report completeness")
        roster = data.get("roster_source")
        if roster not in (None, "manager_arrays", "unknown", "registered_instances"):
            raise ValueError("Invalid MCM roster source")
        if complete and (
            data.get("error") is not None or roster in {"unknown", "registered_instances"}
        ):
            raise ValueError("Inconsistent MCM report completeness")
        return ObservationReport(
            Kind.MCM_DISPLAY, complete if roster is not None or not complete else None, rows
        )
    raise ValueError("Unknown diagnostic report schema")


def read_observations(path: Path) -> tuple[Observation, ...]:
    return read_observation_report(path).observations


def summarize(result: DiscoveryResult, candidates: Iterable[str] = ()) -> dict:
    """Return sanitized aggregates with distinct evidence roles and providers."""
    inventory = {name.casefold() for name in candidates}
    by_kind = {}
    all_valid_hints: set[str] = set()
    for kind in Kind:
        rows = [row for row in result.observations if row.kind is kind]
        if not rows:
            continue
        valid = [row for row in rows if row.key_state is KeyState.VALID]
        form_hints = {row.form_providers[-1].casefold() for row in valid if row.form_providers}
        script_hints = {
            chain[-1].casefold() for row in valid for _, chain in row.script_providers if chain
        }
        all_valid_hints.update(form_hints | script_hints)
        by_kind[kind.value] = {
            "observations": len(rows),
            "key_states": dict(Counter(row.key_state.value for row in rows)),
            "distinct_recipients": len(
                {(row.scope, row.recipient) for row in rows if row.recipient}
            ),
            "valid_key_form_provider_hints": len(form_hints),
            "valid_key_script_provider_hints": len(script_hints),
            "candidate_form_provider_matches": len(inventory & form_hints),
            "candidate_script_provider_matches": len(inventory & script_hints),
            "candidate_provider_union_matches": len(inventory & (form_hints | script_hints)),
        }
        if kind is Kind.MCM_DISPLAY:
            by_kind[kind.value].update(
                {
                    "visible_enabled_valid_observations": sum(
                        row.flags is not None and (row.flags & 3) == 0 for row in valid
                    ),
                    "menus_with_keymaps": len({(row.scope, row.subject[0]) for row in rows}),
                    "menus_with_valid_keys": len({(row.scope, row.subject[0]) for row in valid}),
                }
            )
    return {
        "candidate_count": len(inventory),
        "observations": len(result.observations),
        "associated_actions": len(result.associations),
        "verified_configured_actions": sum(item.value is not None for item in result.associations),
        "unresolved_observations": len(result.unresolved),
        "candidate_provider_union_matches": len(inventory & all_valid_hints),
        "sources": by_kind,
    }
