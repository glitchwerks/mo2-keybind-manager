"""Measure typed calls in candidate loose PEX winners; emit only provisional evidence."""

from __future__ import annotations

import argparse
import json
from collections import Counter, defaultdict
from dataclasses import asdict, dataclass, replace
from pathlib import Path
from typing import TYPE_CHECKING

from keybind_manager.discovery import load_report
from keybind_manager.parsers.pex import (
    MAX_PEX_BYTES,
    Operand,
    PexError,
    PexFunction,
    PexObject,
    parse_pex,
)
from keybind_manager.parsers.pex_keymaps import (
    _INPUT_METHODS,
    _KEYMAP_METHODS,
    _REGISTRATION_METHODS,
    find_keymap_calls,
)
from tools.probe_key_registrations import _loose_directory, mod_providers, save_digest

if TYPE_CHECKING:
    from keybind_manager.parsers.bsa_scripts import BsaScriptIndex

MAX_SCRIPT_NAMES = 100_000
MAX_CANDIDATE_FILES = 10_000
MAX_ANCESTORS = 128
MAX_ANCESTOR_CACHE_ITEMS = 50_000
MAX_ANCESTOR_CACHE_BYTES = 16 * 1024 * 1024
MAX_SITES = 65_536
MAX_ARCHIVES = 1024
_GETTER_OPCODES = {"NOP", "ASSIGN", "CAST", "PROPGET", "CALLMETHOD", "RETURN"}
_INPUT_NAMES = set(_INPUT_METHODS) | set(_KEYMAP_METHODS) | set(_REGISTRATION_METHODS)
_INPUT_HANDLERS = {
    "onkeymapchange",
    "onkeymapchangest",
    "onkeydown",
    "onkeyup",
    "oncontroldown",
    "oncontrolup",
}


@dataclass(frozen=True)
class _ArchivedScript:
    index: BsaScriptIndex
    member: str


def _read_script(path: Path | _ArchivedScript):
    if isinstance(path, _ArchivedScript):
        from keybind_manager.parsers.bsa_scripts import BsaScriptError, read_bsa_script

        try:
            return parse_pex(read_bsa_script(path.index, path.member))
        except BsaScriptError as exc:
            raise PexError(str(exc)) from exc
    with path.open("rb") as file:
        return parse_pex(file.read(MAX_PEX_BYTES + 1))


def _index_loose(modlist: Path, mods: Path, candidates: set[str], game_data: Path | None = None):
    """Enumerate highest-first loose winners and candidate provider associations."""
    winners = {}
    candidate_files = defaultdict(set)
    missing_directories = 0
    roots = [("Overwrite", mods.parent / "overwrite")] if game_data is not None else []
    for line in modlist.read_text(encoding="utf-8-sig").splitlines():
        if not line.startswith("+"):
            continue
        mod = line[1:]
        part = Path(mod)
        if part.name != mod or part.drive or mod in {"", ".", ".."}:
            raise ValueError("Invalid active mod folder name")
        roots.append((mod, mods / mod))
    if game_data is not None:
        roots.append(("Game Data", game_data))
    for mod, root in roots:
        try:
            folder = _loose_directory(root, "Scripts")
            if folder is None:
                continue
            for path in folder.iterdir():
                if not path.is_file() or path.suffix.casefold() != ".pex":
                    continue
                name = path.name.casefold()
                winners.setdefault(name, (mod, path))
                if mod in candidates:
                    candidate_files[name].add(mod)
                if len(winners) > MAX_SCRIPT_NAMES or len(candidate_files) > MAX_CANDIDATE_FILES:
                    raise ValueError("Loose PEX inventory budget exceeded")
        except OSError:
            missing_directories += 1
    return winners, candidate_files, missing_directories


def _index_archives(
    archive_list,
    game_data,
    modlist,
    mods,
    candidates,
    winners,
    candidate_files,
    *,
    loose_complete=True,
):
    """Add unique archived PEX winners only when the declared archive inventory is complete.

    Loose files take precedence. A name present in multiple active archives is
    deliberately unresolved; an archive list alone need not establish their
    per-file priority. Archive names are resolved through MO2 loose priority.
    """
    from keybind_manager.parsers.bsa_scripts import BsaScriptError, index_bsa_scripts

    names = []
    for line in archive_list.read_text(encoding="utf-8-sig").splitlines():
        name = line.strip()
        if not name:
            continue
        if Path(name).name != name or Path(name).suffix.casefold() != ".bsa":
            raise ValueError("Invalid active BSA archive name")
        names.append(name.casefold())
    if len(names) > MAX_ARCHIVES or len(names) != len(set(names)):
        raise ValueError("Duplicate or excessive active archive list")
    providers = mod_providers(modlist, mods, set(names))
    archive_scripts = {}
    originals = defaultdict(set)
    ambiguous = set()
    errors = Counter()
    scanned = 0
    for name in names:
        overwrite = mods.parent / "overwrite" / name
        if overwrite.is_file():
            provider, path = "Overwrite", overwrite
        elif name in providers:
            provider = providers[name][0]
            path = mods / provider / name
        else:
            provider, path = "Game Data", game_data / name
        try:
            index = index_bsa_scripts(path)
        except (BsaScriptError, OSError) as exc:
            errors[str(exc) if isinstance(exc, BsaScriptError) else "archive read failed"] += 1
            continue
        scanned += 1
        for member in index.members:
            if provider in candidates:
                originals[member].add(provider)
            if member not in winners and member not in ambiguous:
                if member in archive_scripts:
                    del archive_scripts[member]
                    ambiguous.add(member)
                else:
                    archive_scripts[member] = (provider, _ArchivedScript(index, member))
            if len(archive_scripts) + len(ambiguous) + len(winners) > MAX_SCRIPT_NAMES:
                raise ValueError("Archived PEX inventory budget exceeded")
    complete = loose_complete and scanned == len(names)
    if complete:
        winners.update(archive_scripts)
    for member, owners in originals.items():
        if member in winners:
            candidate_files[member].update(owners)
    if len(candidate_files) > MAX_CANDIDATE_FILES:
        raise ValueError("Candidate PEX inventory budget exceeded")
    return {
        "declared_archives": len(names),
        "indexed_archives": scanned,
        "loose_inventory_complete": loose_complete,
        "complete": complete,
        "unique_archive_script_winners": len(archive_scripts) if complete else 0,
        "ambiguous_archive_script_names": len(ambiguous),
        "archive_candidate_script_names": len(originals),
        "unresolved_archive_candidate_script_names": sum(name not in winners for name in originals),
        "errors": dict(errors),
    }


def _receiver_classes(script, winners) -> set[str]:
    """Find declared types of non-self property receivers requiring metadata."""
    result = set()
    for obj in script.objects:
        fields = {field.name.casefold(): field.type.casefold() for field in obj.fields}
        for function in obj.functions:
            locals_ = {
                item.name.casefold(): item.type.casefold()
                for item in (*function.parameters, *function.locals)
            }
            for instruction in function.instructions:
                if instruction.opcode != "PROPGET":
                    continue
                receiver = instruction.operands[1]
                if receiver.kind != "identifier" or not isinstance(receiver.value, str):
                    continue
                name = receiver.value.casefold()
                type_ = locals_.get(name, fields.get(name, ""))
                if name != "self" and type_ + ".pex" in winners:
                    result.add(type_)
    return result


def _ancestors(script, winners, cache: dict[str, PexObject | None], errors: Counter):
    """Resolve identified loose ancestors and property receiver class metadata."""
    pending = sorted(_receiver_classes(script, winners)) + [obj.parent for obj in script.objects]
    seen = set()
    result = {}
    result_items = 0
    result_bytes = 0
    while pending and len(seen) < MAX_ANCESTORS:
        name = pending.pop().casefold()
        if not name or name in seen:
            continue
        seen.add(name)
        if name not in cache:
            provider = winners.get(name + ".pex")
            obj = None
            if provider is not None:
                try:
                    parent = _read_script(provider[1])
                    matches = [item for item in parent.objects if item.name.casefold() == name]
                    if len(matches) == 1:
                        metadata = matches[0]
                        # Compact eligible getter bodies are retained for the
                        # analyzer to prove. Discard other decoded code.
                        obj = replace(
                            metadata,
                            fields=tuple(
                                replace(field, default=Operand("none", None))
                                for field in metadata.fields
                            ),
                            states=(),
                            auto_state="",
                            functions=tuple(_compact_function(fn) for fn in metadata.functions),
                        )
                        if (
                            _metadata_items(obj) > MAX_ANCESTOR_CACHE_ITEMS
                            or _metadata_bytes(obj) > MAX_ANCESTOR_CACHE_BYTES
                        ):
                            errors["ancestor metadata budget exceeded"] += 1
                            obj = None
                except (OSError, PexError) as exc:
                    errors[str(exc) if isinstance(exc, PexError) else "ancestor read failed"] += 1
            # A failed or missing lookup can recur across many candidate scripts.
            cached_items = sum(_metadata_items(item) for item in cache.values())
            cached_bytes = sum(_metadata_bytes(item) for item in cache.values())
            if (
                len(cache) >= MAX_ANCESTORS * 4
                or cached_items + _metadata_items(obj) > MAX_ANCESTOR_CACHE_ITEMS
                or cached_bytes + _metadata_bytes(obj) > MAX_ANCESTOR_CACHE_BYTES
            ):
                cache.clear()
            cache[name] = obj
        obj = cache[name]
        if obj is not None:
            result_items += _metadata_items(obj)
            result_bytes += _metadata_bytes(obj)
            if result_items > MAX_ANCESTOR_CACHE_ITEMS or result_bytes > MAX_ANCESTOR_CACHE_BYTES:
                errors["ancestor metadata budget exceeded"] += 1
                break
            result[name] = obj
            pending.append(obj.parent)
    if pending:
        errors["ancestor lookup budget exceeded"] += 1
    return result


def _compact_function(fn: PexFunction) -> PexFunction:
    if (
        fn.accessor == "get"
        and not fn.parameters
        and not fn.flags & 3
        and 0 < len(fn.instructions) <= 16
        and len(fn.locals) <= 32
        and all(ins.opcode in _GETTER_OPCODES for ins in fn.instructions)
        and fn.instructions[-1].opcode == "RETURN"
    ):
        return fn
    return replace(fn, state="", return_type="", parameters=(), locals=(), instructions=())


def _metadata_items(obj: PexObject | None) -> int:
    if obj is None:
        return 1
    return (
        1
        + len(obj.fields)
        + len(obj.properties)
        + len(obj.functions)
        + len(obj.states)
        + sum(
            len(fn.locals)
            + len(fn.instructions)
            + sum(len(ins.operands) + len(ins.arguments) for ins in fn.instructions)
            for fn in obj.functions
        )
    )


def _metadata_bytes(obj: PexObject | None) -> int:
    """Conservatively charge names and object overhead, including repeated strings."""
    if obj is None:
        return 256
    chars = len(obj.name) + len(obj.parent)
    chars += sum(len(field.name) + len(field.type) for field in obj.fields)
    chars += sum(
        len(prop.name) + len(prop.type) + len(prop.auto_member or "") for prop in obj.properties
    )
    for fn in obj.functions:
        chars += len(fn.name) + len(fn.accessor or "") + len(fn.return_type) + len(fn.state)
        chars += sum(len(local.name) + len(local.type) for local in fn.locals)
        for ins in fn.instructions:
            chars += len(ins.opcode) + sum(
                len(op.kind) + (len(op.value) if isinstance(op.value, str) else 0)
                for op in (*ins.operands, *ins.arguments)
            )
    return 256 * _metadata_items(obj) + 4 * chars


def _raw_input_markers(script) -> tuple[Counter, Counter]:
    """Inventory exact opcode and function names before typed receiver validation."""
    calls, handlers = Counter(), Counter()
    for obj in script.objects:
        for fn in obj.functions:
            name = fn.name.casefold()
            if name in _INPUT_HANDLERS:
                handlers[name] += 1
            for ins in fn.instructions:
                if ins.opcode not in {"CALLMETHOD", "CALLPARENT", "CALLSTATIC"}:
                    continue
                method = ins.operands[1 if ins.opcode == "CALLSTATIC" else 0]
                if method.kind == "identifier" and isinstance(method.value, str):
                    name = method.value.casefold()
                    if name in _INPUT_NAMES:
                        calls[name] += 1
    return calls, handlers


def scan_loose_candidates(
    modlist: Path,
    mods: Path,
    candidates: set[str],
    form_matches: set[str] | None = None,
    *,
    archive_list: Path | None = None,
    game_data: Path | None = None,
) -> dict:
    """Inventory typed call sites and provenance for local review only.

    The active modlist approximates loose-file precedence. Associations to a
    candidate's original file and the winning provider are distinct; neither
    counts as a confirmed configured action.
    """
    if (archive_list is None) != (game_data is None):
        raise ValueError("An active archive list and game Data folder are required together")
    winners, candidate_files, failed_dirs = _index_loose(modlist, mods, candidates, game_data)
    archive_scope = None
    if archive_list is not None and game_data is not None:
        archive_scope = _index_archives(
            archive_list,
            game_data,
            modlist,
            mods,
            candidates,
            winners,
            candidate_files,
            loose_complete=failed_dirs == 0,
        )
    errors: Counter = Counter()
    ancestor_errors: Counter = Counter()
    parsed = 0
    parse_failures = 0
    analysis_failures = 0
    scripts_with_calls = 0
    overridden = 0
    ancestor_cache = {}
    sites = []
    counts: Counter = Counter()
    expressions: dict[str, Counter] = defaultdict(Counter)
    original_associations: dict[str, set[str]] = defaultdict(set)
    winning_candidates: dict[str, set[str]] = defaultdict(set)
    winning_members: set[str] = set()
    winning_reference_members: set[str] = set()
    winning_array_members: set[str] = set()
    candidate_details = {
        name: {
            "associated_scripts": 0,
            "own_winning_scripts": 0,
            "overridden_scripts": 0,
            "archive_winning_scripts": 0,
            "parsed_associated_scripts": 0,
            "parse_errors": Counter(),
            "analysis_errors": Counter(),
            "associated_raw_input_calls": Counter(),
            "associated_input_handler_names": Counter(),
            "winning_calls_by_kind": Counter(),
            "associated_calls_by_kind": Counter(),
            "winning_unresolved_expressions": Counter(),
        }
        for name in sorted(candidates, key=str.casefold)
    }
    for name, owners in sorted(candidate_files.items()):
        provider, path = winners[name]
        overridden += provider not in owners
        for owner in owners:
            detail = candidate_details[owner]
            detail["associated_scripts"] += 1
            detail["own_winning_scripts" if owner == provider else "overridden_scripts"] += 1
            if isinstance(path, _ArchivedScript):
                detail["archive_winning_scripts"] += 1
        try:
            script = _read_script(path)
        except (OSError, PexError) as exc:
            parse_failures += 1
            reason = str(exc) if isinstance(exc, PexError) else "script read failed"
            errors[reason] += 1
            for owner in owners:
                candidate_details[owner]["parse_errors"][reason] += 1
            continue
        parsed += 1
        raw_calls, handler_names = _raw_input_markers(script)
        for owner in owners:
            detail = candidate_details[owner]
            detail["parsed_associated_scripts"] += 1
            detail["associated_raw_input_calls"].update(raw_calls)
            detail["associated_input_handler_names"].update(handler_names)
        ancestors = _ancestors(script, winners, ancestor_cache, ancestor_errors)
        try:
            found = find_keymap_calls(script, ancestors=ancestors)
        except PexError as exc:
            analysis_failures += 1
            errors[str(exc)] += 1
            for owner in owners:
                candidate_details[owner]["analysis_errors"][str(exc)] += 1
            continue
        scripts_with_calls += bool(found)
        for item in found:
            if len(sites) >= MAX_SITES:
                raise ValueError("Typed PEX site inventory budget exceeded")
            counts[item.kind] += 1
            expressions[item.kind][item.key_expression.kind] += 1
            original_associations[item.kind].update(owners)
            for owner in owners:
                candidate_details[owner]["associated_calls_by_kind"][item.kind] += 1
            if provider in candidates:
                winning_candidates[item.kind].add(provider)
                detail = candidate_details[provider]
                detail["winning_calls_by_kind"][item.kind] += 1
                if item.key_expression.kind == "unknown":
                    reason = item.key_expression.reason or "unknown expression"
                    detail["winning_unresolved_expressions"][reason] += 1
                if item.kind == "keymap" and item.key_expression.kind in {
                    "member",
                    "reference_member",
                    "array_member",
                }:
                    winning_members.add(provider)
                if item.kind == "keymap" and item.key_expression.kind == "reference_member":
                    winning_reference_members.add(provider)
                if item.kind == "keymap" and item.key_expression.kind == "array_member":
                    winning_array_members.add(provider)
            receiver_script = item.key_expression.receiver_script
            receiver_provider = (
                winners.get(receiver_script.casefold() + ".pex") if receiver_script else None
            )
            declaring_script = item.key_expression.declaring_script
            declaring_provider = (
                winners.get(declaring_script.casefold() + ".pex") if declaring_script else None
            )
            sites.append(
                {
                    "filename": name,
                    "winning_provider": provider,
                    "archive_file": path.index.path.name
                    if isinstance(path, _ArchivedScript)
                    else None,
                    "original_candidates": sorted(owners, key=str.casefold),
                    "script": item.script,
                    "function": item.function,
                    "state": item.state,
                    "instruction_offset": item.offset,
                    "kind": item.kind,
                    "callee_class": item.callee_class,
                    "method": item.method,
                    "label": item.label,
                    "state_token": item.state_token,
                    "key_expression": asdict(item.key_expression),
                    "receiver_winning_provider": receiver_provider[0]
                    if receiver_provider
                    else None,
                    "receiver_archive_file": (
                        receiver_provider[1].index.path.name
                        if receiver_provider and isinstance(receiver_provider[1], _ArchivedScript)
                        else None
                    ),
                    "declaring_winning_provider": declaring_provider[0]
                    if declaring_provider
                    else None,
                    "declaring_archive_file": (
                        declaring_provider[1].index.path.name
                        if declaring_provider and isinstance(declaring_provider[1], _ArchivedScript)
                        else None
                    ),
                }
            )
    summary = {
        "candidate_count": len(candidates),
        "candidate_scripts": len(candidate_files),
        "winning_provider_outside_candidate_origins": overridden,
        "loose_directory_read_failures": failed_dirs,
        "parsed_scripts": parsed,
        "parse_failures": parse_failures,
        "analysis_failures": analysis_failures,
        "scripts_with_calls": scripts_with_calls,
        "calls_by_kind": dict(counts),
        "call_expressions_by_kind": dict(expressions),
        "original_candidate_associations_by_kind": {
            kind: len(mods) for kind, mods in original_associations.items()
        },
        "winning_candidate_mods_by_kind": {
            kind: len(mods) for kind, mods in winning_candidates.items()
        },
        "winning_candidate_mods_with_keymap_member_locator": len(winning_members),
        "winning_candidate_mods_with_reference_member_locator": len(winning_reference_members),
        "winning_candidate_mods_with_array_member_locator": len(winning_array_members),
        "errors": dict(errors),
        "ancestor_errors": dict(ancestor_errors),
    }
    if form_matches is not None:
        summary["winning_keymap_candidate_mods_without_form_hint"] = len(
            winning_candidates.get("keymap", set()) - form_matches
        )
        summary["winning_member_locator_mods_without_form_hint"] = len(
            winning_members - form_matches
        )
    if archive_scope is not None:
        summary["archive_scope"] = archive_scope
    return {
        "schema": 1,
        "method": (
            "Provisional typed PEX call-site evidence; enabled mod directories in modlist order "
            "approximate loose-file precedence. "
            + (
                "Overwrite and game Data are included; archive-only names require a complete "
                "declared archive inventory and a unique occurrence. "
                if archive_scope is not None
                else "Overwrite, unmanaged/game files and archives are excluded. "
            )
            + "Action identity and actual save values remain unverified."
        ),
        "summary": summary,
        "sites": sites,
        "candidate_details": candidate_details,
    }


def _names(data: dict, field: str) -> set[str]:
    values = data.get(field)
    if not isinstance(values, list) or any(not isinstance(value, str) for value in values):
        raise ValueError("Invalid diagnostic name list")
    return set(values)


def _output_path(output: Path, mods: Path) -> Path:
    """Require a new file outside the resolved active mod tree.

    Existing destinations can be aliases/hardlinks to inputs. Exclusive creation
    also prevents truncation if the destination appears after this check.
    """
    if output.exists() or output.is_symlink():
        raise ValueError("Diagnostic output must be a new file")
    resolved = output.resolve()
    if resolved.is_relative_to(mods.resolve()):
        raise ValueError("Diagnostic output must be outside the active mods tree")
    return resolved


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--modlist", type=Path, required=True)
    parser.add_argument("--mods", type=Path, required=True)
    parser.add_argument("--inventory", type=Path, required=True)
    parser.add_argument("--registrations-report", type=Path)
    parser.add_argument("--archives-file", type=Path, help="Profile archive inventory")
    parser.add_argument(
        "--game-data", type=Path, help="Actual game Data folder for archive and loose fallbacks"
    )
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args(argv)
    try:
        output = _output_path(args.output, args.mods)
        sources = {"modlist": args.modlist, "inventory": args.inventory}
        if args.archives_file:
            sources["archive_list"] = args.archives_file
        if args.registrations_report:
            sources["registrations_report"] = args.registrations_report
        fingerprints = {name: save_digest(path) for name, path in sources.items()}
        inventory = _names(load_report(args.inventory), "plain_skyui_mcm_candidate_mods")
        matches = (
            _names(load_report(args.registrations_report), "candidate_matches")
            if args.registrations_report
            else None
        )
        report = scan_loose_candidates(
            args.modlist,
            args.mods,
            inventory,
            matches,
            archive_list=args.archives_file,
            game_data=args.game_data,
        )
        if any(save_digest(path) != fingerprints[name] for name, path in sources.items()):
            raise ValueError("PEX scan input inventory changed during analysis")
        report["source_fingerprints"] = fingerprints
        with output.open("x", encoding="utf-8") as stream:
            json.dump(report, stream, ensure_ascii=True, indent=2)
            stream.write("\n")
        print(json.dumps(report["summary"], indent=2))
    except (ValueError, OSError) as exc:
        parser.error(
            str(exc) if isinstance(exc, ValueError) else "Unable to read or write diagnostic files"
        )


if __name__ == "__main__":
    main()
