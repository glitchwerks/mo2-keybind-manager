"""Correlate typed PEX keymap member candidates with saved integer observations."""

from __future__ import annotations

import argparse
import json
import struct
from collections import Counter
from hashlib import sha256
from pathlib import Path

from keybind_manager.discovery import MAX_REPORT_BYTES, load_report
from keybind_manager.keycodes import is_valid_code
from keybind_manager.parsers.ess import LIMIT, Save, read_save
from keybind_manager.parsers.save_keys import MemberQuery, read_typed_members, script_static_forms

_MAX_SITES = 65_536
_MAX_SAVES = 64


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


def _member_sites(report: dict) -> list[tuple[int, dict]]:
    """Select only verified typed member expressions from the PEX pilot schema."""
    sites = report.get("sites")
    if type(report.get("schema")) is not int or report["schema"] != 1:
        raise ValueError("Unsupported typed PEX report schema")
    if not isinstance(sites, list) or len(sites) > _MAX_SITES:
        raise ValueError("Invalid or excessive typed PEX report sites")
    selected = []
    for index, site in enumerate(sites):
        if not isinstance(site, dict) or not isinstance(site.get("key_expression"), dict):
            raise ValueError("Invalid typed PEX report site")
        expression = site["key_expression"]
        value_type = expression.get("type")
        if (
            site.get("kind") == "keymap"
            and expression.get("kind") in ("member", "reference_member", "array_member")
            and isinstance(value_type, str)
            and value_type.casefold() == "int"
        ):
            selected.append((index, site))
    return selected


def _valid_locator(name: object) -> bool:
    return isinstance(name, str) and 0 < len(name) <= 4096 and name.strip() == name


def analyze_saved_values(report: dict, save: Save) -> dict:
    """Resolve unique static attachment candidates and retain raw Int values.

    A PEX call site plus a single static saved instance supplies a provisional
    value observation. It establishes neither the active executed call site
    nor binding action identity, conditions, modifiers or conflict eligibility.
    """
    selected = _member_sites(report)
    locators = {}
    references = {}
    arrays = {}
    for index, site in selected:
        expression = site["key_expression"]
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
    statuses = Counter()
    unknown = Counter()
    for index, _ in selected:
        locator = locators.get(index)
        query = queries.get(index)
        reference_query = reference_queries.get(index)
        row = {"site_index": index, "raw_value": None}
        if index in arrays:
            row["array_index"] = arrays[index]
        if reference_query is not None:
            reference_result = reference_results[reference_query]
            row["source_save_local_form"] = f"{reference_query.form:08X}"
            if reference_result.reference is not None:
                row["reference_instance_id"] = f"{reference_result.reference.instance_id:016X}"
        if locator is None:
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
            elif is_valid_code(raw):
                status = "valid_key_value"
            elif raw in (-1, 0):
                status = "unbound_value"
            else:
                status = "unknown_value"
                unknown[str(raw)] += 1
        row["status"] = status
        statuses[status] += 1
        observations.append(row)
    return {
        "summary": {
            "selected_sites": len(selected),
            "unique_static_form_sites": len(queries.keys() | reference_queries.keys()),
            "reference_member_sites": len(references),
            "resolved_reference_sites": len(queries.keys() & reference_queries.keys()),
            "array_member_sites": len(arrays),
            "status_counts": dict(statuses),
            "unknown_raw_value_counts": dict(unknown),
        },
        "observations": observations,
    }


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--pex-report", required=True, type=Path)
    parser.add_argument("saves", nargs="+", type=Path)
    parser.add_argument("--output", type=Path, help="Optional private site-index report")
    args = parser.parse_args(argv)
    try:
        if len(args.saves) > _MAX_SAVES:
            raise ValueError("Too many save inputs")
        if args.output is not None and (args.output.exists() or args.output.is_symlink()):
            raise ValueError("Output must be a new file")
        report_digest = _digest(args.pex_report, MAX_REPORT_BYTES)
        report = load_report(args.pex_report)
        if _digest(args.pex_report, MAX_REPORT_BYTES) != report_digest:
            raise ValueError("PEX report changed while reading")
        selected = _member_sites(report)
        if len(selected) * len(args.saves) > _MAX_SITES:
            raise ValueError("Combined typed PEX member observation budget exceeded")
        summaries = []
        statuses = Counter()
        unknown = Counter()
        private = []
        for index, path in enumerate(args.saves):
            save_digest = _digest(path, LIMIT)
            result = analyze_saved_values(report, read_save(str(path)))
            if _digest(path, LIMIT) != save_digest:
                raise ValueError("ESS input changed while reading")
            summary = result["summary"]
            summaries.append(summary)
            statuses.update(summary["status_counts"])
            unknown.update(summary["unknown_raw_value_counts"])
            if args.output is not None:
                private.append({"save_index": index, "ess_sha256": save_digest, **result})
        aggregate = {
            "save_count": len(summaries),
            "selected_sites": len(selected),
            "status_counts": dict(statuses),
            "unknown_raw_value_counts": dict(unknown),
            "per_save": summaries,
        }
        if args.output is not None:
            payload = {
                "schema": 1,
                "method": "Provisional PEX member values from unique static ESS attachments; "
                "site_index refers to the fingerprinted input PEX report. Actions remain unverified.",
                "scope_status": "unverified",
                "pex_report_sha256": report_digest,
                "summary": aggregate,
                "saves": private,
            }
            try:
                with args.output.open("x", encoding="utf-8") as stream:
                    stream.write(json.dumps(payload, indent=2) + "\n")
            except FileExistsError as exc:
                raise ValueError("Output must be a new file") from exc
        print(json.dumps(aggregate, indent=2))
    except (ValueError, OSError, struct.error) as exc:
        parser.error(str(exc) if isinstance(exc, ValueError) else "Unable to read diagnostic data")


if __name__ == "__main__":
    main()
