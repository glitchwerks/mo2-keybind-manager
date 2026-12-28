"""Measure engine mappings, Papyrus queries and native listener ownership separately."""

from __future__ import annotations

import argparse
import json
from collections import Counter
from pathlib import Path

from keybind_manager.keycodes import controlmap_to_code, is_valid_code
from keybind_manager.parsers.controlmap import DEVICES, PARSER, SE_CONTEXTS, VFS_PATH, context_name
from keybind_manager.vfs import FileCopy
from tools.probe_key_registrations import mod_providers, save_digest
from tools.probe_passive_keybinds import read_passive_report, read_request


def _mapping(context: str, event: str, device: str, code: int) -> tuple[str, str, str, int]:
    return context.casefold(), event.casefold(), device, code


def compare_control_map(events: list[dict], offline: set[tuple], status: str) -> dict:
    """Compare normalized base keys per context/action/device; retain raw modifier evidence."""
    rows = [event for event in events if event["kind"] == "control_map"]
    live = set()
    invalid = 0
    clear = 0
    for row in rows:
        device = DEVICES[row["device"]]
        key = controlmap_to_code(device, row["raw_key"])
        if key is None:
            if row["raw_key"] in (0xFF, 0xFFFF):
                clear += 1
            else:
                invalid += 1
            continue
        live.add(_mapping(context_name(SE_CONTEXTS[row["context"]]), row["control"], device, key))
    new = live - offline
    existing_identities = {mapping[:3] for mapping in offline}
    new_identities = {mapping[:3] for mapping in new} - existing_identities
    offline_values = {mapping[1:] for mapping in offline}
    new_values = {mapping[1:] for mapping in live} - offline_values
    return {
        "status": status,
        "raw_mapping_rows": len(rows),
        "valid_named_mappings": len(live),
        "distinct_named_action_device_identities": len({mapping[:3] for mapping in live}),
        "clear_or_sentinel_rows": clear,
        "unrecognized_raw_key_rows": invalid,
        "linked_rows": sum(row.get("linked") is True for row in rows),
        "raw_modifier_values": sorted(
            {row["raw_modifier"] for row in rows if row.get("raw_modifier") is not None}
        ),
        "offline_valid_mappings": len(offline),
        "matching_offline_mappings": len(live & offline),
        "additional_runtime_mappings": len(new),
        "new_action_device_identities": len(new_identities),
        "runtime_only_mappings_with_value_in_another_offline_context": sum(
            mapping[1:] in offline_values for mapping in new
        ),
        "new_action_device_key_values_ignoring_context": len(new_values),
        "by_device": {
            device: {
                "runtime": sum(mapping[2] == device for mapping in live),
                "offline": sum(mapping[2] == device for mapping in offline),
                "matching": sum(mapping[2] == device for mapping in live & offline),
                "runtime_only": sum(mapping[2] == device for mapping in new),
            }
            for device in DEVICES
        },
        "gamepad_basis": "XInput-mask normalization, gamepad family unverified",
        "offline_mappings_absent": len(offline - live) if status == "observed" else None,
        "runtime_only": sorted(new),
        "offline_only": sorted(offline - live) if status == "observed" else None,
    }


def compare_providers(
    events: list[dict],
    candidates: set[str],
    baseline: set[str],
    script_providers: dict[str, list[str]],
    module_providers: dict[str, list[str]],
) -> dict:
    """Keep value-bearing queries and listener capability hints in separate counts."""
    queries = [row for row in events if row["kind"] == "input_query"]
    valid_queries = [row for row in queries if is_valid_code(row["raw_key"])]
    query_rows = []
    query_hints = set()
    for row in valid_queries:
        script = row.get("caller_script")
        providers = script_providers.get(f"{script}.pex".casefold(), []) if script else []
        origin = providers[-1] if providers else None
        if origin in candidates:
            query_hints.add(origin)
        query_rows.append(
            {
                "query": row,
                "loose_script_providers": providers,
                "origin_hint": origin,
                "active_loose_winner_hint": providers[0] if providers else None,
            }
        )

    listeners = [row for row in events if row["kind"] == "native_listener"]
    modules = sorted(
        {row["native_module"].casefold() for row in listeners if row.get("native_module")}
    )
    module_rows = []
    listener_hints = set()
    for module in modules:
        providers = module_providers.get(module, [])
        origin = providers[0] if providers else None
        if origin in candidates:
            listener_hints.add(origin)
        module_rows.append(
            {"module": module, "loose_dll_providers": providers, "winning_provider_hint": origin}
        )

    return {
        "query": {
            "distinct_observed_queries": len(queries),
            "query_functions": dict(Counter(row["function"] for row in queries)),
            "origin_hint_basis": "Lowest-priority active loose PEX provider; executed provider and action attribution remain provisional.",
            "valid_numeric_queries": len(valid_queries),
            "distinct_valid_codes": sorted({row["raw_key"] for row in valid_queries}),
            "attributed_valid_queries": sum(
                bool(row["query"].get("caller_script")) for row in query_rows
            ),
            "unattributed_valid_queries": sum(
                not row["query"].get("caller_script") for row in query_rows
            ),
            "loose_script_value_hints": sorted(
                {row["origin_hint"] for row in query_rows if row["origin_hint"]}
            ),
            "candidate_value_hints": sorted(query_hints),
            "new_candidate_value_hints": sorted(query_hints - baseline),
            "evidence": query_rows,
        },
        "listener": {
            "listener_rows": len(listeners),
            "owner_hint_basis": "Winning active loose SKSE plugin DLL basename; other VFS layers and private input filters remain unverified.",
            "unattributed_listener_rows": sum(not row.get("native_module") for row in listeners),
            "distinct_modules": len(modules),
            "loose_mod_capability_hints": sorted(
                {
                    row["winning_provider_hint"]
                    for row in module_rows
                    if row["winning_provider_hint"]
                }
            ),
            "candidate_capability_hints": sorted(listener_hints),
            "new_candidate_capability_hints": sorted(listener_hints - baseline - query_hints),
            "evidence": module_rows,
        },
        "baseline_candidate_value_hints": sorted(baseline),
        "combined_candidate_value_hints": sorted(baseline | query_hints),
        "candidate_count": len(candidates),
    }


class _ControlMapInputs:
    """Supply the released ControlMap parser with only the selected active source paths."""

    def __init__(self, copies: list[FileCopy], custom: Path | None, overwrite: Path):
        self.copies = copies
        self.custom = custom
        self.overwrite = overwrite

    def origins(self, vfs_path: str) -> list[FileCopy]:
        return self.copies if vfs_path == VFS_PATH else []

    def custom_controlmap(self) -> str:
        return str(self.custom) if self.custom else ""

    def overwrite_root(self) -> str:
        return str(self.overwrite)


def offline_controls(
    modlist: Path, mods: Path, game: Path, documents: Path | None
) -> tuple[set, dict]:
    """Reproduce the released text-source precedence for this comparison."""
    overwrite = mods.parent / "overwrite"
    provider_names = mod_providers(
        modlist, mods, {"controlmap.txt"}, directory="Interface/Controls/PC"
    )
    paths = [("Overwrite", overwrite / VFS_PATH)]
    paths.extend(
        (name, mods / name / VFS_PATH) for name in provider_names.get("controlmap.txt", [])
    )
    paths.append(("Game", game / "Data" / VFS_PATH))
    copies = [FileCopy(str(path), name) for name, path in paths if path.is_file()]
    customs = ([documents / "ControlMap_Custom.txt"] if documents else []) + [
        game / "ControlMap_Custom.txt"
    ]
    custom = next((path for path in customs if path.is_file()), None)
    parsed = PARSER.parse(_ControlMapInputs(copies, custom, overwrite))
    keys = {
        _mapping(row.context, row.action, row.source.setting.rsplit("/", 1)[-1], row.chord.code)
        for row in parsed.binds
        if row.chord
    }
    return keys, {
        "winning_source": copies[0].origin if copies else "Bundled vanilla fallback",
        "winning_source_sha256": save_digest(Path(copies[0].real_path)) if copies else None,
        "custom_file_sha256": save_digest(custom) if custom else None,
        "warnings": parsed.warnings,
        "comparison_basis": "Normalized base key per named context/action/device; modifiers and linked-target semantics remain separate.",
    }


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("request", type=Path)
    parser.add_argument("runtime", type=Path)
    parser.add_argument("ess", type=Path)
    parser.add_argument("cosave", type=Path)
    parser.add_argument("--registry-coverage", type=Path, required=True)
    parser.add_argument("--prior-coverage", type=Path, required=True)
    parser.add_argument("--prior-request", type=Path, required=True)
    parser.add_argument("--prior-runtime", type=Path, required=True)
    parser.add_argument("--inventory", type=Path, required=True)
    parser.add_argument("--modlist", type=Path, required=True)
    parser.add_argument("--mods", type=Path, required=True)
    parser.add_argument("--game", type=Path, required=True)
    parser.add_argument("--documents", type=Path)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args(argv)
    request = read_request(args.request)
    if (
        args.ess.stem != request.save
        or args.cosave.stem != request.save
        or save_digest(args.ess) != request.ess_digest
        or save_digest(args.cosave) != request.cosave_digest
    ):
        raise ValueError("Selected save files do not match the capture request")
    runtime_digest = save_digest(args.runtime)
    report = read_passive_report(args.runtime, request)
    if report.plugin_version != "0.3.3":
        raise ValueError("Expected runtime capture producer 0.3.3")
    registry = json.loads(args.registry_coverage.read_text(encoding="utf-8-sig"))
    prior = json.loads(args.prior_coverage.read_text(encoding="utf-8-sig"))
    if registry["report_sha256"] != runtime_digest:
        raise ValueError("Registry comparison belongs to a different runtime report")
    old_request = read_request(args.prior_request)
    old_report = read_passive_report(args.prior_runtime, old_request)
    if (
        old_report.plugin_version != "0.3.2"
        or prior["report_sha256"] != save_digest(args.prior_runtime)
        or (
            old_request.profile,
            old_request.load_order,
            old_request.ess_digest,
            old_request.cosave_digest,
            old_request.save,
        )
        != (
            request.profile,
            request.load_order,
            request.ess_digest,
            request.cosave_digest,
            request.save,
        )
    ):
        raise ValueError(
            "Prior comparison does not match the earlier capture or selected save scope"
        )
    candidates = set(
        json.loads(args.inventory.read_text(encoding="utf-8-sig"))["plain_skyui_mcm_candidate_mods"]
    )
    baseline = set(registry["candidate_provider_hints"]["combined_evidence_union"])
    previous = set(prior["candidate_provider_hints"]["combined_evidence_union"])
    if (
        not baseline <= candidates
        or not previous <= candidates
        or registry["candidate_provider_hints"]["candidate_count"] != len(candidates)
        or prior["candidate_provider_hints"]["candidate_count"] != len(candidates)
    ):
        raise ValueError("Candidate inventory does not match the registry comparisons")
    events = list(report.events)
    statuses = {cap["name"]: cap["status"] for cap in report.capabilities}
    keys, source = offline_controls(args.modlist, args.mods, args.game, args.documents)
    scripts = {
        f"{row['caller_script']}.pex".casefold()
        for row in events
        if row["kind"] == "input_query" and row.get("caller_script")
    }
    modules = {
        row["native_module"].casefold()
        for row in events
        if row["kind"] == "native_listener" and row.get("native_module")
    }
    result = compare_providers(
        events,
        candidates,
        baseline,
        mod_providers(args.modlist, args.mods, scripts, directory="Scripts"),
        mod_providers(args.modlist, args.mods, modules, directory="SKSE/Plugins"),
    )
    result["control_map"] = compare_control_map(events, keys, statuses["control_map_raw"])
    result["control_map"]["offline_source"] = source
    result["capabilities"] = list(report.capabilities)
    result["query"]["status"] = statuses["input_query"]
    result["listener"]["status"] = statuses["native_listener_snapshot"]
    result["previous_candidate_value_hints"] = sorted(previous)
    result["new_combined_value_hints_beyond_prior"] = sorted(
        set(result["combined_candidate_value_hints"]) - previous
    )
    result["report_sha256"] = runtime_digest
    result["method"] = (
        "Control-map base-key comparison, caller-attributed query values, and DLL ownership hints. Queries and listeners alone do not establish configurable actions."
    )
    if (
        save_digest(args.ess) != request.ess_digest
        or save_digest(args.cosave) != request.cosave_digest
        or save_digest(args.runtime) != runtime_digest
    ):
        raise ValueError("Selected save files changed during comparison")
    with args.output.open("x", encoding="utf-8") as stream:
        json.dump(result, stream, indent=2, ensure_ascii=False)
        stream.write("\n")
    print(
        json.dumps(
            {
                "control_map": {
                    k: v
                    for k, v in result["control_map"].items()
                    if k not in ("runtime_only", "offline_only")
                },
                "query": {
                    k: (len(v) if isinstance(v, list) else v)
                    for k, v in result["query"].items()
                    if k != "evidence"
                },
                "listener": {
                    k: (len(v) if isinstance(v, list) else v)
                    for k, v in result["listener"].items()
                    if k != "evidence"
                },
                "prior_candidate_count": len(previous),
                "combined_candidate_count": len(result["combined_candidate_value_hints"]),
                "new_candidate_count": len(result["new_combined_value_hints_beyond_prior"]),
            },
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
