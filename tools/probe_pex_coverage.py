"""Compare typed PEX/ESS evidence by candidate provider and exact call site."""

from __future__ import annotations

import argparse
import json
import re
from collections import defaultdict
from pathlib import Path

from keybind_manager.discovery import MAX_REPORT_BYTES, MAX_ROWS, load_report
from keybind_manager.keycodes import is_valid_code
from tools.probe_pex_saved_values import _digest, _member_sites

_UNRESOLVED = {
    "invalid_locator",
    "multiple_static_forms",
    "no_unambiguous_static_form",
    "unresolved_member",
    "unresolved_reference",
}
_NOT_READ = {"status": "not_read", "raw_value": None}


def _indexes(pex: dict, saved: dict):
    """Validate call-site and per-save observation indexes without inferring actions."""
    for report in (pex, saved):
        if type(report.get("schema")) is not int or report["schema"] != 1:
            raise ValueError("Unsupported PEX evidence schema")
    sites = pex.get("sites")
    saves = saved.get("saves")
    if not isinstance(sites, list) or len(sites) > MAX_ROWS:
        raise ValueError("Invalid or excessive PEX sites")
    if not isinstance(saves, list) or not 0 < len(saves) <= 64:
        raise ValueError("Invalid saved-value inputs")
    selected_indexes = {index for index, _ in _member_sites(pex)}
    identities = {}
    by_index = {}
    for index, site in enumerate(sites):
        if not isinstance(site, dict):
            raise ValueError("Invalid PEX site")
        if site.get("kind") != "keymap":
            continue
        identity = tuple(
            site.get(name)
            for name in ("filename", "winning_provider", "script", "function", "state", "method")
        )
        offset = site.get("instruction_offset")
        originals = site.get("original_candidates")
        if (
            not all(isinstance(item, str) and len(item) <= 4096 for item in identity)
            or type(offset) is not int
            or offset < 0
            or not isinstance(originals, list)
            or any(not isinstance(name, str) for name in originals)
            or not isinstance(site.get("key_expression"), dict)
            or not isinstance(site.get("label"), (str, type(None)))
        ):
            raise ValueError("Invalid PEX site identity")
        identity += (offset,)
        if identity in identities:
            raise ValueError("Duplicate PEX call-site identity")
        identities[identity] = index
        by_index[index] = identity

    observations = {}
    count = 0
    for save in saves:
        if not isinstance(save, dict):
            raise ValueError("Invalid saved-value input")
        fingerprint = save.get("ess_sha256")
        rows = save.get("observations")
        if (
            not isinstance(fingerprint, str)
            or not re.fullmatch(r"[0-9a-fA-F]{64}", fingerprint)
            or fingerprint.casefold() in observations
            or not isinstance(rows, list)
        ):
            raise ValueError("Invalid or duplicate save fingerprint")
        indexed = {}
        count += len(rows)
        if count > MAX_ROWS:
            raise ValueError("Saved-value observation budget exceeded")
        for row in rows:
            if not isinstance(row, dict):
                raise ValueError("Invalid saved-value observation")
            index, status, raw = row.get("site_index"), row.get("status"), row.get("raw_value")
            if type(index) is not int or index not in selected_indexes or index in indexed:
                raise ValueError("Invalid or duplicate saved-value site index")
            valid_int = type(raw) is int
            if not isinstance(status, str) or not (
                (status == "valid_key_value" and valid_int and is_valid_code(raw))
                or (status == "unbound_value" and valid_int and raw in (0, -1))
                or (
                    status == "unknown_value"
                    and valid_int
                    and raw not in (0, -1)
                    and not is_valid_code(raw)
                )
                or (status in _UNRESOLVED and raw is None)
            ):
                raise ValueError("Invalid saved-value status or raw key")
            indexed[index] = row
        observations[fingerprint.casefold()] = indexed
    if len(by_index) * len(observations) > MAX_ROWS:
        raise ValueError("Combined PEX coverage row budget exceeded")
    return identities, by_index, observations


def _rows(pex, by_index, observations, fingerprints):
    result = {}
    for index in by_index:
        site = pex["sites"][index]
        values = [observations[digest].get(index, _NOT_READ) for digest in fingerprints]
        statuses = {value["status"] for value in values}
        valid = statuses == {"valid_key_value"}
        raw = {value["raw_value"] for value in values}
        result[index] = {
            **site,
            "site_index": index,
            "values": values,
            "valid_value_in_all_saves": valid,
            "stable_valid_value": valid and len(raw) == 1,
            "named_valid_value_in_all_saves": valid and bool((site.get("label") or "").strip()),
            "clear_value_in_all_saves": statuses == {"unbound_value"},
            "unknown_value_in_all_saves": statuses == {"unknown_value"},
        }
    return result


def _provider_index(rows):
    winners, associations = defaultdict(list), defaultdict(set)
    for index, row in rows.items():
        winners[row["winning_provider"]].append(row)
        for original in row["original_candidates"]:
            associations[original].add(index)
    return winners, associations


def _counts(rows, associations=()):
    return {
        "winning_keymap_sites": len(rows),
        "original_associated_keymap_sites": len(associations),
        "valid_value_sites": sum(row["valid_value_in_all_saves"] for row in rows),
        "named_valid_value_sites": sum(row["named_valid_value_in_all_saves"] for row in rows),
        "stable_valid_value_sites": sum(row["stable_valid_value"] for row in rows),
        "clear_value_sites": sum(row["clear_value_in_all_saves"] for row in rows),
        "unknown_value_sites": sum(row["unknown_value_in_all_saves"] for row in rows),
        "literal_expression_sites": sum(
            row["key_expression"].get("kind") == "literal" for row in rows
        ),
    }


def compare_coverage(
    candidates: list[str],
    current_pex: dict,
    current_saved: dict,
    baseline_pex: dict,
    baseline_saved: dict,
    form_hints: set[str] | None = None,
) -> dict:
    """Compare the same ESS fingerprints using exact typed PEX site identities.

    Counts are call-site evidence (including repeated labels), and provider
    associations are provisional based on the input loose-script scope.
    """
    if (
        not isinstance(candidates, list)
        or len(candidates) > MAX_ROWS
        or any(not isinstance(name, str) or not name.strip() for name in candidates)
        or len(set(candidates)) != len(candidates)
    ):
        raise ValueError("Invalid candidate provider inventory")
    current_ids, current_index, current_obs = _indexes(current_pex, current_saved)
    baseline_ids, baseline_index, baseline_obs = _indexes(baseline_pex, baseline_saved)
    if current_obs.keys() != baseline_obs.keys():
        raise ValueError("Coverage comparisons require identical ESS fingerprints")
    fingerprints = list(current_obs)
    current = _rows(current_pex, current_index, current_obs, fingerprints)
    baseline = _rows(baseline_pex, baseline_index, baseline_obs, fingerprints)
    new_named = set()
    for index, row in current.items():
        previous = baseline.get(baseline_ids.get(current_index[index], -1))
        row["baseline_site_index"] = previous["site_index"] if previous else None
        row["baseline_values"] = previous["values"] if previous else []
        if row["named_valid_value_in_all_saves"] and (
            not previous or not previous["named_valid_value_in_all_saves"]
        ):
            new_named.add(index)

    current_winners, current_originals = _provider_index(current)
    baseline_winners, baseline_originals = _provider_index(baseline)
    result = []
    for name in sorted(candidates, key=str.casefold):
        winning = current_winners[name]
        result.append(
            {
                "candidate": name,
                "registration_form_hint": name in form_hints if form_hints is not None else None,
                "current": _counts(winning, current_originals[name]),
                "baseline": _counts(baseline_winners[name], baseline_originals[name]),
                "current_winning_site_indexes": [row["site_index"] for row in winning],
                "current_original_site_indexes": sorted(current_originals[name]),
                "new_named_valid_site_indexes": sorted(
                    row["site_index"] for row in winning if row["site_index"] in new_named
                ),
            }
        )

    def aggregate(winners, originals):
        rows = [row for candidate in candidates for row in winners[candidate]]
        associations = {index for candidate in candidates for index in originals[candidate]}
        counts = _counts(rows, associations)
        for name, metric in (
            ("providers_with_keymap_sites", "winning_keymap_sites"),
            ("providers_with_valid_values", "valid_value_sites"),
            ("providers_with_named_valid_values", "named_valid_value_sites"),
        ):
            counts[name] = sum(_counts(winners[candidate])[metric] > 0 for candidate in candidates)
        return counts

    return {
        "schema": 1,
        "scope_status": "unverified",
        "method": "Compare identical ESS inputs and exact loose PEX call-site identities. "
        "Labels and typed saved values are evidence, with repeated sites retained. "
        "These counts do not establish active or unique configured actions.",
        "ess_sha256": fingerprints,
        "summary": {
            "candidate_count": len(candidates),
            "save_count": len(fingerprints),
            "all_current_keymap_sites": len(current),
            "all_baseline_keymap_sites": len(baseline),
            "new_call_sites": len(current_ids.keys() - baseline_ids.keys()),
            "removed_call_sites": len(baseline_ids.keys() - current_ids.keys()),
            "current": aggregate(current_winners, current_originals),
            "baseline": aggregate(baseline_winners, baseline_originals),
            "candidate_providers_with_new_named_valid_sites": sum(
                bool(row["new_named_valid_site_indexes"]) for row in result
            ),
        },
        "candidates": result,
        "sites": list(current.values()),
        "removed_baseline_site_indexes": sorted(
            baseline_ids[key] for key in baseline_ids.keys() - current_ids.keys()
        ),
    }


def _read_verified(path: Path) -> tuple[dict, str]:
    fingerprint = _digest(path, MAX_REPORT_BYTES)
    report = load_report(path)
    if _digest(path, MAX_REPORT_BYTES) != fingerprint:
        raise ValueError("Evidence report changed while reading")
    return report, fingerprint


def _read_pair(pex: Path, values: Path) -> tuple[dict, dict, dict]:
    calls, pex_hash = _read_verified(pex)
    observed, saved_hash = _read_verified(values)
    if observed.get("pex_report_sha256") != pex_hash:
        raise ValueError("PEX/ESS evidence fingerprint mismatch")
    return calls, observed, {"pex_sha256": pex_hash, "saved_values_sha256": saved_hash}


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    for name in (
        "inventory",
        "pex-report",
        "saved-values",
        "baseline-pex-report",
        "baseline-saved-values",
        "output",
    ):
        parser.add_argument("--" + name, type=Path, required=True)
    parser.add_argument("--registrations-report", type=Path)
    args = parser.parse_args(argv)
    try:
        if args.output.exists() or args.output.is_symlink():
            raise ValueError("Output must be a new file")
        inventory, inventory_hash = _read_verified(args.inventory)
        candidates = inventory.get("plain_skyui_mcm_candidate_mods")
        hints = None
        hints_hash = None
        if args.registrations_report:
            registrations, hints_hash = _read_verified(args.registrations_report)
            names = registrations.get("candidate_matches")
            if not isinstance(names, list) or any(not isinstance(name, str) for name in names):
                raise ValueError("Invalid registration form-provider hints")
            hints = set(names)
        current_pex, current, current_hashes = _read_pair(args.pex_report, args.saved_values)
        baseline_pex, baseline, baseline_hashes = _read_pair(
            args.baseline_pex_report, args.baseline_saved_values
        )
        result = compare_coverage(candidates, current_pex, current, baseline_pex, baseline, hints)
        result["source_fingerprints"] = {
            "current": current_hashes,
            "baseline": baseline_hashes,
            "inventory_sha256": inventory_hash,
            "registration_report_sha256": hints_hash,
        }
        payload = json.dumps(result, ensure_ascii=True, indent=2) + "\n"
        if len(payload) > MAX_REPORT_BYTES:
            raise ValueError("Coverage report exceeds size limit")
        with args.output.open("x", encoding="utf-8") as stream:
            stream.write(payload)
        print(json.dumps(result["summary"], indent=2))
    except (OSError, ValueError) as exc:
        parser.error(
            str(exc) if isinstance(exc, ValueError) else "Unable to read or write evidence"
        )


if __name__ == "__main__":
    main()
