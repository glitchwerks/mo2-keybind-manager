"""Correlate typed JsonUtil MCM call sites, saved paths and winning loose JSON files."""

from __future__ import annotations

import argparse
import json
from collections import Counter, defaultdict
from dataclasses import asdict
from hashlib import sha256
from pathlib import Path

from keybind_manager.discovery import MAX_REPORT_BYTES, load_report
from keybind_manager.keycodes import is_valid_code
from keybind_manager.parsers.ess import LIMIT, read_save
from keybind_manager.parsers.jsonutil_keymaps import (
    MAX_JSON_BYTES,
    find_jsonutil_keymaps,
    jsonutil_data_path,
    read_jsonutil_integers,
)
from keybind_manager.parsers.pex import MAX_PEX_BYTES, PexError
from keybind_manager.parsers.save_keys import MemberQuery, read_typed_members, script_static_forms
from tools.probe_key_registrations import _loose_directory
from tools.probe_pex_calls import (
    MAX_SCRIPT_NAMES,
    MAX_SITES,
    _ancestors,
    _index_loose,
    _names,
    _read_script,
)
from tools.probe_pex_saved_values import _MAX_SAVES, _digest


def _layers(modlist: Path, mods: Path, overwrite: Path, game: Path):
    yield "Overwrite", overwrite
    for line in modlist.read_text(encoding="utf-8-sig").splitlines():
        if line.startswith("+"):
            name = line[1:]
            if not name or name in {".", ".."} or Path(name).name != name or Path(name).drive:
                raise ValueError("Invalid active mod folder name")
            yield name, mods / name
    yield "Game", game


def _winner(layers, vpath: str):
    """Find a loose Data file without following a path outside its layer."""
    for name, base in layers:
        parts = vpath.split("/")
        path = base.joinpath(*parts)
        if not path.is_file():
            # Match MO2's Windows naming when inspecting a copied tree on
            # a case-sensitive filesystem as well.
            folder = base
            for part in parts[:-1]:
                folder = _loose_directory(folder, part) if folder else None
            if not folder or not folder.is_dir():
                continue
            matches = [
                p
                for p in folder.iterdir()
                if p.name.casefold() == parts[-1].casefold() and p.is_file()
            ]
            if len(matches) > 1:
                raise ValueError("Ambiguous case-insensitive JsonUtil source")
            if not matches:
                continue
            path = matches[0]
        if path.is_file():
            resolved = path.resolve()
            if not resolved.is_relative_to(base.resolve()):
                raise ValueError("JsonUtil source resolves outside its layer")
            return name, resolved
    return None


def _scan_sites(modlist: Path, mods: Path, overwrite: Path, inventory: dict):
    candidates = _names(inventory, "plain_skyui_mcm_candidate_mods")
    winners, candidate_files, missing_dirs = _index_loose(modlist, mods, candidates)
    # The PEX inventory is loose-only. Explicitly account for Overwrite winners.
    overlay = overwrite / "Scripts"
    if overlay.is_dir():
        for path in overlay.iterdir():
            if path.is_file() and path.suffix.casefold() == ".pex":
                winners[path.name.casefold()] = ("Overwrite", path)
                if len(winners) > MAX_SCRIPT_NAMES:
                    raise ValueError("Loose PEX inventory budget exceeded")
    declaration = winners.get("jsonutil.pex")
    if declaration is None:
        raise ValueError("No winning loose JsonUtil declaration")
    api_digest = _digest(declaration[1], MAX_PEX_BYTES)
    api = _read_script(declaration[1])
    matches = [obj for obj in api.objects if obj.name.casefold() == "jsonutil"]
    if len(matches) != 1:
        raise ValueError("Ambiguous JsonUtil declaration")
    ancestor_cache = {}
    errors = Counter()
    sites = []
    for filename in sorted(candidate_files):
        provider, path = winners[filename]
        try:
            script = _read_script(path)
            ancestors = _ancestors(script, winners, ancestor_cache, errors)
            found = find_jsonutil_keymaps(script, matches[0], ancestors=ancestors)
            if found:
                if len(sites) + len(found) > MAX_SITES:
                    raise ValueError("JsonUtil site inventory budget exceeded")
                digest = _digest(path, MAX_PEX_BYTES)
                if _read_script(path) != script or _digest(path, MAX_PEX_BYTES) != digest:
                    raise ValueError("Winning PEX changed during analysis")
                sites.extend((provider, digest, site) for site in found)
        except (OSError, PexError):
            errors["unreadable or unsupported PEX"] += 1
    if _digest(declaration[1], MAX_PEX_BYTES) != api_digest:
        raise ValueError("Winning JsonUtil declaration changed during analysis")
    return sites, {
        "api_provider": declaration[0],
        "api_sha256": api_digest,
        "missing_mod_directories": missing_dirs,
        "scan_errors": dict(errors),
    }


def observe(sites, save, layers, report_budget=MAX_REPORT_BYTES):
    forms = script_static_forms(save, {s.script for _, _, s in sites if s.member})
    queries = {}
    for index, (_, _, site) in enumerate(sites):
        if site.member is not None and len(forms[site.script]) == 1:
            queries[index] = MemberQuery(
                forms[site.script][0], site.script, site.script, site.member, "String"
            )
    values = read_typed_members(save, queries.values())
    requested = defaultdict(set)
    resolved_paths = {}
    invalid_paths = set()
    for index, (_, _, site) in enumerate(sites):
        filename = values[queries[index]].value if index in queries else site.filename
        if not isinstance(filename, str):
            continue
        try:
            vpath = jsonutil_data_path(filename)
        except ValueError:
            invalid_paths.add(index)
            continue
        resolved_paths[index] = vpath
        requested[vpath].add(site.key)
    files = {}
    bad_files = set()
    observations = []
    for index, (provider, digest, site) in enumerate(sites):
        row = {"provider": provider, "pex_sha256": digest, **asdict(site), "value": None}
        if index in invalid_paths:
            row["status"] = "unreadable_or_invalid_json"
        elif index not in resolved_paths:
            row["status"] = "unresolved_saved_path"
        else:
            try:
                vpath = resolved_paths[index]
                if vpath in bad_files:
                    raise ValueError("JsonUtil source already rejected")
                if vpath not in files:
                    selected = _winner(layers, vpath)
                    if selected is None:
                        files[vpath] = None
                    else:
                        origin, path = selected
                        before = _digest(path, MAX_JSON_BYTES)
                        with path.open("rb") as stream:
                            data = stream.read(MAX_JSON_BYTES + 1)
                        if (
                            sha256(data).hexdigest() != before
                            or _digest(path, MAX_JSON_BYTES) != before
                        ):
                            raise ValueError("JsonUtil source changed during analysis")
                        files[vpath] = (
                            origin,
                            before,
                            read_jsonutil_integers(data, requested[vpath]),
                        )
                source = files[vpath]
                row["data_path"] = vpath
                if source is None:
                    row["status"] = "missing_json_file"
                else:
                    row["json_provider"], row["json_sha256"], integers = source
                    value = integers[site.key]
                    row["value"] = value
                    row["status"] = (
                        "missing_or_untyped_int"
                        if value is None
                        else "valid_key_value"
                        if is_valid_code(value)
                        else "unbound_value"
                        if value in (-1, 0)
                        else "unknown_value"
                    )
            except (OSError, ValueError, RecursionError):
                bad_files.add(resolved_paths[index])
                row["status"] = "unreadable_or_invalid_json"
        report_budget -= len(json.dumps(row)) + 32
        if report_budget < 0:
            raise ValueError("JsonUtil report byte budget exceeded")
        observations.append(row)
    return observations


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("modlist", "mods", "overwrite", "game", "inventory", "output"):
        parser.add_argument(f"--{name}", type=Path, required=True)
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
        or any(
            destination.is_relative_to(path.resolve())
            for path in (
                args.mods,
                args.overwrite,
                args.game,
                args.modlist.parent,
                *(save.parent for save in args.saves),
            )
        )
    ):
        raise ValueError("Diagnostic output must be a new file outside source directories")
    inventory = load_report(args.inventory)
    modlist_digest = _digest(args.modlist, MAX_JSON_BYTES)
    layers = list(_layers(args.modlist, args.mods, args.overwrite, args.game))
    sites, metadata = _scan_sites(args.modlist, args.mods, args.overwrite, inventory)
    if len(sites) * len(args.saves) > MAX_SITES:
        raise ValueError("Combined JsonUtil site budget exceeded")
    saves = []
    report_budget = MAX_REPORT_BYTES
    for path in args.saves:
        digest = _digest(path, LIMIT)
        observations = observe(sites, read_save(str(path)), layers, report_budget)
        report_budget -= len(json.dumps(observations))
        if _digest(path, LIMIT) != digest:
            raise ValueError("Save changed during JsonUtil analysis")
        saves.append({"ess_sha256": digest, "observations": observations})
    if _digest(args.modlist, MAX_JSON_BYTES) != modlist_digest:
        raise ValueError("Modlist changed during JsonUtil analysis")
    report = {
        "schema": 1,
        "method": "Typed adjacent native JsonUtil call, selected ESS String member or literal, loose Data file winner; archives and executed page state unverified.",
        "modlist_sha256": modlist_digest,
        **metadata,
        "sites": len(sites),
        "saves": saves,
    }
    encoded = json.dumps(report, indent=2).encode("utf-8")
    if len(encoded) > MAX_REPORT_BYTES:
        raise ValueError("JsonUtil report byte budget exceeded")
    with args.output.open("xb") as stream:
        stream.write(encoded)
    print(
        json.dumps(
            {
                "sites": len(sites),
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
