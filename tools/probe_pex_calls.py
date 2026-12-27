"""Measure typed calls in candidate loose PEX winners; emit only provisional evidence."""

from __future__ import annotations

import argparse
import json
from collections import Counter, defaultdict
from dataclasses import asdict, replace
from pathlib import Path

from keybind_manager.discovery import load_report
from keybind_manager.parsers.pex import MAX_PEX_BYTES, Operand, PexError, PexObject, parse_pex
from keybind_manager.parsers.pex_keymaps import find_keymap_calls
from tools.probe_key_registrations import _loose_directory

MAX_SCRIPT_NAMES = 100_000
MAX_CANDIDATE_FILES = 10_000
MAX_ANCESTORS = 128
MAX_ANCESTOR_CACHE_ITEMS = 50_000
MAX_ANCESTOR_CACHE_BYTES = 16 * 1024 * 1024
MAX_SITES = 65_536


def _read_script(path: Path):
    with path.open("rb") as file:
        return parse_pex(file.read(MAX_PEX_BYTES + 1))


def _index_loose(modlist: Path, mods: Path, candidates: set[str]):
    """Enumerate highest-first loose winners and candidate provider associations."""
    winners = {}
    candidate_files = defaultdict(set)
    missing_directories = 0
    for line in modlist.read_text(encoding="utf-8-sig").splitlines():
        if not line.startswith("+"):
            continue
        mod = line[1:]
        part = Path(mod)
        if part.name != mod or part.drive or mod in {"", ".", ".."}:
            raise ValueError("Invalid active mod folder name")
        try:
            folder = _loose_directory(mods / mod, "Scripts")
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
                        # Only names/declared members/ancestry are used by the
                        # analyzer. Discard decoded code and local tables.
                        obj = replace(
                            metadata,
                            fields=tuple(
                                replace(field, default=Operand("none", None))
                                for field in metadata.fields
                            ),
                            states=(),
                            auto_state="",
                            functions=tuple(
                                replace(
                                    fn,
                                    state="",
                                    return_type="",
                                    parameters=(),
                                    locals=(),
                                    instructions=(),
                                )
                                for fn in metadata.functions
                            ),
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


def _metadata_items(obj: PexObject | None) -> int:
    if obj is None:
        return 1
    return 1 + len(obj.fields) + len(obj.properties) + len(obj.functions) + len(obj.states)


def _metadata_bytes(obj: PexObject | None) -> int:
    """Conservatively charge names and object overhead, including repeated strings."""
    if obj is None:
        return 256
    chars = len(obj.name) + len(obj.parent)
    chars += sum(len(field.name) + len(field.type) for field in obj.fields)
    chars += sum(
        len(prop.name) + len(prop.type) + len(prop.auto_member or "") for prop in obj.properties
    )
    chars += sum(len(fn.name) + len(fn.accessor or "") for fn in obj.functions)
    return 256 * _metadata_items(obj) + 4 * chars


def scan_loose_candidates(
    modlist: Path, mods: Path, candidates: set[str], form_matches: set[str] | None = None
) -> dict:
    """Inventory typed call sites and provenance for local review only.

    The active modlist approximates loose-file precedence. Associations to a
    candidate's original file and the winning provider are distinct; neither
    counts as a confirmed configured action.
    """
    winners, candidate_files, failed_dirs = _index_loose(modlist, mods, candidates)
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
    for name, owners in sorted(candidate_files.items()):
        provider, path = winners[name]
        overridden += provider not in owners
        try:
            script = _read_script(path)
        except (OSError, PexError) as exc:
            parse_failures += 1
            errors[str(exc) if isinstance(exc, PexError) else "script read failed"] += 1
            continue
        parsed += 1
        ancestors = _ancestors(script, winners, ancestor_cache, ancestor_errors)
        try:
            found = find_keymap_calls(script, ancestors=ancestors)
        except PexError as exc:
            analysis_failures += 1
            errors[str(exc)] += 1
            continue
        scripts_with_calls += bool(found)
        for item in found:
            if len(sites) >= MAX_SITES:
                raise ValueError("Typed PEX site inventory budget exceeded")
            counts[item.kind] += 1
            expressions[item.kind][item.key_expression.kind] += 1
            original_associations[item.kind].update(owners)
            if provider in candidates:
                winning_candidates[item.kind].add(provider)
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
            sites.append(
                {
                    "filename": name,
                    "winning_provider": provider,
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
    return {
        "schema": 1,
        "method": "Provisional typed PEX call-site evidence; enabled mod directories in "
        "modlist order approximate loose-file precedence. Overwrite, unmanaged/game files "
        "and archives are excluded. Action identity and actual save values remain unverified.",
        "summary": summary,
        "sites": sites,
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
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args(argv)
    try:
        output = _output_path(args.output, args.mods)
        inventory = _names(load_report(args.inventory), "plain_skyui_mcm_candidate_mods")
        matches = (
            _names(load_report(args.registrations_report), "candidate_matches")
            if args.registrations_report
            else None
        )
        report = scan_loose_candidates(args.modlist, args.mods, inventory, matches)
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
