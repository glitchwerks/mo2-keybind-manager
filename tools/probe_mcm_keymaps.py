"""Prepare an opt-in MCM capture and inspect its private runtime evidence."""

from __future__ import annotations

import argparse
import json
import re
import secrets
from collections import Counter
from pathlib import Path
from typing import Any

from keybind_manager.keycodes import is_valid_code
from tools.probe_key_registrations import (
    MAX_RUNTIME_REPORT_BYTES,
    mod_providers,
    save_digest,
)

REQUEST_MAGIC = "KBMMCM1"
MAX_REQUEST_BYTES = 4096
MAX_SAVE_NAME_BYTES = 512
MENU_STATUSES = {"complete", "partial", "timeout", "error", "skipped"}
PAGE_STATUSES = MENU_STATUSES - {"partial"}


def _distinct_output(output: Path, *inputs: Path) -> None:
    """Avoid overwriting input evidence, including the selected co-save."""
    for path in inputs:
        if output.resolve() == path.resolve() or (
            output.exists() and path.exists() and output.samefile(path)
        ):
            raise ValueError("Output must be distinct from all input files")


def _read_limited(path: Path, limit: int) -> bytes:
    """Read only the allowed amount of data, including if a file grows."""
    with path.open("rb") as stream:
        data = stream.read(limit + 1)
    if len(data) > limit:
        raise ValueError("Input exceeds its supported size")
    return data


def _save_name(cosave: Path) -> str:
    """Require a co-save stem that can be represented in a line request."""
    if (
        cosave.suffix.casefold() != ".skse"
        or not cosave.stem
        or any(ord(char) < 32 or ord(char) == 127 for char in cosave.stem)
        or len(cosave.stem.encode("utf-8")) > MAX_SAVE_NAME_BYTES
    ):
        raise ValueError("Expected a valid SKSE co-save name")
    return cosave.stem


def create_request(cosave: Path, output: Path) -> None:
    """Write the native capture protocol with a new correlation token."""
    _distinct_output(output, cosave)
    name = _save_name(cosave)
    request = f"{REQUEST_MAGIC}\n{secrets.token_hex(16)}\n{save_digest(cosave)}\n{name}\n"
    if len(request.encode("utf-8")) > MAX_REQUEST_BYTES:
        raise ValueError("Capture request exceeds its supported size")
    output.write_bytes(request.encode("utf-8"))


def _read_request(cosave: Path, request: Path) -> dict:
    """Verify request metadata against the selected, current co-save."""
    lines = _read_limited(request, MAX_REQUEST_BYTES).decode("utf-8").splitlines()
    if (
        len(lines) != 4
        or lines[0] != REQUEST_MAGIC
        or re.fullmatch(r"[0-9a-f]{32}", lines[1]) is None
        or re.fullmatch(r"[0-9a-f]{64}", lines[2]) is None
        or lines[3] != _save_name(cosave)
        or lines[2] != save_digest(cosave)
    ):
        raise ValueError("Preserved capture request does not match the co-save")
    return {
        "request_id": lines[1],
        "requested_cosave_sha256": lines[2],
        "save_name": lines[3],
    }


def _unique_object(pairs: list[tuple[str, Any]]) -> dict:
    """Reject duplicate JSON fields before any value can be overwritten."""
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("Duplicate JSON field")
        result[key] = value
    return result


def _load_json(path: Path) -> Any:
    """Load bounded JSON while rejecting ambiguous object fields."""
    try:
        return json.loads(
            _read_limited(path, MAX_RUNTIME_REPORT_BYTES), object_pairs_hook=_unique_object
        )
    except (UnicodeError, RecursionError, json.JSONDecodeError) as exc:
        raise ValueError("Invalid JSON evidence") from exc


def _object(value: Any, required: set[str]) -> dict:
    """Require an object with every field of its schema."""
    if not isinstance(value, dict) or not required <= value.keys():
        raise ValueError("Missing or invalid capture fields")
    return value


def _string(value: Any, *, nullable: bool = False, nonempty: bool = False) -> None:
    """Validate a capture string and its nullability."""
    if nullable and value is None:
        return
    if not isinstance(value, str) or (nonempty and not value.strip()):
        raise ValueError("Invalid capture string")


def _integer(value: Any, lower: int, upper: int) -> None:
    """Require an integer within the native field's range, excluding bool."""
    if type(value) is not int or not lower <= value <= upper:
        raise ValueError("Invalid capture integer")


def _rows(value: Any, limit: int) -> list:
    """Validate and bound a native array."""
    if not isinstance(value, list) or len(value) > limit:
        raise ValueError("Invalid capture array")
    return value


def _add_unique(seen: set, identity: Any) -> None:
    """Reject a repeated menu, page, or option identifier."""
    if identity in seen:
        raise ValueError("Duplicate capture identity")
    seen.add(identity)


def _status(row: dict, allowed: set[str]) -> None:
    """Validate the result and accompanying diagnostic detail."""
    value = row["status"]
    if not isinstance(value, str) or value not in allowed:
        raise ValueError("Invalid capture status")
    _string(row["detail"], nullable=True)


def _option(value: Any, seen: set) -> dict:
    """Validate an option and classify its raw configured key value."""
    row = _object(value, {"index", "state", "label", "key_code", "flags"})
    _integer(row["index"], 0, 0x7FFFFFFF)
    _add_unique(seen, row["index"])
    _string(row["state"], nullable=True)
    _string(row["label"])
    _integer(row["flags"], 0, 0x7FFFFFFF)
    code = row["key_code"]
    if code is None:
        status = "unknown"
    else:
        _integer(code, -0x80000000, 0x7FFFFFFF)
        if code in {-1, 0}:
            status = "unbound"
        else:
            status = "valid" if is_valid_code(code) else "invalid"
    return {
        **row,
        "key_status": status,
        "disabled": bool(row["flags"] & 1),
        "hidden": bool(row["flags"] & 2),
        "confirmed_action": False,
    }


def _page(value: Any, seen: set) -> dict:
    """Validate one captured page and preserve its captured options."""
    row = _object(value, {"index", "name", "status", "detail", "options"})
    _integer(row["index"], -1, 0x7FFFFFFF)
    _add_unique(seen, row["index"])
    _string(row["name"])
    _status(row, PAGE_STATUSES)
    options_seen: set[int] = set()
    return {
        **row,
        "options": [_option(option, options_seen) for option in _rows(row["options"], 4096)],
    }


def _menu(value: Any, seen: set, slots: set[int]) -> dict:
    """Validate a menu and its page-level completeness and identity."""
    row = _object(
        value,
        {"registry_index", "menu_name", "script", "plugin", "form_id", "status", "detail", "pages"},
    )
    _integer(row["registry_index"], 0, 0x7FFFFFFF)
    _add_unique(slots, row["registry_index"])
    registration_id = row.get("registration_id")
    if registration_id is not None:
        _integer(registration_id, -0x80000000, 0x7FFFFFFF)
    _string(row["menu_name"])
    _string(row["script"])
    _string(row["plugin"], nullable=True, nonempty=True)
    form_id = row["form_id"]
    if form_id is not None and (
        not isinstance(form_id, str) or re.fullmatch(r"[0-9a-fA-F]{8}", form_id) is None
    ):
        raise ValueError("Invalid runtime form ID")
    _status(row, MENU_STATUSES)
    if row["script"].strip():
        identity = (
            row["script"].casefold(),
            form_id.casefold() if form_id is not None else None,
            row["menu_name"].casefold() if form_id is None else None,
        )
        if not (
            identity in seen and row["status"] == "error" and row["detail"] and row["pages"] == []
        ):
            _add_unique(seen, identity)
    elif row["status"] != "error" or form_id is not None or row["plugin"] is not None:
        raise ValueError("Unresolved registry entry must report an error")
    pages_seen: set[int] = set()
    pages = [_page(page, pages_seen) for page in _rows(row["pages"], 4096)]
    if row["status"] == "complete" and (
        -1 not in pages_seen or any(page["status"] != "complete" for page in pages)
    ):
        raise ValueError("Complete menu contains an incomplete page")
    if not row["script"].strip() and pages:
        raise ValueError("Unresolved registry entry cannot contain captured pages")
    return {**row, "pages": pages}


def _options(menu: dict) -> list[dict]:
    """Collect the diagnostic keymap controls across one menu's pages."""
    return [option for page in menu["pages"] for option in page["options"]]


def _provider_overlap(menus: list[dict], modlist: Path, mods: Path, inventory: Path) -> dict:
    """Attribute exact loose files and compare original providers to inventory candidates."""
    data = _object(_load_json(inventory), {"plain_skyui_mcm_candidate_mods"})
    candidates = _rows(data["plain_skyui_mcm_candidate_mods"], 100000)
    for name in candidates:
        _string(name, nonempty=True)
    candidate_names = {name.casefold(): name for name in candidates}
    if len(candidate_names) != len(candidates):
        raise ValueError("Duplicate inventory candidate")
    plugins = mod_providers(
        modlist, mods, {menu["plugin"].casefold() for menu in menus if menu["plugin"]}
    )
    scripts = mod_providers(
        modlist,
        mods,
        {f"{menu['script']}.pex".casefold() for menu in menus if menu["script"].strip()},
        directory="Scripts",
    )
    menu_matches = set()
    key_matches = set()
    for menu in menus:
        plugin = menu["plugin"] or ""
        plugin_origins = plugins.get(plugin.casefold(), [])
        script_origins = scripts.get(f"{menu['script']}.pex".casefold(), [])
        menu["loose_plugin_providers"] = plugin_origins
        menu["loose_script_providers"] = script_origins
        matches = {
            candidate_names[origins[-1].casefold()]
            for origins in (plugin_origins, script_origins)
            if origins and origins[-1].casefold() in candidate_names
        }
        menu_matches.update(matches)
        if any(option["key_status"] == "valid" for option in _options(menu)):
            key_matches.update(matches)
    return {
        "candidate_count": len(candidates),
        "menu_provider_matches": sorted(menu_matches, key=str.casefold),
        "valid_key_provider_matches": sorted(key_matches, key=str.casefold),
    }


def analyze_report(
    cosave: Path,
    request: Path,
    runtime: Path,
    *,
    modlist: Path | None = None,
    mods: Path | None = None,
    inventory: Path | None = None,
) -> dict:
    """Inspect matching runtime evidence, preserving incomplete observations."""
    metadata = _read_request(cosave, request)
    data = _object(
        _load_json(runtime),
        {"schema", *metadata, "runtime_version", "complete", "error", "menus"},
    )
    if (
        type(data["schema"]) is not int
        or data["schema"] != 1
        or any(data[key] != value for key, value in metadata.items())
        or data["runtime_version"] != "1.5.97"
        or type(data["complete"]) is not bool
    ):
        raise ValueError("Runtime evidence does not match the capture request")
    _string(data["error"], nullable=True)
    source = data.get("roster_source")
    _string(source, nullable=True)
    _string(data.get("roster_detail"), nullable=True)
    if source not in {None, "unknown", "manager_arrays", "registered_instances"}:
        raise ValueError("Invalid MCM roster source")
    # Reports from the initial probe did not have roster metadata. A new
    # report claiming completeness requires the authoritative manager roster.
    if "roster_source" in data and data["complete"] and source != "manager_arrays":
        raise ValueError("Only the manager roster supports a complete capture")
    menus_seen: set[tuple] = set()
    registry_slots: set[int] = set()
    menus = [_menu(menu, menus_seen, registry_slots) for menu in _rows(data["menus"], 4096)]
    if "roster_source" in data and source in {None, "unknown"} and menus:
        raise ValueError("Capture with an unknown roster source contains menus")
    if data["complete"] and (
        data["error"] is not None or any(menu["status"] != "complete" for menu in menus)
    ):
        raise ValueError("Complete capture contains incomplete menu evidence")
    options = [option for menu in menus for option in _options(menu)]
    counts = Counter(option["key_status"] for option in options)
    summary = {
        "menu_count": len(menus),
        "unique_menu_identities": len(menus_seen),
        "unique_scripts": len(
            {menu["script"].casefold() for menu in menus if menu["script"].strip()}
        ),
        "unresolved_menus": sum(not menu["script"].strip() for menu in menus),
        "pages": sum(len(menu["pages"]) for menu in menus),
        "keymap_options": len(options),
        "valid_keys": counts["valid"],
        "unbound_keys": counts["unbound"],
        "invalid_keys": counts["invalid"],
        "unknown_keys": counts["unknown"],
        "visible_enabled_valid_keys": sum(
            option["key_status"] == "valid" and not option["hidden"] and not option["disabled"]
            for option in options
        ),
        "complete_menus": sum(menu["status"] == "complete" for menu in menus),
        "complete_pages": sum(
            page["status"] == "complete" for menu in menus for page in menu["pages"]
        ),
    }
    result = {**data, "menus": menus, "summary": summary}
    if modlist is not None and mods is not None and inventory is not None:
        overlap = _provider_overlap(menus, modlist, mods, inventory)
        result["candidate_overlap"] = overlap
        summary.update(
            {
                "candidate_count": overlap["candidate_count"],
                "candidate_menu_provider_matches": len(overlap["menu_provider_matches"]),
                "candidate_valid_key_provider_matches": len(overlap["valid_key_provider_matches"]),
            }
        )
    elif any(path is not None for path in (modlist, mods, inventory)):
        raise ValueError("Modlist, mods and inventory must be supplied together")
    return result


def main(argv: list[str] | None = None) -> None:
    """Run the opt-in request or local-only report command."""
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    request_parser = commands.add_parser("request")
    report_parser = commands.add_parser("report")
    for command in (request_parser, report_parser):
        command.add_argument("cosave", type=Path)
        command.add_argument("--output", type=Path, required=True)
    for flag in ("--request", "--runtime-json"):
        report_parser.add_argument(flag, type=Path, required=True)
    for flag in ("--modlist", "--mods", "--inventory"):
        report_parser.add_argument(flag, type=Path)
    args = parser.parse_args(argv)
    try:
        if args.command == "request":
            create_request(args.cosave, args.output)
            print("MCM capture request created.")
            return
        inputs = [args.cosave, args.request, args.runtime_json]
        inputs.extend(
            path for path in (args.modlist, args.mods, args.inventory) if path is not None
        )
        _distinct_output(args.output, *inputs)
        result = analyze_report(
            args.cosave,
            args.request,
            args.runtime_json,
            modlist=args.modlist,
            mods=args.mods,
            inventory=args.inventory,
        )
        args.output.write_text(
            json.dumps(result, ensure_ascii=True, indent=2) + "\n", encoding="utf-8"
        )
        print(json.dumps({"complete": result["complete"], **result["summary"]}, indent=2))
    except OSError:
        parser.error("Unable to read or write diagnostic files")
    except UnicodeError:
        parser.error("Invalid diagnostic text encoding")
    except ValueError as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
