"""Measure typed calls in candidate loose PEX winners; emit only provisional evidence."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from keybind_manager.discovery import MAX_REPORT_BYTES, load_report
from keybind_manager.parsers.pex_inventory import (
    MAX_ARCHIVES,
    _analyze_inventory,
    _index_archive_files,
    _index_loose_layers,
)
from keybind_manager.parsers.pex_inventory import MAX_SCRIPT_NAMES as MAX_SCRIPT_NAMES
from keybind_manager.parsers.pex_inventory import MAX_SITES as MAX_SITES
from keybind_manager.parsers.pex_inventory import _ancestors as _ancestors
from keybind_manager.parsers.pex_inventory import _compact_function as _compact_function
from keybind_manager.parsers.pex_inventory import _metadata_bytes as _metadata_bytes
from keybind_manager.parsers.pex_inventory import _read_script as _read_script
from keybind_manager.vfs import FileCopy
from tools.probe_key_registrations import mod_providers, save_digest


def _index_loose(modlist: Path, mods: Path, candidates: set[str], game_data: Path | None = None):
    """Enumerate highest-first loose winners and candidate provider associations."""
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
    return _index_loose_layers([FileCopy(str(root), mod) for mod, root in roots], candidates)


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
    names = []
    for line in archive_list.read_text(encoding="utf-8-sig").splitlines():
        name = line.strip()
        if not name:
            continue
        if Path(name).name != name or Path(name).suffix.casefold() != ".bsa":
            raise ValueError("Invalid active BSA archive name")
        names.append(name)
    folded_names = {name.casefold() for name in names}
    if len(names) > MAX_ARCHIVES or len(names) != len(folded_names):
        raise ValueError("Duplicate or excessive active archive list")
    providers = mod_providers(modlist, mods, folded_names)
    archives = []
    for name in names:
        overwrite = mods.parent / "overwrite" / name
        if overwrite.is_file():
            provider, path = "Overwrite", overwrite
        elif name.casefold() in providers:
            provider = providers[name.casefold()][0]
            path = mods / provider / name
        else:
            provider, path = "Game Data", game_data / name
        archives.append(FileCopy(str(path), provider))
    return _index_archive_files(
        archives, candidates, winners, candidate_files, loose_complete=loose_complete
    )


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
    return _analyze_inventory(
        winners,
        candidate_files,
        failed_dirs,
        candidates,
        form_matches,
        archive_scope=archive_scope,
    )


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
        encoded = (json.dumps(report, ensure_ascii=True, indent=2) + "\n").encode("utf-8")
        if len(encoded) > MAX_REPORT_BYTES:
            raise ValueError("Diagnostic report exceeds size limit")
        with output.open("xb") as stream:
            stream.write(encoded)
        print(json.dumps(report["summary"], indent=2))
    except (ValueError, OSError) as exc:
        parser.error(
            str(exc) if isinstance(exc, ValueError) else "Unable to read or write diagnostic files"
        )


if __name__ == "__main__":
    main()
