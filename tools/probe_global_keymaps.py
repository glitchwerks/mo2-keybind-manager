"""Correlate typed Papyrus GlobalVariable key lookups with selected ESS values."""

from __future__ import annotations

import argparse
import json
import math
from collections import Counter
from pathlib import Path

from keybind_manager.discovery import MAX_REPORT_BYTES, load_report
from keybind_manager.keycodes import is_valid_code
from keybind_manager.parsers.ess import LIMIT, Save, read_save
from keybind_manager.parsers.save_keys import MemberQuery, read_typed_members, script_static_forms
from tools.probe_pex_saved_values import _MAX_SAVES, _digest, _report_sites, _valid_locator


def _global_sites(report: dict) -> list[tuple[int, dict]]:
    selected = []
    for index, site in enumerate(_report_sites(report)):
        expression = site["key_expression"]
        if expression.get("kind") not in {"global_member", "reference_global_member"}:
            continue
        if expression.get("type") != "int":
            continue
        owner = site.get("callee_class")
        method = site.get("method")
        if not isinstance(owner, str) or not isinstance(method, str):
            continue
        owner = owner.casefold()
        method = method.casefold()
        kind = site.get("kind")
        if (
            (
                kind == "keymap"
                and owner == "ski_configbase"
                and method in ("addkeymapoption", "addkeymapoptionst")
            )
            or (
                kind == "keymap_update"
                and owner == "ski_configbase"
                and method in ("setkeymapoptionvalue", "setkeymapoptionvaluest")
            )
            or (
                kind == "registration"
                and owner in ("form", "alias", "activemagiceffect")
                and method == "registerforkey"
            )
            or (kind == "poll" and owner == "input" and method == "iskeypressed")
        ):
            selected.append((index, site))
    return selected


def analyze_global_values(report: dict, save: Save) -> dict:
    """Require an exact typed saved GlobalVariable reference and its saved float.

    A native object's serialized ID need not encode a FormID. Resolve its
    actual static instance header through the existing Papyrus reader before
    comparing against the saved global table. Float coercions with fractional
    values are deliberately unresolved. Call-site evidence remains provisional.
    """
    selected = _global_sites(report)
    forms = script_static_forms(
        save, {site["script"] for _, site in selected if _valid_locator(site.get("script"))}
    )
    queries = {}
    reference_queries = {}
    status = {}
    for index, site in selected:
        expression = site["key_expression"]
        script = site.get("script")
        declaring = expression.get("declaring_script")
        member = expression.get("member")
        if not all(_valid_locator(name) for name in (script, declaring, member)):
            status[index] = "invalid_global_locator"
            continue
        candidates = forms[script]
        if len(candidates) != 1:
            status[index] = "ambiguous_script_instance" if candidates else "missing_script_instance"
            continue
        if expression["kind"] == "reference_global_member":
            receiver = tuple(
                expression.get(name)
                for name in ("receiver_script", "receiver_declaring_script", "receiver_member")
            )
            if not all(_valid_locator(name) for name in receiver):
                status[index] = "invalid_global_locator"
                continue
            receiver_type, receiver_declaring, receiver_member = receiver
            reference_queries[index] = MemberQuery(
                candidates[0], script, receiver_declaring, receiver_member, receiver_type
            )
        else:
            queries[index] = MemberQuery(candidates[0], script, declaring, member, "GlobalVariable")

    references = read_typed_members(save, reference_queries.values())
    for index, site in selected:
        if index not in reference_queries:
            continue
        target = references[reference_queries[index]].reference
        if target is None:
            status[index] = "unresolved_receiver_reference"
            continue
        expression = site["key_expression"]
        queries[index] = MemberQuery(
            target.form,
            target.script,
            expression["declaring_script"],
            expression["member"],
            "GlobalVariable",
        )

    values = read_typed_members(save, queries.values())
    observations = []
    for index, site in selected:
        row = {
            "site_index": index,
            "kind": site["kind"],
            "method": site["method"],
            "value_source": "ess_global",
            "raw_value": None,
        }
        if index in status:
            row["status"] = status[index]
        else:
            query = queries[index]
            result = values[query]
            target = result.reference
            row["source_save_local_form"] = f"{query.form:08X}"
            if index in reference_queries:
                row["receiver_source_save_local_form"] = f"{reference_queries[index].form:08X}"
            if target is None or target.script.casefold() != "globalvariable":
                row["status"] = "unresolved_global_reference"
                if result.reason is not None:
                    row["detail"] = str(result.reason)
            else:
                row["global_save_local_form"] = f"{target.form:08X}"
                value = save.globals.get(target.form) if save.globals is not None else None
                if value is None:
                    row["status"] = "missing_saved_global"
                elif not math.isfinite(value):
                    row["status"] = "unsupported_global_float"
                elif not value.is_integer() or not -(2**31) <= value < 2**31:
                    row["saved_global_float"] = value
                    row["status"] = "unsupported_global_float"
                else:
                    code = int(value)
                    row["saved_global_float"] = value
                    row["raw_value"] = code
                    row["status"] = (
                        "valid_key_value"
                        if is_valid_code(code)
                        else "unbound_value"
                        if code in (-1, 0) and site["kind"] in ("keymap", "keymap_update")
                        else "non_key_value"
                        if code in (-1, 0)
                        else "unknown_value"
                    )
        observations.append(row)

    return {
        "saved_global_count": len(save.globals) if save.globals is not None else None,
        "observations": observations,
        "status_counts": dict(Counter(row["status"] for row in observations)),
    }


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--pex-report", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("saves", nargs="+", type=Path)
    args = parser.parse_args(argv)
    if len(args.saves) > _MAX_SAVES or any(path.suffix.casefold() != ".ess" for path in args.saves):
        raise ValueError("Expected a bounded list of ESS saves")
    if len({path.resolve() for path in args.saves}) != len(args.saves):
        raise ValueError("Duplicate selected ESS save")
    destination = args.output.resolve()
    if (
        args.output.exists()
        or args.output.is_symlink()
        or any(destination.is_relative_to(path.parent.resolve()) for path in args.saves)
    ):
        raise ValueError("Diagnostic output must be a new file outside the save directories")

    pex_digest = _digest(args.pex_report, MAX_REPORT_BYTES)
    pex_report = load_report(args.pex_report)
    selected = _global_sites(pex_report)
    if len(selected) * len(args.saves) > 65_536:
        raise ValueError("Combined global observation budget exceeded")
    saves = []
    budget = MAX_REPORT_BYTES
    for path in args.saves:
        before = _digest(path, LIMIT)
        result = analyze_global_values(pex_report, read_save(str(path), include_globals=True))
        if _digest(path, LIMIT) != before:
            raise ValueError("Save changed during global analysis")
        budget -= len(json.dumps(result, allow_nan=False))
        if budget < 0:
            raise ValueError("Global observation byte budget exceeded")
        saves.append({"ess_sha256": before, **result})
    if _digest(args.pex_report, MAX_REPORT_BYTES) != pex_digest:
        raise ValueError("PEX report changed during global analysis")

    result = {
        "schema": 1,
        "method": "Typed GlobalVariable key argument, exact saved static instance reference and saved GlobalData type 3 value; executed action and context remain provisional.",
        "pex_report_sha256": pex_digest,
        "selected_sites": len(selected),
        "saves": saves,
    }
    encoded = json.dumps(result, indent=2, allow_nan=False).encode("utf-8")
    if len(encoded) > MAX_REPORT_BYTES:
        raise ValueError("Global observation byte budget exceeded")
    with args.output.open("xb") as stream:
        stream.write(encoded)
    print(
        json.dumps(
            {
                "sites": len(selected),
                "saves": len(saves),
                "statuses": Counter(
                    row["status"] for save in saves for row in save["observations"]
                ),
            },
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
