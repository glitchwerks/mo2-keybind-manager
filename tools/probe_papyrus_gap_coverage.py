"""Summarize a frozen Papyrus target scope without treating calls as configured actions."""

from __future__ import annotations

import argparse
import json
import re
from collections import Counter, defaultdict
from pathlib import Path

from keybind_manager.discovery import MAX_REPORT_BYTES, MAX_ROWS, load_report
from keybind_manager.keycodes import is_valid_code
from keybind_manager.parsers.ess import LIMIT
from tools.probe_pex_saved_values import _digest, _report_sites


def _scope_names(scope: dict, field: str) -> set[str]:
    names = scope.get(field)
    if (
        not isinstance(names, list)
        or any(not isinstance(name, str) or not name for name in names)
        or len(names) != len(set(names))
    ):
        raise ValueError("Invalid frozen candidate scope")
    return set(names)


def _save_rows(report: dict, sites: list[dict], *, globals_report: bool = False) -> dict:
    """Index validated observation rows by save and call site."""
    saves = report.get("saves")
    if (
        type(report.get("schema")) is not int
        or report["schema"] != 1
        or not isinstance(saves, list)
        or not 0 < len(saves) <= 64
    ):
        raise ValueError("Invalid Papyrus value report")
    result = {}
    row_count = 0
    for save in saves:
        if not isinstance(save, dict):
            raise ValueError("Invalid Papyrus save observation")
        fingerprint = save.get("ess_sha256")
        if (
            not isinstance(fingerprint, str)
            or not re.fullmatch(r"[0-9a-fA-F]{64}", fingerprint)
            or fingerprint.casefold() in result
        ):
            raise ValueError("Invalid or duplicate ESS identity")
        values = {}
        collections = [("observations", "saved_global" if globals_report else "saved_member")]
        if not globals_report:
            collections.append(("call_observations", "call_argument"))
        for field, source in collections:
            observations = save.get(field)
            if not isinstance(observations, list):
                raise ValueError("Missing Papyrus observation collection")
            row_count += len(observations)
            if row_count > MAX_ROWS:
                raise ValueError("Papyrus observation budget exceeded")
            for row in observations:
                if not isinstance(row, dict):
                    raise ValueError("Invalid Papyrus observation")
                index, status, raw = row.get("site_index"), row.get("status"), row.get("raw_value")
                if (
                    type(index) is not int
                    or not 0 <= index < len(sites)
                    or index in values
                    or not isinstance(status, str)
                    or "raw_value" not in row
                    or ("kind" in row and row["kind"] != sites[index].get("kind"))
                    or ("method" in row and row["method"] != sites[index].get("method"))
                    or (raw is not None and type(raw) is not int)
                    or (
                        status == "valid_key_value"
                        and (type(raw) is not int or not is_valid_code(raw))
                    )
                    or (
                        status == "unbound_value"
                        and (
                            raw not in (-1, 0)
                            or sites[index].get("kind") not in ("keymap", "keymap_update")
                        )
                    )
                ):
                    raise ValueError("Invalid or duplicate Papyrus observation")
                values[index] = {**row, "evidence_source": source}
        result[fingerprint.casefold()] = values
    return result


def _named(site: dict) -> bool:
    return isinstance(site.get("label"), str) and bool(site["label"].strip())


def summarize_scope(
    scope: dict, pex: dict, saved: dict, globals_report: dict | None, selected: str
) -> dict:
    """Separate assigned named declarations from call arguments and unresolved evidence."""
    targets = _scope_names(scope, "plain_skyui_mcm_candidate_mods")
    prior = _scope_names(scope, "prior_value_hint_providers")
    if not targets or targets & prior:
        raise ValueError("Target scope overlaps prior evidence")
    sites = _report_sites(pex)
    details = pex.get("candidate_details")
    if not isinstance(details, dict) or set(details) != targets:
        raise ValueError("PEX scan does not match the frozen target scope")
    observations = _save_rows(saved, sites)
    if selected not in observations:
        raise ValueError("Selected ESS was not measured")
    if globals_report is not None:
        global_rows = _save_rows(globals_report, sites, globals_report=True)
        if set(global_rows) != set(observations):
            raise ValueError("Global and Papyrus observations use different saves")
        for fingerprint, rows in global_rows.items():
            for index, row in rows.items():
                existing = observations[fingerprint].get(index)
                if existing and existing["raw_value"] is not None:
                    raise ValueError("Multiple value sources claim one Papyrus site")
                observations[fingerprint][index] = row

    by_provider = defaultdict(list)
    named_assigned, named_literal, other_valid, named_clear, unknown_values = [], [], [], [], []
    for index, site in enumerate(sites):
        provider = site.get("winning_provider")
        if provider not in targets:
            continue
        value = observations[selected].get(index, {"status": "not_read", "raw_value": None})
        other_saves = [rows.get(index) for rows in observations.values()]
        stable = all(
            row is not None
            and row["status"] == value["status"]
            and row["raw_value"] == value["raw_value"]
            for row in other_saves
        )
        row = {
            "site_index": index,
            "provider": provider,
            "filename": site.get("filename"),
            "archive_file": site.get("archive_file"),
            "receiver_provider": site.get("receiver_winning_provider"),
            "receiver_archive_file": site.get("receiver_archive_file"),
            "declaring_provider": site.get("declaring_winning_provider"),
            "declaring_archive_file": site.get("declaring_archive_file"),
            "script": site.get("script"),
            "function": site.get("function"),
            "state": site.get("state"),
            "instruction_offset": site.get("instruction_offset"),
            "kind": site.get("kind"),
            "method": site.get("method"),
            "label": site.get("label"),
            "state_token": site.get("state_token"),
            "key_expression": site["key_expression"],
            "selected_value": value,
            "same_status_and_value_all_saves": stable,
            "confirmed_action": False,
        }
        by_provider[provider].append(row)
        if value["status"] == "valid_key_value":
            if site.get("kind") == "keymap" and _named(site):
                if value.get("evidence_source") in ("saved_member", "saved_global"):
                    named_assigned.append(row)
                elif site["key_expression"].get("kind") == "literal":
                    named_literal.append(row)
                else:
                    other_valid.append(row)
            else:
                other_valid.append(row)
        elif value["status"] == "unbound_value" and site.get("kind") == "keymap" and _named(site):
            if value.get("evidence_source") in ("saved_member", "saved_global"):
                named_clear.append(row)
        elif value["status"] == "unknown_value":
            unknown_values.append(row)

    assigned_providers = {row["provider"] for row in named_assigned}
    literal_providers = {row["provider"] for row in named_literal}
    call_providers = {row["provider"] for row in other_valid}
    all_valid_providers = assigned_providers | literal_providers | call_providers
    clear_providers = {row["provider"] for row in named_clear}
    candidate_rows = []
    for provider in sorted(targets):
        detail = details[provider]
        rows = by_provider.get(provider, [])
        candidate_rows.append(
            {
                "provider": provider,
                "inventory": detail,
                "has_named_saved_value": provider in assigned_providers,
                "has_literal_named_declaration": provider in literal_providers,
                "has_other_valid_call_evidence": provider in call_providers,
                "has_named_saved_clear": provider in clear_providers,
                "site_status_counts": dict(
                    Counter(row["selected_value"]["status"] for row in rows)
                ),
                "sites": rows,
            }
        )
    return {
        "schema": 1,
        "method": "Named typed declarations joined to saved values; literals, updates, "
        "registrations and polls are distinct evidence. Site counts do not establish unique actions.",
        "selected_ess_sha256": selected,
        "summary": {
            "target_count": len(targets),
            "save_count": len(observations),
            "target_providers_with_winning_sites": len(by_provider),
            "named_saved_valid_sites": len(named_assigned),
            "named_saved_valid_sites_stable_across_saves": sum(
                row["same_status_and_value_all_saves"] for row in named_assigned
            ),
            "named_saved_valid_providers": len(assigned_providers),
            "named_saved_distinct_key_codes": len(
                {row["selected_value"]["raw_value"] for row in named_assigned}
            ),
            "named_saved_distinct_stateful_controls": len(
                {
                    (row["provider"], row["script"], row["state_token"])
                    for row in named_assigned
                    if isinstance(row["state_token"], str) and row["state_token"]
                }
            ),
            "named_saved_valid_by_source": dict(
                Counter(row["selected_value"]["evidence_source"] for row in named_assigned)
            ),
            "named_saved_clear_sites": len(named_clear),
            "named_saved_clear_providers": len(clear_providers),
            "named_literal_sites": len(named_literal),
            "other_valid_call_sites": len(other_valid),
            "other_valid_call_sites_by_kind": dict(Counter(row["kind"] for row in other_valid)),
            "other_valid_call_providers": len(call_providers),
            "unknown_value_sites": len(unknown_values),
            "all_valid_value_evidence_providers": len(all_valid_providers),
            "prior_value_evidence_providers": len(prior),
            "combined_prior_or_named_saved_providers": len(prior | assigned_providers),
            "combined_value_evidence_providers": len(prior | all_valid_providers),
        },
        "new_named_saved_provider_hints": sorted(assigned_providers),
        "new_other_value_provider_hints": sorted(
            (literal_providers | call_providers) - assigned_providers
        ),
        "candidates": candidate_rows,
    }


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("scope", "pex-report", "saved-values", "selected-save", "output"):
        parser.add_argument("--" + name, type=Path, required=True)
    parser.add_argument("--global-values", type=Path)
    args = parser.parse_args(argv)
    try:
        paths = {"scope": args.scope, "pex": args.pex_report, "saved": args.saved_values}
        if args.global_values:
            paths["global"] = args.global_values
        fingerprints = {name: _digest(path, MAX_REPORT_BYTES) for name, path in paths.items()}
        reports = {name: load_report(path) for name, path in paths.items()}
        if any(
            _digest(path, MAX_REPORT_BYTES) != fingerprints[name] for name, path in paths.items()
        ):
            raise ValueError("Papyrus input reports changed while reading")
        for name in ("saved", "global"):
            if name in reports and reports[name].get("pex_report_sha256") != fingerprints["pex"]:
                raise ValueError("Papyrus value report belongs to another PEX scan")
        sources = reports["pex"].get("source_fingerprints")
        if not isinstance(sources, dict) or sources.get("inventory") != fingerprints["scope"]:
            raise ValueError("PEX scan used a different candidate scope")
        selected = _digest(args.selected_save, LIMIT)
        result = summarize_scope(
            reports["scope"], reports["pex"], reports["saved"], reports.get("global"), selected
        )
        if _digest(args.selected_save, LIMIT) != selected:
            raise ValueError("Selected ESS changed during comparison")
        result["source_fingerprints"] = fingerprints
        payload = json.dumps(result, indent=2, ensure_ascii=True) + "\n"
        if len(payload.encode("utf-8")) > MAX_REPORT_BYTES:
            raise ValueError("Papyrus coverage report exceeds size limit")
        with args.output.open("x", encoding="utf-8") as stream:
            stream.write(payload)
        print(json.dumps(result["summary"], indent=2))
    except (OSError, ValueError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
