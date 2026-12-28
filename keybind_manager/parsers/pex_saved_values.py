"""Typed Papyrus keymap and input argument values from exact saved attachments."""

from __future__ import annotations

from collections import Counter
from hashlib import sha256
from pathlib import Path

from ..keycodes import is_valid_code
from .ess import LIMIT, Save
from .save_keys import MemberQuery, read_typed_members, script_static_forms

_MAX_SITES = 65_536


def _digest(path: Path, limit: int) -> str:
    """Fingerprint a bounded input without copying the entire file into memory."""
    digest = sha256()
    remaining = limit + 1
    with path.open("rb") as stream:
        while remaining:
            chunk = stream.read(min(remaining, 1024 * 1024))
            if not chunk:
                return digest.hexdigest()
            digest.update(chunk)
            remaining -= len(chunk)
    raise ValueError("Diagnostic input exceeds size limit")


def _report_sites(report: dict) -> list[dict]:
    sites = report.get("sites")
    if type(report.get("schema")) is not int or report["schema"] != 1:
        raise ValueError("Unsupported typed PEX report schema")
    if not isinstance(sites, list) or len(sites) > _MAX_SITES:
        raise ValueError("Invalid or excessive typed PEX report sites")
    for site in sites:
        if not isinstance(site, dict) or not isinstance(site.get("key_expression"), dict):
            raise ValueError("Invalid typed PEX report site")
    return sites


def _int_expression(expression: dict) -> bool:
    value_type = expression.get("type")
    return isinstance(value_type, str) and value_type.casefold() == "int"


def _member_expression(expression: dict) -> bool:
    return _int_expression(expression) and expression.get("kind") in (
        "member",
        "reference_member",
        "array_member",
    )


def _member_sites(report: dict) -> list[tuple[int, dict]]:
    """Preserve schema 1's original typed keymap member observation scope."""
    return [
        (index, site)
        for index, site in enumerate(_report_sites(report))
        if site.get("kind") == "keymap" and _member_expression(site["key_expression"])
    ]


def _call_sites(report: dict) -> list[tuple[int, dict]]:
    """Select key registrations, individual key polls and MCM value writes.

    The input report established the framework's typed call target. Exclude
    unregister, whole-state, ordinal and named-control queries, which do not
    have a numeric registered or tested key as their argument. Literal keymap
    declarations are retained separately from save-backed observations.
    """
    selected = []
    for index, site in enumerate(_report_sites(report)):
        method = site.get("method")
        owner = site.get("callee_class")
        if not isinstance(method, str) or not isinstance(owner, str):
            continue
        method = method.casefold()
        owner = owner.casefold()
        kind = site.get("kind")
        expression = site["key_expression"]
        if (
            (
                kind == "registration"
                and owner in ("form", "alias", "activemagiceffect")
                and method == "registerforkey"
            )
            or (kind == "poll" and owner == "input" and method == "iskeypressed")
            or (
                kind == "keymap_update"
                and owner == "ski_configbase"
                and method in ("setkeymapoptionvalue", "setkeymapoptionvaluest")
            )
            or (
                kind == "keymap"
                and owner == "ski_configbase"
                and method in ("addkeymapoption", "addkeymapoptionst")
                and expression.get("kind") == "literal"
                and _int_expression(expression)
            )
        ):
            selected.append((index, site))
    return selected


def _valid_locator(name: object) -> bool:
    return isinstance(name, str) and 0 < len(name) <= 4096 and name.strip() == name


def analyze_saved_values(report: dict, save: Save, *, include_calls: bool = True) -> dict:
    """Resolve unique static attachment candidates and retain raw Int values.

    A PEX call site plus a single static saved instance supplies a provisional
    value observation. It establishes neither the active executed call site
    nor binding action identity, conditions, modifiers or conflict eligibility.
    """
    keymaps = _member_sites(report)
    calls = _call_sites(report) if include_calls else []
    selected = keymaps + calls
    locators = {}
    references = {}
    arrays = {}
    for index, site in selected:
        expression = site["key_expression"]
        if not _member_expression(expression):
            continue
        locator = site.get("script"), expression.get("declaring_script"), expression.get("member")
        if not all(_valid_locator(name) for name in locator):
            continue
        if expression["kind"] == "reference_member":
            receiver = tuple(
                expression.get(name)
                for name in ("receiver_script", "receiver_declaring_script", "receiver_member")
            )
            if not all(_valid_locator(name) for name in receiver):
                continue
            references[index] = receiver
        elif expression["kind"] == "array_member":
            element = expression.get("array_index")
            if type(element) is not int or not 0 <= element < LIMIT // 5:
                continue
            arrays[index] = element
        locators[index] = locator

    forms = script_static_forms(save, dict.fromkeys(locator[0] for locator in locators.values()))
    queries = {}
    reference_queries = {}
    for index, (script, declaring, member) in locators.items():
        candidates = forms[script]
        if len(candidates) == 1:
            if index in references:
                receiver_type, receiver_declaring, receiver_member = references[index]
                reference_queries[index] = MemberQuery(
                    candidates[0], script, receiver_declaring, receiver_member, receiver_type
                )
            elif index in arrays:
                queries[index] = MemberQuery(
                    candidates[0], script, declaring, member, "Int[]", arrays[index]
                )
            else:
                queries[index] = MemberQuery(candidates[0], script, declaring, member)
    reference_results = read_typed_members(save, reference_queries.values())
    for index, reference_query in reference_queries.items():
        target = reference_results[reference_query].reference
        if target is not None:
            _, declaring, member = locators[index]
            queries[index] = MemberQuery(target.form, target.script, declaring, member)
    values = read_typed_members(save, queries.values())

    observations = []
    call_observations = []
    statuses = Counter()
    unknown = Counter()
    call_statuses = Counter()
    call_unknown = Counter()
    keymap_indexes = {index for index, _ in keymaps}
    for index, site in selected:
        locator = locators.get(index)
        query = queries.get(index)
        reference_query = reference_queries.get(index)
        row = {"site_index": index, "raw_value": None}
        expression = site["key_expression"]
        member = _member_expression(expression)
        literal = _int_expression(expression) and expression.get("kind") == "literal"
        is_call = index not in keymap_indexes
        if is_call:
            row.update(
                kind=site["kind"],
                method=site["method"],
                value_source="literal" if literal else "ess_member" if member else "unresolved",
                confirmed_action=False,
            )
        if index in arrays:
            row["array_index"] = arrays[index]
        if reference_query is not None:
            reference_result = reference_results[reference_query]
            row["source_save_local_form"] = f"{reference_query.form:08X}"
            if reference_result.reference is not None:
                row["reference_instance_id"] = f"{reference_result.reference.instance_id:016X}"
        if not member:
            if literal and type(expression.get("value")) is int:
                row["raw_value"] = expression["value"]
                status = _value_status(site, expression["value"])
            else:
                status = "unsupported_expression"
                if isinstance(expression.get("reason"), str):
                    row["reason"] = expression["reason"]
        elif locator is None:
            status = "invalid_locator"
        elif reference_query is not None and query is None:
            row["static_form_count"] = 1
            row["reason"] = str(reference_results[reference_query].reason)
            status = "unresolved_reference"
        elif query is None:
            count = len(forms[locator[0]])
            row["static_form_count"] = count
            status = "multiple_static_forms" if count > 1 else "no_unambiguous_static_form"
        else:
            row["static_form_count"] = 1
            row["save_local_form"] = f"{query.form:08X}"
            result = values[query]
            raw = result.value
            row["raw_value"] = raw
            if raw is None:
                status = "unresolved_member"
                row["reason"] = str(result.reason)
            else:
                status = _value_status(site, raw)
        row["status"] = status
        if is_call:
            call_statuses[status] += 1
            if status in ("unknown_value", "non_key_value"):
                call_unknown[str(row["raw_value"])] += 1
            call_observations.append(row)
        else:
            statuses[status] += 1
            if status == "unknown_value":
                unknown[str(row["raw_value"])] += 1
            observations.append(row)
    keymap_query_indexes = keymap_indexes & (queries.keys() | reference_queries.keys())
    return {
        "summary": {
            "selected_sites": len(keymaps),
            "unique_static_form_sites": len(keymap_query_indexes),
            "reference_member_sites": len(keymap_indexes & references.keys()),
            "resolved_reference_sites": len(
                keymap_indexes & queries.keys() & reference_queries.keys()
            ),
            "array_member_sites": len(keymap_indexes & arrays.keys()),
            "status_counts": dict(statuses),
            "unknown_raw_value_counts": dict(unknown),
        },
        "observations": observations,
        "call_summary": {
            "selected_sites": len(calls),
            "status_counts": dict(call_statuses),
            "unknown_raw_value_counts": dict(call_unknown),
        },
        "call_observations": call_observations,
    }


def _value_status(site: dict, raw: int) -> str:
    if is_valid_code(raw):
        return "valid_key_value"
    if raw in (-1, 0):
        return "unbound_value" if site["kind"] in ("keymap", "keymap_update") else "non_key_value"
    return "unknown_value"
