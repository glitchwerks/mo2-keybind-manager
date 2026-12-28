"""Compare a direct SKSE registry snapshot against earlier registration evidence."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from keybind_manager.keycodes import is_valid_code
from keybind_manager.parsers.ess import read_save
from keybind_manager.parsers.skse_cosave import iter_records
from keybind_manager.parsers.skse_registration import (
    CORE_UID,
    Registration,
    _plugin_table,
    _recipient_plugin,
    read_registrations,
)
from tools.probe_key_registrations import measure, mod_providers, save_digest
from tools.probe_passive_keybinds import (
    REGISTRY_SNAPSHOT_CAPABILITY,
    PassiveReport,
    PassiveRequest,
    read_passive_report,
    read_request,
)


def _scope(request: PassiveRequest) -> tuple[str, ...]:
    """Identify the expected profile and save scope independently of session."""
    return (
        request.profile,
        request.load_order,
        request.ess_digest,
        request.cosave_digest,
        request.save,
    )


def _key_memberships(rows: list[Registration]) -> set[tuple[int, int]]:
    """Return valid numeric membership pairs, preserving full raw handles."""
    return {
        (row.handle, row.value)
        for row in rows
        if row.event == "key" and isinstance(row.value, int) and is_valid_code(row.value)
    }


def _low32(pairs: set[tuple[int, int]]) -> set[tuple[int, int]]:
    """Return provisional FormID/value pairs without claiming handle identity."""
    return {(recipient & 0xFFFFFFFF, code) for recipient, code in pairs if recipient & 0xFFFFFFFF}


def _snapshot_rows(report: PassiveReport, slots: dict[int, str]) -> list[Registration]:
    """Represent raw live membership using the same provisional slot lookup as the co-save."""
    rows = []
    for event in report.events:
        if event["kind"] != REGISTRY_SNAPSHOT_CAPABILITY:
            continue
        handle = int(event["receiver_handle"], 16)
        key = event.get("raw_key")
        rows.append(
            Registration(
                "control" if key is None else "key",
                event["control"] if key is None else key,
                handle,
                _recipient_plugin(handle, slots),
            )
        )
    return rows


def _hook_rows(report: PassiveReport | None, slots: dict[int, str]) -> list[Registration]:
    """Collect valid Form registration attempts, without inventing VM handles for them."""
    if report is None:
        return []
    pairs = {
        (event["receiver_form_id"], event["raw_key"])
        for event in report.events
        if event["kind"] == "registration_change"
        and event["operation"] == "register_key"
        and event["receiver_present"]
        and event["declaring_script"] == "Form"
        and event.get("receiver_form_id")
        and is_valid_code(event["raw_key"])
    }
    return [
        Registration("key", code, form, _recipient_plugin(form, slots))
        for form, code in sorted(pairs)
    ]


def _attempt_codes(report: PassiveReport | None) -> set[int]:
    """Collect valid attempted keys across Form, Alias and ActiveMagicEffect."""
    if report is None:
        return set()
    return {
        event["raw_key"]
        for event in report.events
        if event["kind"] == "registration_change"
        and event["operation"] == "register_key"
        and event["receiver_present"]
        and is_valid_code(event["raw_key"])
    }


def _names(rows: list[Registration]) -> set[str]:
    """Collect case-insensitive loose plugin names for provisional ownership lookup."""
    return {row.form_plugin_hint.casefold() for row in rows if row.form_plugin_hint}


def compare_registry_snapshot(
    report: PassiveReport,
    saved: list[Registration],
    previous: PassiveReport | None,
    slots: dict[int, str],
    providers: dict[str, list[str]],
    candidates: set[str],
    offline_candidates: set[str],
) -> dict:
    """Measure raw membership overlap and separately report provisional mod origin hints.

    Full handle equality across saves and sessions is a raw comparison. Low
    32-bit matches to Form callback recipients are weaker still. Neither
    establishes action identity. Only complete table snapshots support counts
    of saved membership missing from the sample.
    """
    if previous is not None and _scope(previous.request) != _scope(report.request):
        raise ValueError("Previous report belongs to a different profile or save scope")
    status = next(
        (
            row["status"]
            for row in report.capabilities
            if row["name"] == REGISTRY_SNAPSHOT_CAPABILITY
        ),
        "unavailable",
    )
    rows = _snapshot_rows(report, slots)
    old_hooks = _hook_rows(previous, slots)
    new_hooks = _hook_rows(report, slots)
    raw = {(row.handle, row.event, row.value) for row in rows}
    saved_raw = {(row.handle, row.event, row.value) for row in saved}
    keys = _key_memberships(rows)
    saved_keys = _key_memberships(saved)
    low32_keys, saved_low32 = _low32(keys), _low32(saved_keys)
    prior_forms, current_forms = _key_memberships(old_hooks), _key_memberships(new_hooks)
    codes = {code for _, code in keys}
    saved_codes = {code for _, code in saved_keys}
    prior_attempt_codes = _attempt_codes(previous)
    current_attempt_codes = _attempt_codes(report)

    evidence = measure(rows, providers, candidates, {})
    for item, row in zip(evidence["registrations"], rows):
        item["raw_saved_membership_match"] = (row.handle, row.event, row.value) in saved_raw
        hint_pair = (row.handle & 0xFFFFFFFF, row.value)
        item["prior_form_key_attempt_low32_match"] = hint_pair in prior_forms
        item["current_form_key_attempt_low32_match"] = hint_pair in current_forms
    snapshot_hints = set(evidence["candidate_matches"])
    saved_hints = set(measure(saved, providers, candidates, {})["candidate_matches"])
    prior_hints = set(measure(old_hooks, providers, candidates, {})["candidate_matches"])
    current_hints = set(measure(new_hooks, providers, candidates, {})["candidate_matches"])
    baseline_hints = saved_hints | prior_hints | offline_candidates
    complete = status == "observed"

    return {
        "method": "Raw subscription membership and provisional origin hints; action identity unverified",
        "origin_hint_basis": (
            "The selected co-save and ESS plugin slots are used for provisional low-32-bit "
            "origin hints and loose provider lookup. Live handle remapping and attached script "
            "identity remain unverified."
        ),
        "comparison_basis": (
            "Full raw VM handle equality compares the stored and sampled bits across "
            "save/session. Registry status observed means both tables were copied completely. "
            "Partial or unavailable snapshots cannot establish absence of saved memberships."
        ),
        "snapshot": {
            "status": status,
            "membership_count": len(raw),
            "valid_key_membership_count": len(keys),
            "invalid_key_membership_count": sum(row.event == "key" for row in rows) - len(keys),
            "control_membership_count": sum(row.event == "control" for row in rows),
            "distinct_recipient_handles": len({row.handle for row in rows}),
            "distinct_valid_key_codes": sorted(codes),
            "distinct_valid_low32_key_pairs": len(low32_keys),
        },
        "saved_comparison": {
            "saved_membership_count": len(saved_raw),
            "saved_valid_key_membership_count": len(saved_keys),
            "saved_distinct_valid_key_codes": sorted(saved_codes),
            "raw_memberships_in_common": len(raw & saved_raw),
            "new_raw_memberships": len(raw - saved_raw),
            "saved_raw_memberships_not_observed": len(saved_raw - raw) if complete else None,
            "raw_valid_key_memberships_in_common": len(keys & saved_keys),
            "new_raw_valid_key_memberships": len(keys - saved_keys),
            "valid_saved_key_memberships_not_observed": len(saved_keys - keys)
            if complete
            else None,
            "new_low32_valid_key_pairs": len(low32_keys - saved_low32),
            "new_valid_key_codes": sorted(codes - saved_codes),
        },
        "hook_comparison": {
            "prior_form_key_attempt_pairs": len(prior_forms),
            "current_form_key_attempt_pairs": len(current_forms),
            "prior_distinct_valid_attempt_codes": sorted(prior_attempt_codes),
            "current_distinct_valid_attempt_codes": sorted(current_attempt_codes),
            "new_valid_codes_beyond_saved_and_prior_hooks": sorted(
                codes - saved_codes - prior_attempt_codes
            ),
            "new_valid_codes_beyond_saved_and_all_hooks": sorted(
                codes - saved_codes - prior_attempt_codes - current_attempt_codes
            ),
            "prior_form_key_pairs_observed": len(low32_keys & prior_forms),
            "current_form_key_pairs_observed": len(low32_keys & current_forms),
            "new_low32_pairs_beyond_saved_and_prior_hooks": len(
                low32_keys - saved_low32 - prior_forms
            ),
            "new_low32_pairs_beyond_saved_and_all_hooks": len(
                low32_keys - saved_low32 - prior_forms - current_forms
            ),
        },
        "candidate_provider_hints": {
            "candidate_count": len(candidates),
            "snapshot": sorted(snapshot_hints),
            "saved": sorted(saved_hints),
            "prior_hooks": sorted(prior_hints),
            "current_hooks": sorted(current_hints),
            "offline_named_valid_values": sorted(offline_candidates),
            "new_beyond_saved_and_prior_hooks": sorted(snapshot_hints - saved_hints - prior_hints),
            "new_beyond_prior_and_offline": sorted(snapshot_hints - baseline_hints),
            "new_beyond_all_hooks_and_offline": sorted(
                snapshot_hints - baseline_hints - current_hints
            ),
            "prior_evidence_union": sorted(baseline_hints),
            "combined_evidence_union": sorted(baseline_hints | snapshot_hints | current_hints),
        },
        "snapshot_memberships": evidence["registrations"],
    }


def _read_slots(ess: Path, cosave: Path) -> dict[int, str]:
    """Require the exact selected save and co-save plugin slot tables to agree."""
    ess_slots = {
        slot: name.decode("utf-8").casefold() for name, slot in read_save(str(ess)).plugins.items()
    }
    cosave_slots = next(
        (
            _plugin_table(payload)
            for tag, _, payload in iter_records(cosave, CORE_UID, label="registry comparison")
            if tag == b"NGLP"
        ),
        None,
    )
    if cosave_slots is None or ess_slots != {
        slot: name.casefold() for slot, name in cosave_slots.items()
    }:
        raise ValueError("Selected ESS and co-save plugin slot tables disagree")
    return cosave_slots


def main(argv: list[str] | None = None) -> None:
    """Write private evidence and print sanitized comparison counts."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("request", type=Path)
    parser.add_argument("runtime", type=Path)
    parser.add_argument("ess", type=Path)
    parser.add_argument("cosave", type=Path)
    parser.add_argument("--prior-request", required=True, type=Path)
    parser.add_argument("--prior-report", required=True, type=Path)
    parser.add_argument("--prior-audit", type=Path)
    parser.add_argument("--inventory", required=True, type=Path)
    parser.add_argument("--modlist", required=True, type=Path)
    parser.add_argument("--mods", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args(argv)
    expected = read_request(args.request)
    if (
        args.ess.stem != expected.save
        or args.cosave.stem != expected.save
        or save_digest(args.ess) != expected.ess_digest
        or save_digest(args.cosave) != expected.cosave_digest
    ):
        raise ValueError("Preserved request does not match selected files")
    report = read_passive_report(args.runtime, expected)
    prior = read_passive_report(args.prior_report, read_request(args.prior_request))
    saved = read_registrations(args.cosave)
    if set(expected.handles) != {row.handle for row in saved}:
        raise ValueError("Preserved request does not match saved recipients")
    slots = _read_slots(args.ess, args.cosave)
    names = _names(
        saved + _snapshot_rows(report, slots) + _hook_rows(prior, slots) + _hook_rows(report, slots)
    )
    providers = mod_providers(args.modlist, args.mods, names)
    candidates = set(
        json.loads(args.inventory.read_text(encoding="utf-8-sig"))["plain_skyui_mcm_candidate_mods"]
    )
    offline_candidates: set[str] = set()
    if args.prior_audit:
        audit = json.loads(args.prior_audit.read_text(encoding="utf-8-sig"))
        if audit["report_sha256"] != save_digest(args.prior_report) or audit[
            "candidate_inventory_count"
        ] != len(candidates):
            raise ValueError("Previous audit does not match the previous report or inventory")
        offline_candidates = set(audit["offline_named_valid_pex_candidates"]) | set(
            audit["offline_named_valid_JsonUtil_candidates"]
        )
        if not offline_candidates <= candidates:
            raise ValueError("Offline audit providers do not match candidate inventory")

    result = compare_registry_snapshot(
        report, saved, prior, slots, providers, candidates, offline_candidates
    )
    if (
        save_digest(args.ess) != expected.ess_digest
        or save_digest(args.cosave) != expected.cosave_digest
    ):
        raise ValueError("Selected files changed during registry comparison")
    result["report_sha256"] = save_digest(args.runtime)
    result["prior_report_sha256"] = save_digest(args.prior_report)
    result["ess_cosave_slot_table_match_count"] = len(slots)
    result["identity_verified"] = report.identity_verified
    with args.output.open("x", encoding="utf-8") as stream:
        json.dump(result, stream, indent=2, ensure_ascii=False)
        stream.write("\n")
    print(
        json.dumps(
            {
                "snapshot": result["snapshot"],
                "saved_comparison": result["saved_comparison"],
                "hook_comparison": result["hook_comparison"],
                "candidate_provider_hint_counts": {
                    key: len(value) if isinstance(value, list) else value
                    for key, value in result["candidate_provider_hints"].items()
                },
            },
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
